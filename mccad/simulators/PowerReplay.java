// Read only the reviewed channels. Use logged supply currents, never stator
// currents or the roboRIO's own supply current, for the partial load estimate.
import edu.wpi.first.util.datalog.DataLogReader;
import edu.wpi.first.wpilibj.simulation.BatterySim;
import java.util.*;
import java.nio.file.*;
import java.nio.*;
import java.io.*;

class PowerReplay {
    record Update(long t, String key, double value) {}
    record Frame(long t, int period, double volts, double current, boolean brown) {}
    record Model(double nominal, double ohms) {}

    // FMS can publish transient identifiers while connecting. Use the
    // identity at each enabled timestamp, including changes between samples.
    record Identity(String event, int kind, int match) {}
    static class MatchTimeline {
        final TreeMap<Long, String> events=new TreeMap<>();
        final TreeMap<Long, Integer> kinds=new TreeMap<>(), numbers=new TreeMap<>();
        Identity pinned;

        void check(long time) {
            var event=events.floorEntry(time);
            var kind=kinds.floorEntry(time);
            var number=numbers.floorEntry(time);
            if(event==null || kind==null || number==null || !event.getValue().matches("[A-Za-z0-9_-]{1,48}") ||
               number.getValue()<=0 || kind.getValue()<=0)
                throw new IllegalArgumentException("Missing enabled match identity");
            var current=new Identity(event.getValue(),kind.getValue(),number.getValue());
            if(pinned!=null && !pinned.equals(current))
                throw new IllegalArgumentException("Multiple enabled matches");
            pinned=current;
        }
    }

    // Adapter only. No fitting, thresholds for forecasting or design choices.
    static final String LEFT="RealOutputs/Shooter Left/Error/Flywheel (rps)";
    static final String RIGHT="RealOutputs/Shooter Right/Error/Flywheel (rps)";
    static final String SPEED="RealOutputs/Drive/MeasuredStates";
    static final String TARGET="RealOutputs/Drive/TargetStates";

    static double rms(byte[] raw) {
        if(raw.length!=64) throw new IllegalArgumentException("Unexpected state vector");
        var data=ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN);
        double sum=0;
        for(int k=0;k<4;k++) {
            double speed=data.getDouble(16*k);
            sum+=speed*speed;
        }
        return Math.sqrt(sum/4);
    }

    static class Export {
        final TreeMap<String,List<String>> groups=new TreeMap<>();
        final Set<String> mapped=new HashSet<>();
        final List<String> rows=new ArrayList<>();
        final Map<String,Double> metrics=new HashMap<>();

        Export() throws Exception {
            for(String line:Files.readAllLines(Path.of("groups.tsv"))) {
                var pair=line.split("\t");
                if(pair.length!=2 || !mapped.add(pair[1])) throw new IllegalArgumentException("Bad channel map");
                groups.computeIfAbsent(pair[0],key->new ArrayList<>()).add(pair[1]);
            }
        }

        void capture(Map<String,Double> amps, Frame frame) {
            var line=new StringBuilder();
            line.append(frame.t()/1e6).append(',').append(frame.period()).append(',').append(frame.volts());
            line.append(',').append(frame.brown()?1:0);
            for(var keys:groups.values()) {
                double sum=0;
                for(String key:keys) sum+=amps.get(key);
                line.append(',').append(sum);
            }
            // An optional channel may begin after enable. Never invent a
            // zero error or propagate a future sample into that interval.
            line.append(',');
            if(metrics.containsKey(LEFT) && metrics.containsKey(RIGHT))
                line.append((Math.abs(metrics.get(LEFT))+Math.abs(metrics.get(RIGHT)))/2);
            line.append(',');
            if(metrics.containsKey(TARGET) && metrics.containsKey(SPEED))
                line.append(Math.abs(metrics.get(TARGET)-metrics.get(SPEED)));
            line.append(',');
            if(metrics.containsKey(SPEED)) line.append(metrics.get(SPEED));
            rows.add(line.toString());
        }

        void save(Log log, int index) throws IOException {
            try(var out=Files.newBufferedWriter(Path.of("series-"+index+".csv"))) {
                out.write("run_id,limit_v,t_s,segment,bus_v,trip,"+String.join(",",groups.keySet())+
                    ",metric_wheel_error_rps,metric_motion_rms_error_mps,metric_motion_rms_mps\n");
                for(String row:rows) out.write(log.match+","+log.limit+","+row+"\n");
            }
        }
    }

    static class Log {
        String team="", project="", event="";
        int match, kind, pdSamples;
        double limit=Double.NaN;
        final Set<String> motors=new TreeSet<>();
        final List<Frame> frames=new ArrayList<>();

        Log(String file, String requiredTeam, String requiredProject) throws Exception {
            this(file,requiredTeam,requiredProject,null);
        }

        Log(String file, String requiredTeam, String requiredProject, Export export) throws Exception {
            var reader=new DataLogReader(file);
            if (!reader.isValid()) throw new IllegalArgumentException("Invalid WPILOG");
            var names=new HashMap<Integer,String>();
            var changes=new ArrayList<Update>();
            var timeline=new MatchTimeline();
            for (var r:reader) {
                if (r.isStart()) {
                    var e=r.getStartData();
                    String key=e.name.replaceFirst("^(?:NT:)?/(?:AdvantageKit/)?","");
                    names.put(e.entry,key);
                    continue;
                }
                if (r.isControl()) continue;
                String key=names.getOrDefault(r.getEntry(),"");
                double value;
                switch(key) {
                    case "RealMetadata/TeamNumber" -> {team=r.getString();continue;}
                    case "RealMetadata/ProjectName" -> {project=r.getString();continue;}
                    case "DriverStation/EventName" -> {
                        timeline.events.put(r.getTimestamp(),r.getString());
                        value=0;
                    }
                    case "DriverStation/MatchNumber" -> {
                        timeline.numbers.put(r.getTimestamp(),Math.toIntExact(r.getInteger()));
                        value=0;
                    }
                    case "DriverStation/MatchType" -> {
                        timeline.kinds.put(r.getTimestamp(),Math.toIntExact(r.getInteger()));
                        value=0;
                    }
                    case "SystemStats/BrownoutVoltage" -> {
                        if(Double.isFinite(limit) && r.getDouble()!=limit) throw new IllegalArgumentException("Threshold changed");
                        limit=r.getDouble(); continue;
                    }
                    case LEFT, RIGHT -> { if(export==null) continue; value=r.getDouble(); }
                    case SPEED, TARGET -> { if(export==null) continue; value=rms(r.getRaw()); }
                    case "PowerDistribution/TotalCurrent" -> {pdSamples++;continue;}
                    case "DriverStation/Enabled", "SystemStats/BrownedOut" -> value=r.getBoolean()?1:0;
                    case "SystemStats/BatteryVoltage" -> value=r.getDouble();
                    default -> {
                        if(!key.startsWith("RealOutputs/") ||
                           !(key.endsWith("/Supply Current") || key.endsWith("/SupplyCurrent"))) continue;
                        motors.add(key);
                        value=r.getDouble();
                    }
                }
                if (!Double.isFinite(value) || Math.abs(value)>2000 || changes.size()>=700000 ||
                    motors.size()>128 || r.getTimestamp()<0 || r.getTimestamp()>Long.MAX_VALUE-100000000)
                    throw new IllegalArgumentException("Invalid telemetry");
                changes.add(new Update(r.getTimestamp(),key,value));
            }
            if(!team.equals(requiredTeam) || !project.equals(requiredProject) || motors.isEmpty() || !(limit>=4 && limit<=10))
                throw new IllegalArgumentException("Unknown robot, match or brownout threshold");
            if(export!=null && !motors.equals(export.mapped)) throw new IllegalArgumentException("Unexpected load channels");
            changes.sort(Comparator.comparingLong(Update::t));
            var amps=new HashMap<String,Double>();
            double voltage=Double.NaN;
            boolean enabled=false, brown=false, seenFlag=false;
            int period=0;
            long lastVoltage=-1;
            for (int i=0;i<changes.size();) {
                long t=changes.get(i).t();
                boolean wasEnabled=enabled, statusChange=false, freshVoltage=false, identityChange=false;
                do {
                    var v=changes.get(i++);
                    switch(v.key()) {
                        case "DriverStation/EventName", "DriverStation/MatchNumber", "DriverStation/MatchType" ->
                            identityChange=true;
                        case "DriverStation/Enabled" -> enabled=v.value()>0;
                        case "SystemStats/BrownedOut" -> {brown=v.value()>0;seenFlag=true;statusChange=true;}
                        case "SystemStats/BatteryVoltage" -> {
                            voltage=v.value();freshVoltage=true;lastVoltage=t;
                        }
                        case LEFT,RIGHT,SPEED,TARGET -> export.metrics.put(v.key(),v.value());
                        default -> amps.put(v.key(),v.value());
                    }
                } while(i<changes.size() && changes.get(i).t()==t);
                if(enabled && (!wasEnabled || identityChange)) timeline.check(t);
                if(enabled && !wasEnabled) period++;
                if(enabled && (freshVoltage || statusChange || !wasEnabled)) {
                    if(!seenFlag || !(voltage>0 && voltage<20) || t-lastVoltage>500000 || amps.size()!=motors.size())
                        throw new IllegalArgumentException("Incomplete enabled samples");
                    double current=0;
                    for(double a:amps.values()) current+=a;
                    var sample=new Frame(t,period,voltage,current,brown);
                    frames.add(sample);
                    if(export!=null) {
                        // Flag-only changes must not refresh model inputs.
                        if(freshVoltage || !wasEnabled) export.capture(amps,sample);
                        else {
                            var prior=export.rows.get(export.rows.size()-1).split(",");
                            prior[0]=Double.toString(t/1e6);
                            prior[3]=brown?"1":"0";
                            export.rows.add(String.join(",",prior));
                        }
                    }
                }
            }
            if(frames.size()<500 || frames.size()>100000) throw new IllegalArgumentException("Invalid match length");
            event=timeline.pinned.event();
            kind=timeline.pinned.kind();
            match=timeline.pinned.match();
        }

        Model fit() {
            // Equal-time weighting despite change-only publishing. Exclude gaps.
            double n=0, i=0, v=0, ii=0, iv=0;
            for (int k=1;k<frames.size();k++) {
                var a=frames.get(k-1);
                var b=frames.get(k);
                double dt=(b.t-a.t)*1e-6;
                if(a.period!=b.period || dt>.1) continue;
                n+=dt; i+=a.current*dt; v+=a.volts*dt;
                ii+=a.current*a.current*dt; iv+=a.current*a.volts*dt;
            }
            double r=(i*v-n*iv)/(n*ii-i*i);
            double intercept=(v+r*i)/n;
            if(!(n>5 && r>0 && r<.2 && intercept>=5 && intercept<=18))
                throw new IllegalArgumentException("Unidentifiable sag");
            return new Model(intercept,r);
        }

        void write(int fold, Model fitted) {
            for (var a:frames) {
                double predicted=BatterySim.calculateLoadedBatteryVoltage(fitted.nominal,fitted.ohms,a.current);
                double baseline=BatterySim.calculateDefaultBatteryLoadedVoltage(a.current);
                System.out.println(fold+","+a.t+","+a.period+","+a.volts+","+a.current+","+(a.brown?1:0)+","+predicted+","+baseline);
            }
        }

        String metadata(Model parameters) {
            return String.format(Locale.ROOT,
                "{\"match\":%d,\"threshold_v\":%.3f,\"pd_current_samples\":%d,\"intercept_v\":%.4f,\"effective_mohm\":%.4f}",
                match,limit,pdSamples,parameters.nominal,parameters.ohms*1000);
        }
    }

    public static void main(String[] args) throws Exception {
        if(args[0].equals("--series")) {
            String event=null;
            int kind=0;
            for(int i=3;i<args.length;i++) {
                var series=new Export();
                var log=new Log(args[i],args[1],args[2],series);
                if(event!=null && (!event.equals(log.event)||kind!=log.kind))
                    throw new IllegalArgumentException("Mismatched logs");
                event=log.event;
                kind=log.kind;
                series.save(log,i-3);
            }
            return;
        }
        var a=new Log(args[0],args[3],args[4]);
        var b=new Log(args[1],args[3],args[4]);
        if(!a.event.equals(b.event) || a.kind!=b.kind || a.match==b.match || !a.motors.equals(b.motors))
            throw new IllegalArgumentException("Mismatched logs");
        Model first=a.fit(), second=b.fit();
        a.write(0,second);
        b.write(1,first);
        System.out.printf(Locale.ROOT,
            "{\"team\":%s,\"event\":\"%s\",\"motors\":%d,\"logs\":[%s,%s]}%n",
            a.team,a.event,a.motors.size(),a.metadata(first),b.metadata(second));
    }
}
