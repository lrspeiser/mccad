import SwiftUI
import SceneKit

struct GuideStepView {
    let run: String
    let index: Int
    let title: String
    let items: [BuildGuideReport.Item]
    var keys: Set<String> { Set(items.flatMap(\.occurrences)) }
}

/// Separate layers along the thinnest dimension of the largest component.
/// Repeated fasteners on one face share a layer. Keep their spacing in the other axes.
enum GuideLayout {
    static func offsets(_ frames:[String:Bounds], separated:Bool) -> [String:SIMD3<Float>] {
        let zero = frames.mapValues { _ in SIMD3<Float>.zero }
        guard separated, frames.count > 1 else {return zero}
        let keys=frames.keys.sorted()
        let main=keys.compactMap { frames[$0] }.max {
            simd_length_squared($0.hi-$0.lo) < simd_length_squared($1.hi-$1.lo)
        }
        guard let main else {return zero}
        let dimensions=main.hi-main.lo
        let axis=(0..<3).min { dimensions[$0]<dimensions[$1] } ?? 1
        let span=max(dimensions.max(),0.001)
        let gap=span * min(0.105,1.5 / Float(frames.count))
        var rows=[(String,Float,Float)]()
        for key in keys {
            guard let box=frames[key] else {continue}
            rows.append((key,(box.lo[axis]+box.hi[axis])/2,(box.hi[axis]-box.lo[axis])/2))
        }
        rows.sort { $0.1 == $1.1 ? $0.0 < $1.0 : $0.1 < $1.1 }
        var layers=[[(String,Float,Float)]]()
        for row in rows {
            // Do not combine coincident concentric components into a single layer.
            let join=layers.last?.allSatisfy { other in
                guard abs(other.1-row.1)<0.003*span,let a=frames[row.0],let b=frames[other.0] else {return false}
                return (0..<3).contains { $0 != axis && (a.hi[$0]<b.lo[$0] || b.hi[$0]<a.lo[$0]) }
            } ?? false
            if join {layers[layers.count-1].append(row)} else {layers.append([row])}
        }
        var result=zero
        var edge:Float?
        for layer in layers {
            let low=layer.map { $0.1-$0.2 }.min() ?? 0
            let high=layer.map { $0.1+$0.2 }.max() ?? 0
            let shift=max(0,(edge.map { $0+gap } ?? low)-low)
            for row in layer {result[row.0]?[axis]=shift}
            edge=high+shift
        }
        return result
    }
}

struct GuideCanvas: View {
    let model: ReviewScene
    let step: GuideStepView
    @State private var selection = ""
    @State private var separate = true
    @State private var illustration: ReviewScene?
    private var selected: Set<String> {
        guard let row=step.items.first(where:{$0.id == selection}) else {return step.keys}
        return Set(row.occurrences)
    }
    private func render() {
        illustration=ReviewScene(guide:model,parts:selected,separated:separate)
    }
    var body: some View {
        VStack(spacing:0) {
            HStack {
                Label("Step \(step.index+1)",systemImage:"wrench.and.screwdriver")
                    .foregroundStyle(OutpacePalette.teal)
                Picker("Parts",selection:$selection) {
                    Text("All step parts").tag("")
                    ForEach(step.items,id:\.id) { item in Text(item.label).tag(item.id) }
                }.labelsHidden().frame(maxWidth:220)
                Spacer()
                Picker("Layout",selection:$separate) {
                    Text("Assembled").tag(false)
                    Text("Exploded").tag(true)
                }.pickerStyle(.segmented).labelsHidden().frame(maxWidth:210)
            }.padding(12)
            Divider()
            if let illustration {
                CanvasView(model:illustration,reset:0,select:{_,_ in})
                    .accessibilityLabel("Assembly step illustration")
            } else {
                ContentUnavailableView("Step view unavailable",systemImage:"cube.transparent",
                    description:Text("Check the parts list against this version."))
            }
            Text(selected.count == 1 ? "Isolated part · Drag to rotate" :
                 separate ? "Exploded illustration · Spacing for visibility only" :
                 "Step parts · Assembled positions")
                .font(.caption).foregroundStyle(.secondary).padding(8)
        }
        .onAppear(perform:render)
        .onChange(of:selection) { _,_ in render() }
        .onChange(of:separate) { _,_ in render() }
    }
}
