import SwiftUI
import SceneKit

struct GuideStepView {
    let run: String
    let index: Int
    let title: String
    let items: [BuildGuideReport.Item]
    var added: Set<String> = []
    var specified = false
    var entry:GuideLayout.Face? = nil
    var keys: Set<String> { Set(items.flatMap(\.occurrences)) }
}

/// Separate layers along the thinnest dimension of the largest component.
/// Repeated fasteners on one face share a layer. Keep their spacing in the other axes.
enum GuideLayout {
    // A starting face in CAD XYZ. The viewer uses (x,z,-y), in metres.
    enum Face:String {
        case left="-X",right="+X",front="-Y",back="+Y",below="-Z",above="+Z"
        var axis:Int {
            switch self {case .left,.right:return 0;case .below,.above:return 1;case .front,.back:return 2}
        }
        var positive:Bool { self == .right || self == .above || self == .front }
    }
    struct Placement {
        let offset:SIMD3<Float>
        let rim:SIMD3<Float>
        let edge:SIMD3<Float>
    }

    /// Show a planned straight approach only when the step specifies an entry face.
    static func changes(_ frames:[String:Bounds], added:Set<String>, entry:Face?) -> [String:Placement] {
        guard let entry else {return [:]}
        let base = frames.keys.filter { !added.contains($0) }.sorted()
        guard !added.isEmpty, !base.isEmpty, added.count <= 64,
              let main=base.compactMap({frames[$0]}).max(by:{
                  simd_length_squared($0.hi-$0.lo) < simd_length_squared($1.hi-$1.lo)
              }) else {return [:]}
        let dimensions=main.hi-main.lo
        let axis=entry.axis
        let gap=max(dimensions.max(),0.001)*0.19
        func covers(_ a:Bounds,_ b:Bounds) -> Bool {
            (0..<3).allSatisfy { $0==axis || (a.hi[$0]>b.lo[$0] && a.lo[$0]<b.hi[$0]) }
        }
        var result=[String:Placement]()
        var occupied=[Bounds]()
        let fresh=added.sorted()
        for key in fresh {
            guard let box=frames[key] else {continue}
            let contacts=base.compactMap {frames[$0]}.filter {covers(box,$0)}
            guard let low=contacts.map({$0.lo[axis]}).min(),let high=contacts.map({$0.hi[axis]}).max(),
                  box.lo[axis]<=high+gap*0.1,box.hi[axis]>=low-gap*0.1 else {continue}
            let center=(box.hi+box.lo)/2
            let positive=entry.positive
            var rim=center,edge=center,delta=SIMD3<Float>.zero
            rim[axis]=positive ? high : low
            let taken=occupied.filter{covers(box,$0)}
            let surface=positive ? max(high,taken.map{$0.hi[axis]}.max() ?? high) :
                                  min(low,taken.map{$0.lo[axis]}.min() ?? low)
            edge[axis]=surface+(positive ? gap : -gap)
            delta[axis]=edge[axis]-(positive ? box.lo[axis] : box.hi[axis])
            occupied.append(box.translated(delta))
            result[key]=Placement(offset:delta,rim:rim,edge:edge)
        }
        return result
    }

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


extension BuildGuideReport {
    /// Compare adjacent step occurrences, never BOM row IDs. A change of
    /// subassembly with no shared geometry has no reliable earlier context.
    func illustration(_ index:Int) -> GuideStepView? {
        guard let steps=guide?.steps,steps.indices.contains(index) else {return nil}
        let row=steps[index]
        var view=GuideStepView(run:run,index:index,title:row.title,items:stepItems(row))
        if row.print_step == true { return view }
        if let additions=row.add_occurrences {
            view.specified=true
            view.entry=row.insert_from.flatMap(GuideLayout.Face.init(rawValue:))
            view.added=view.keys.intersection(additions)
        } else if index>0, let now=row.occurrences, let prior=steps[index-1].occurrences {
            let shared=Set(now).intersection(prior)
            guard !shared.isEmpty else {return view}
            // Legacy pages only know what was visible. If a later page shows
            // all fasteners together again, don't tell the user to refit them.
            view.added=view.keys.subtracting(prior)
            for earlier in steps.prefix(index-1) where !view.added.isEmpty {
                if let seen=earlier.occurrences, !shared.isDisjoint(with:seen) {
                    view.added.subtract(seen)
                }
            }
        }
        return view
    }
}

struct GuideSequence: View {
    let report: BuildGuideReport
    let steps: [BuildGuideReport.Step]
    let model: ReviewScene?
    @Binding var index: Int
    let horizontal: Bool

    private func page(_ i:Int) -> some View {
        let picture = report.illustration(i)
        let current = i==index
        return Button { index=i } label: {
            VStack(alignment:.leading,spacing:5) {
                MiniCanvas(model:model,keys:picture?.keys ?? [],accent:picture?.added ?? [],wide:true)
                    .frame(height:horizontal ? 52 : 74)
                    .overlay(alignment:.topLeading) {
                        Text(String(i+1)).font(.system(size:12,weight:.bold,design:.rounded))
                            .foregroundStyle(current ? .black : .white).padding(.horizontal,6).frame(height:21)
                            .background(current ? OutpacePalette.teal : Color.black.opacity(0.72),in:RoundedRectangle(cornerRadius:6))
                            .padding(3)
                    }
                Text(steps[i].title).font(.system(size:12,weight:current ? .semibold : .regular))
                    .multilineTextAlignment(.leading).lineLimit(horizontal ? 2 : nil)
                    .fixedSize(horizontal:false,vertical:true)
                    .foregroundStyle(current ? OutpacePalette.teal : .primary)
                    .frame(maxWidth:.infinity,alignment:.leading)
            }.padding(6).frame(width:horizontal ? 132 : 164)
                .background(current ? OutpacePalette.teal.opacity(0.11) : Color.white.opacity(0.025),in:RoundedRectangle(cornerRadius:10))
                .overlay(RoundedRectangle(cornerRadius:10).stroke(current ? OutpacePalette.teal : .clear,lineWidth:1.5))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).help(steps[i].title)
            .accessibilityLabel("Step \(i+1) of \(steps.count). \(steps[i].title)")
            .accessibilityAddTraits(current ? .isSelected : [])
            .accessibilityIdentifier("assembly-step-\(i+1)").id(i)
    }

    var body: some View {
        ScrollViewReader { reader in
            ScrollView(horizontal ? .horizontal : .vertical) {
                if horizontal {
                    LazyHStack(alignment:.top,spacing:8) {
                        ForEach(steps.indices,id:\.self) { page($0) }
                    }.padding(8)
                } else {
                    LazyVStack(spacing:10) {
                        ForEach(steps.indices,id:\.self) { page($0) }
                    }.padding(10)
                }
            }
            .onChange(of:index,initial:true) { _,i in reader.scrollTo(i,anchor:.center) }
            .onChange(of:horizontal) { _,_ in reader.scrollTo(index,anchor:.center) }
        }.background(Color.black.opacity(0.15))
    }
}

struct GuideCanvas: View {
    let model: ReviewScene
    let step: GuideStepView
    @Binding var selected: String?
    @Binding var separate: Bool
    @State private var illustration: ReviewScene?
    @State private var closeUp=false
    @State private var reset=0

    private var canFocus:Bool {
        !step.added.isEmpty && step.added.count < step.keys.count && selected == nil
    }

    private func render(_ size:CGSize) {
        let keys=selected.map {Set([$0])} ?? step.keys
        let view=ReviewScene(guide:model,parts:keys,separated:selected == nil && separate,
                             accent:selected == nil ? step.added : keys,entry:step.entry)
        view?.frameIllustration(focus:closeUp && canFocus ? step.added : [],
                                aspect:Float(size.width/max(size.height,1)))
        illustration=view
    }
    private var hint:String {
        if selected != nil {return "Isolated part"}
        if !separate || step.keys.count < 2 {return "Drag to rotate"}
        return step.entry == nil ? "Spacing only" : "Planned entry · check fit"
    }
    private struct DrawingState: Equatable {
        let step:Int
        let face:GuideLayout.Face?
        let selection:String?
        let exploded, detail:Bool
        let reset:Int
    }
    private var drawingState:DrawingState {
        DrawingState(step:step.index,face:step.entry,selection:selected,exploded:separate,detail:closeUp,reset:reset)
    }
    private var drawing:some View {
            GeometryReader { proxy in
                ZStack {
                    if let illustration {
                        CanvasView(model:illustration,reset:reset,select:{ key,_ in
                            if step.keys.count > 1, let key, step.keys.contains(key) {selected = selected == key ? nil : key}
                            else {selected=nil}
                        }).accessibilityLabel("Rotatable assembly illustration")
                    } else {
                        Label("No CAD view for these parts",systemImage:"cube.transparent")
                            .foregroundStyle(.secondary)
                    }
                }.frame(maxWidth:.infinity,maxHeight:.infinity)
                    .onAppear {render(proxy.size)}
                    .onChange(of:proxy.size) { _,size in
                        illustration?.frameIllustration(focus:closeUp && canFocus ? step.added : [],
                            aspect:Float(size.width/max(1,size.height)))
                    }
                    .onChange(of:drawingState) { previous, next in
                        if previous.step != next.step || previous.selection != next.selection {closeUp=false}
                        render(proxy.size)
                    }
            }
    }
    var body: some View {
        VStack(spacing:0) {
            HStack(spacing:8) {
                if let selected {
                    Button("All parts",systemImage:"square.grid.2x2") { self.selected=nil }
                    Text(step.items.first(where:{$0.occurrences.contains(selected)})?.item ?? selected)
                        .font(.callout.bold()).lineLimit(1)
                } else if step.keys.count == 1 {
                    Label("Single part",systemImage:"cube").font(.callout.bold()).foregroundStyle(OutpacePalette.teal)
                } else {
                    Picker("Layout",selection:$separate) {
                        Text("In place").tag(false)
                        Text("Exploded").tag(true)
                    }.pickerStyle(.segmented).labelsHidden().frame(maxWidth:174)
                    if canFocus {
                        Button {closeUp.toggle()} label: {
                            Label(closeUp ? "Fit all" : "Detail",systemImage:closeUp ? "arrow.down.right.and.arrow.up.left" : "plus.magnifyingglass")
                        }.accessibilityIdentifier("guide-detail")
                    }
                }
                Spacer(minLength:0)
                Button {reset += 1; closeUp=false} label: {Image(systemName:"arrow.counterclockwise")}
                    .help("Reset view").accessibilityLabel("Reset assembly view")
            }.controlSize(.small).padding(.horizontal,10).padding(.top,9)
            drawing
            HStack {
                if canFocus {
                    Circle().fill(OutpacePalette.teal).frame(width:7,height:7)
                    Text(step.specified ? "Fit this step" : "New in view").foregroundStyle(OutpacePalette.teal)
                }
                Spacer(minLength:0)
                Text(hint)
                    .foregroundStyle(.secondary)
            }.font(.caption).padding(.horizontal,12).padding(.bottom,9)
        }.background(MiniCanvas.paper,in:RoundedRectangle(cornerRadius:13)).clipShape(RoundedRectangle(cornerRadius:13))
    }
}
