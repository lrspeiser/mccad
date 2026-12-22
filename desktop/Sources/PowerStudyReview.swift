import SwiftUI

/// A saved study is immutable. Switching the run or zoom never starts another fit.
struct PowerStudyReview: View {
    let directory: URL
    private struct Score: Decodable {let hits, missed, unmatched:Int}
    private struct Option: Decodable {
        let label:String
        let low_v, below_s, deferred_as, unfinished_as: Double
    }
    private struct Event:Decodable {let from_start_s:Double}
    private struct Run: Decodable {
        let name:String
        let limit_v, min_v:Double
        let point, risk:Score
        let variants:[Option]
        let choice, episodes:Int
        let first:Event?
    }
    private struct Report:Decodable {let runs:[Run]}
    @State private var runs:[Run]=[]
    @State private var index=0
    @State private var focus=true
    @State private var rows:[[Double]]=[]

    private func read(_ i:Int) {
        rows=[]
        guard runs.indices.contains(i),
              let text=try? String(contentsOf:directory.appendingPathComponent("plot-\(i).csv"),encoding:.utf8) else {return}
        rows=text.split(separator:"\n").prefix(30000).compactMap { line in
            let values=line.split(separator:",").compactMap{Double($0)}
            guard values.count==9, values[0].isFinite, values[2].isFinite else {return nil}
            return values
        }
        focus=runs[i].first != nil
    }

    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            if runs.indices.contains(index) {
                let run=runs[index]
                HStack {
                    Picker("Run",selection:$index) {
                        ForEach(runs.indices,id:\.self){ i in
                            Text(runs[i].name + (i==0 ? "  ·  held out" : "")).tag(i)
                        }
                    }.frame(width:200)
                    if run.first != nil {
                        Toggle("First trip",isOn:$focus).toggleStyle(.switch).controlSize(.small)
                    }
                    Spacer()
                    Text("Low \(run.min_v,specifier:"%.2f") V  ·  limit \(run.limit_v,specifier:"%.2f") V")
                }
                HStack(spacing:14) {
                    Text("Measured").foregroundStyle(.teal)
                    Text("Forecast").foregroundStyle(.orange)
                    Text("Risk estimate").foregroundStyle(.purple)
                    Text("Selected change").foregroundStyle(.blue)
                    Text("● Trip").foregroundStyle(.pink)
                    Spacer()
                    Text(focus ? "Seconds from trip" : "Elapsed seconds").foregroundStyle(.secondary)
                }.font(.caption.bold())
                if rows.count>1 {
                    graph(run).frame(height:151)
                } else {Text("Voltage data unavailable")}
                Text("\(run.episodes) episodes   ·   \(run.point.hits) predicted   ·   \(run.risk.hits) early risk alerts   ·   \(run.risk.unmatched) unmatched risk alerts")
                    .font(.callout.weight(.medium))
                Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:3) {
                    GridRow {
                        Text("Same demands · estimates").frame(maxWidth:.infinity,alignment:.leading)
                        Text("Low").gridColumnAlignment(.trailing)
                        Text("Below limit").gridColumnAlignment(.trailing)
                        Text("Deferred").gridColumnAlignment(.trailing)
                        Text("Unfinished").gridColumnAlignment(.trailing)
                    }.foregroundStyle(.secondary)
                    ForEach(run.variants.indices,id:\.self){ i in
                        let v=run.variants[i]
                        GridRow {
                            Text(v.label + (i==run.choice ? "   ✓" : ""))
                            Text("\(v.low_v,specifier:"%.2f") V")
                            Text("\(v.below_s,specifier:"%.2f") s")
                            Text("\(v.deferred_as,specifier:"%.2f") A·s")
                            Text("\(v.unfinished_as,specifier:"%.2f") A·s")
                        }.foregroundStyle(i==run.choice ? Color.teal : Color.primary)
                    }
                }.font(.caption.monospacedDigit())
                Text("✓ Selected on training runs. Performance needs a physical check.").font(.caption).foregroundStyle(.secondary)
            } else {Text("Saved traces unavailable. See the study summary below.")}
        }.onAppear {
            guard let data=try? Data(contentsOf:directory.appendingPathComponent("review.json")),
                  let saved=try? JSONDecoder().decode(Report.self,from:data) else {return}
            runs=saved.runs
            read(0)
        }.onChange(of:index) {_,i in read(i)}
    }

    private func graph(_ run:Run) -> some View {
        Canvas { ctx,size in
            let origin=focus ? (run.first?.from_start_s ?? 0) : 0
            let lo=focus ? -1.0 : 0.0
            let hi=focus ? 0.5 : max(0.01,rows.last?[0] ?? 1)
            let points=rows.filter{$0[0]-origin>=lo && $0[0]-origin<=hi}
            let levels=points.flatMap{Array($0[2...5])}.filter{$0.isFinite}
            let bottom=min(levels.min() ?? 0,run.limit_v)-0.25
            let top=max(levels.max() ?? 1,run.limit_v)+0.25
            func x(_ t:Double)->Double {48+(size.width-67)*(t-lo)/(hi-lo)}
            func y(_ v:Double)->Double {8+(size.height-31)*(top-v)/(top-bottom)}
            if focus {
                let band=CGRect(x:x(-0.35),y:5,width:x(-0.1)-x(-0.35),height:size.height-24)
                ctx.fill(Path(band),with:.color(.teal.opacity(0.14)))
                ctx.draw(Text("Warning window").font(.caption2),at:CGPoint(x:band.midX,y:12))
            }
            for i in 0...3 {
                let v=bottom+(top-bottom)*Double(i)/4
                ctx.draw(Text(String(format:"%.1f V",v)).font(.caption2),at:CGPoint(x:22,y:y(v)))
                var guide=Path()
                guide.move(to:CGPoint(x:x(lo),y:y(v)))
                guide.addLine(to:CGPoint(x:x(hi),y:y(v)))
                ctx.stroke(guide,with:.color(.secondary.opacity(0.25)))
            }
            for i in 0...6 {
                let t=lo+(hi-lo)*Double(i)/6
                ctx.draw(Text(String(format:focus ? "%+.2f" : "%.0f",t)).font(.caption2),at:CGPoint(x:x(t),y:size.height-8))
            }
            var threshold=Path()
            threshold.move(to:CGPoint(x:x(lo),y:y(run.limit_v)))
            threshold.addLine(to:CGPoint(x:x(hi),y:y(run.limit_v)))
            ctx.stroke(threshold,with:.color(.secondary),style:StrokeStyle(lineWidth:1,dash:[4,3]))
            let colors:[Color]=[.teal,.orange,.purple,.blue]
            for column in [5,4,3,2] {
                var path=Path()
                var last:Double?
                for row in points {
                    guard row[column].isFinite else {last=nil;continue}
                    let p=CGPoint(x:x(row[0]-origin),y:y(row[column]))
                    if last==row[1] {path.addLine(to:p)} else {path.move(to:p)}
                    last=row[1]
                }
                ctx.stroke(path,with:.color(colors[column-2]),lineWidth:focus ? 1.8 : 1)
            }
            for row in points where row[6]>0 {
                let dot=CGRect(x:x(row[0]-origin)-4,y:y(row[2])-4,width:8,height:8)
                ctx.fill(Path(ellipseIn:dot),with:.color(.pink))
            }
        }
    }
}
