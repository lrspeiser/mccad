// Read only the reviewed channels. Use logged supply currents, never stator
// currents or the roboRIO's own supply current, for the partial load estimate.
import edu.wpi.first.util.datalog.DataLogReader;
import edu.wpi.first.wpilibj.simulation.BatterySim;
import java.util.*;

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

    static class Log {
        String team="", project="", event="";
        int match, kind, pdSamples;
        double limit=Double.NaN;
        final Set<String> motors=new TreeSet<>();
        final List<Frame> frames=new ArrayList<>();

        Log(String file, String requiredTeam, String requiredProject) throws Exception {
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
                    frames.add(new Frame(t,period,voltage,current,brown));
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
