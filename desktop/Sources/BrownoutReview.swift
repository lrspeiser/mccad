import SwiftUI

/// Local, read-only evidence. Keep chronological gaps and exact flag onsets
/// when displaying the minima from each quarter-second interval.
struct BrownoutReview: View {
    let directory: URL
    struct Sample {
        let time, period, volts, replay, onset, limit: Double
    }
    struct Run: Decodable {
        var checked_match, calibration_match, controller_episodes: Int
        var threshold_v: Double
        var alarm_times_s: [Double]?
    }
    struct Report: Decodable {var matches: [Run]}
    @State private var choices: [Run] = []
    @State private var selection = 0
    @State private var samples: [Sample] = []

    private func load(_ index: Int) {
        guard (0...1).contains(index) else {return}
        samples=[]
        let file=directory.appendingPathComponent("voltage-\(index).csv")
        guard let raw=try? String(contentsOf:file,encoding:.utf8) else {return}
        samples=raw.split(separator:"\n").dropFirst().prefix(10000).compactMap { line in
            let v=line.split(separator:",").compactMap {Double($0)}
            guard v.count==6, v.allSatisfy(\.isFinite) else {return nil}
            return Sample(time:v[0],period:v[1],volts:v[2],replay:v[3],onset:v[4],limit:v[5])
        }
    }

    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            if choices.indices.contains(selection) {
                let run=choices[selection]
                Picker("Test match",selection:$selection) {
                    ForEach(choices.indices,id:\.self) { i in
                        Text("Match \(choices[i].checked_match)").tag(i)
                    }
                }.pickerStyle(.segmented).frame(maxWidth:350)
                HStack(spacing:18) {
                    Text("Measured").foregroundStyle(.teal)
                    Text("Simulated").foregroundStyle(.orange)
                    Text("● Trip onset").foregroundStyle(.pink)
                    Text("▴ Warning issued").foregroundStyle(.yellow)
                    Spacer()
                    Text("Threshold \(run.threshold_v,specifier:"%.2f") V")
                }.font(.callout.bold())
                if samples.count>1 {
                    plot.frame(height:162)
                    Text("Voltage lows per 0.25 s  ·  seconds from first enable  ·  fitted on match \(run.calibration_match)")
                        .font(.caption).foregroundStyle(.secondary)
                } else {Text("Voltage trace unavailable")}
            } else {Text("Voltage evidence unavailable. The original summary is below.")}
        }.onAppear {
            if let data=try? Data(contentsOf:directory.appendingPathComponent("result.json")),
               let report=try? JSONDecoder().decode(Report.self,from:data),report.matches.count==2 {
                choices=report.matches
                selection=choices[1].controller_episodes > choices[0].controller_episodes ? 1 : 0
                load(selection)
            }
        }.onChange(of:selection) { _,index in load(index) }
    }

    private var plot:some View {
        Canvas { ctx,size in
            guard let first=samples.first,let last=samples.last,last.time>first.time else {return}
            let duration=last.time-first.time
            let width=size.width-52, height=size.height-24
            let lower=min(5.0,floor(samples.map {min($0.volts,$0.replay)}.min() ?? 5))
            let upper=max(14.0,ceil(samples.map {max($0.volts,$0.replay)}.max() ?? 14))
            func x(_ seconds:Double) -> CGFloat { 38 + width*seconds/duration }
            func y(_ voltage:Double) -> CGFloat { 5 + height*(upper-voltage)/(upper-lower) }
            for v in stride(from:6.0,through:upper,by:2.0) {
                var grid=Path()
                grid.move(to:CGPoint(x:38,y:y(v)))
                grid.addLine(to:CGPoint(x:x(duration),y:y(v)))
                ctx.stroke(grid,with:.color(.secondary.opacity(0.25)))
                ctx.draw(Text("\(Int(v)) V").font(.caption2),at:CGPoint(x:16,y:y(v)))
            }
            for i in 0...5 {
                let t=duration*Double(i)/5
                ctx.draw(Text("\(Int(t.rounded()))s").font(.caption2),at:CGPoint(x:x(t),y:size.height-8))
            }
            var line=Path()
            line.move(to:CGPoint(x:x(0),y:y(first.limit)))
            line.addLine(to:CGPoint(x:x(duration),y:y(first.limit)))
            ctx.stroke(line,with:.color(.primary.opacity(0.85)),style:StrokeStyle(lineWidth:1,dash:[5,4]))
            var actual=Path(), model=Path(), dots=Path()
            var previous:Sample?
            for s in samples {
                let a=CGPoint(x:x(s.time-first.time),y:y(s.volts))
                let b=CGPoint(x:a.x,y:y(s.replay))
                if let p=previous, p.period==s.period && s.time-p.time<0.55 {
                    actual.addLine(to:a)
                    model.addLine(to:b)
                } else {
                    actual.move(to:a)
                    model.move(to:b)
                }
                if s.onset>0 {dots.addEllipse(in:CGRect(x:a.x-3,y:a.y-3,width:6,height:6))}
                previous=s
            }
            ctx.stroke(model,with:.color(.orange),lineWidth:1.2)
            ctx.stroke(actual,with:.color(.teal),lineWidth:1.2)
            ctx.fill(dots,with:.color(.pink))
            if choices.indices.contains(selection) {
                for issue in choices[selection].alarm_times_s ?? [] {
                    let center=x(issue-first.time), base=y(first.limit)
                    var marker=Path()
                    marker.move(to:CGPoint(x:center,y:base-7))
                    marker.addLine(to:CGPoint(x:center-4,y:base))
                    marker.addLine(to:CGPoint(x:center+4,y:base))
                    marker.closeSubpath()
                    ctx.fill(marker,with:.color(.yellow))
                }
            }
        }
    }
}
