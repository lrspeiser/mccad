// WPILib reads the robot logs. MapleSim integrates a voltage-driven, viscously
// damped equivalent inertia. Only the training file supplies model parameters.
import static edu.wpi.first.units.Units.*;
import edu.wpi.first.util.datalog.DataLogReader;
import org.ironmaple.simulation.motorsims.SimMotorState;
import java.util.*;

class RollerReplay {
    record Sample(long t, double volts, double rps, double amps, boolean enabled) {}
    static class Log {
        String team="", event="", project="";
        int match;
        final ArrayList<Sample> samples=new ArrayList<>();

        Log(String file, String motor) throws Exception {
            var reader = new DataLogReader(file);
            if (!reader.isValid()) throw new IllegalArgumentException("Invalid WPILOG");
            var names=new HashMap<Integer,String>();
            double volts=Double.NaN, speed=Double.NaN, amps=Double.NaN;
            boolean enabled=false, connected=false;
            long grid=-1;
            String prefix="RealOutputs/"+motor+"/";
            for (var rec:reader) {
                if (rec.isStart()) {
                    var entry=rec.getStartData();
                    String key=entry.name.replaceFirst("^(?:NT:)?/(?:AdvantageKit/)?","");
                    if (key.startsWith(prefix)) {
                        names.put(entry.entry, key.substring(prefix.length()));
                    } else if (key.startsWith("DriverStation/") || key.startsWith("RealMetadata/")) {
                        names.put(entry.entry, key);
                    } else {
                        names.remove(entry.entry);
                    }
                    continue;
                }
                if (rec.isControl()) continue;
                String key=names.getOrDefault(rec.getEntry(),"");
                switch(key) {
                    case "RealMetadata/TeamNumber" -> { team=rec.getString(); continue; }
                    case "RealMetadata/ProjectName" -> { project=rec.getString(); continue; }
                    case "DriverStation/EventName" -> { if(!rec.getString().isEmpty()) event=rec.getString(); continue; }
                    case "DriverStation/MatchNumber" -> { if(rec.getInteger()>0) match=(int)rec.getInteger(); continue; }
                    case "DriverStation/Enabled","Connected","Applied Voltage","Velocity","Stator Current" -> {}
                    default -> {continue;}
                }
                long t=rec.getTimestamp();
                if (grid<0 || t-grid>1_000_000) grid=t;
                while (grid<t) {
                    if (samples.size()>200000) throw new IllegalArgumentException("Excessive duration");
                    boolean valid=enabled && connected && Double.isFinite(volts+speed+amps)
                        && Math.abs(volts)<=24 && Math.abs(speed)<1000;
                    samples.add(new Sample(grid,volts,speed,amps,valid));
                    grid+=10000;  // 10 ms grid with zero-order hold on sparse NT changes
                }
                switch(key) {
                    case "DriverStation/Enabled" -> enabled=rec.getBoolean();
                    case "Connected" -> connected=rec.getBoolean();
                    case "Applied Voltage" -> volts=rec.getDouble();
                    case "Velocity" -> speed=rec.getDouble();
                    case "Stator Current" -> amps=rec.getDouble();
                }
            }
            if (!team.matches("[0-9]{1,5}") || project.isEmpty() || match<=0 || !event.matches("[A-Za-z0-9_-]{1,48}"))
                throw new IllegalArgumentException("Missing real robot metadata");
        }
    }

    public static void main(String[] args) throws Exception {
        Log train=new Log(args[0],args[2]);
        Log test=new Log(args[1],args[2]);
        if (!train.team.equals(test.team) || !train.project.equals(test.project)
            || !train.event.equals(test.event) || train.match==test.match ||
            !train.team.equals(args[3]) || !train.project.equals(args[4]))
            throw new IllegalArgumentException("Require two distinct matches for the expected robot");
        // Least squares on integrated 50 ms windows: d(speed) = a * V dt - b * speed dt.
        double vv=0,vw=0,ww=0,vy=0,wy=0;
        int n=0;
        for(int i=5;i<train.samples.size();i+=5) {
            double v=0,w=0;
            Sample to=train.samples.get(i),from=train.samples.get(i-5);
            boolean valid=to.enabled && to.t-from.t==50000;
            for(int j=i-5;j<i;j++) {
                var s=train.samples.get(j);
                valid &= s.enabled;
                v+=s.volts*.01;
                w+=s.rps*.01;
            }
            if(!valid) continue;
            double y=to.rps-from.rps;
            vv+=v*v; vw+=v*w; ww+=w*w; vy+=v*y; wy+=w*y; n++;
        }
        double det=vv*ww-vw*vw;
        double a=(ww*vy-vw*wy)/det, b=(vw*vy-vv*wy)/det;
        if(n<100 || !(det>0 && a>0 && a<1e6 && b>0 && b<500)) throw new IllegalArgumentException("Unidentifiable motor response");
        SimMotorState state=null;
        int active=0, reversed=0;
        double abs=0, square=0, average=0, peak=0, current=0;
        long last=0, start=0;
        for (Sample s:test.samples) {
            if(!s.enabled){state=null;continue;}
            if(state==null || s.t-last!=10000) {
                state=new SimMotorState(Radians.of(0),RadiansPerSecond.of(0));
                start=s.t;
            }
            last=s.t;
            double predicted=state.mechanismAngularVelocity.in(RotationsPerSecond);
            if(Math.abs(s.volts)>=2 && s.t-start>100000) {
                double e=predicted-s.rps;
                abs+=Math.abs(e); square+=e*e; average+=Math.abs(s.rps);
                peak=Math.max(peak,Math.abs(e)); current+=Math.abs(s.amps);
                if(s.volts<0) reversed++;
                active++;
                if(active%10==1) System.out.printf(Locale.ROOT,"%.3f,%.4f,%.4f,%.4f,%.4f%n",s.t*1e-6,s.volts,s.rps,predicted,s.amps);
            }
            // Unit inertia, normalized torque, ten 1 ms substeps. No measured
            // velocity feedback on the held-out trace.
            for(int j=0;j<10;j++) {
                double accel=2*Math.PI*a*s.volts-b*state.mechanismAngularVelocity.in(RadiansPerSecond);
                state.step(NewtonMeters.of(accel),NewtonMeters.of(0),KilogramSquareMeters.of(1),Seconds.of(.001));
            }
        }
        if(active<100 || average<=0) throw new IllegalArgumentException("Insufficient active samples");
        System.out.printf(Locale.ROOT,"{\"team\":%s,\"event\":\"%s\",\"fit_match\":%d,\"check_match\":%d,\"fit_windows\":%d,\"active_seconds\":%.2f,\"negative_voltage_seconds\":%.2f,\"mean_abs_rps\":%.3f,\"mae_rps\":%.3f,\"rmse_rps\":%.3f,\"peak_error_rps\":%.3f,\"mean_abs_current_a\":%.3f,\"gain_rps_per_volt\":%.4f,\"time_constant_ms\":%.3f}%n",train.team,train.event,train.match,test.match,n,active*.01,reversed*.01,average/active,abs/active,Math.sqrt(square/active),peak,current/active,a/b,1000/b);
    }
}
