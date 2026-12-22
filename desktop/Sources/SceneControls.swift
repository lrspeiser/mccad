import SwiftUI
import simd

struct SceneControls: View {
    @ObservedObject var state: ReviewState
    let environment: Bool
    let openEnvironment: () -> Void
    var develop: ((SceneContents.Group) -> Void)? = nil
    @State private var expanded = false
    @State private var details = Set<String>()
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric

    private var scene: SceneContents { state.contents }

    private func eye(_ members:Set<String>, _ title:String) -> some View {
        let visible = members.subtracting(state.hidden).count
        let all = visible == members.count
        let label = (all ? "Hide " : "Show ") + title
        return Button { state.showMembers(members,visible:!all) } label: {
            Image(systemName:all ? "eye" : visible == 0 ? "eye.slash" : "eye.circle")
                .foregroundStyle(visible == 0 ? Color.secondary : OutpacePalette.teal)
                .frame(width:24,height:24).contentShape(Rectangle())
        }.buttonStyle(.plain).help(label).accessibilityLabel(label)
            .accessibilityValue("\(visible) of \(members.count) shown")
    }

    private func summary(_ keys:Set<String>) -> String {
        "\(keys.subtracting(state.hidden).count)/\(keys.count)"
    }

    private func reference(_ group:SceneContents.Group) -> some View {
        let open = details.contains(group.id)
        return VStack(alignment:.leading,spacing:1) {
            HStack(spacing:5) {
                eye(group.members,group.title)
                Button {
                    if open { details.remove(group.id) } else { details.insert(group.id) }
                } label: {
                    HStack(spacing:5) {
                        Image(systemName:open ? "chevron.down" : "chevron.right").font(.caption2)
                        VStack(alignment:.leading,spacing:1) {
                            Text(group.title).fontWeight(.medium).lineLimit(2)
                            Text(group.kind + " · " + summary(group.members) + " shown")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer(minLength:0)
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain).help("Show individual elements")
                Button("Place near") { state.placeNear(group) }
                    .help("Preview the product beside " + group.title)
                    .accessibilityIdentifier("place-near-" + group.id)
            }.padding(.vertical,3)
            if open {
                ForEach(group.members.sorted(),id:\.self) { key in
                    HStack(spacing:6) {
                        eye([key],SceneContents.label(key))
                        Text(SceneContents.label(key)).lineLimit(2).help(key)
                        Spacer()
                        Button("Locate") {
                            state.showMembers([key],visible:true)
                            state.highlight([key])
                        }.buttonStyle(.link)
                    }.padding(.leading,27)
                }
            }
        }
    }

    private func placement(_ preview:ProximityPreview) -> some View {
        let target = preview.target
        return VStack(alignment:.leading,spacing:8) {
            HStack {
                Label(target.title,systemImage:"move.3d").font(.headline)
                Spacer()
                Button("Reset view",action:state.endPlacement).accessibilityIdentifier("end-placement")
            }
            Picker("Side",selection:Binding(get:{preview.side},set:{
                state.placeNear(target,side:$0,gap:preview.gapMM)
            })) {
                ForEach(ProximityPreview.Side.allCases,id:\.self) { Text($0.rawValue) }
            }.pickerStyle(.segmented)
            HStack {
                Text("Box gap")
                Slider(value:Binding(get:{preview.gapMM},set:{
                    state.placeNear(target,side:preview.side,gap:$0)
                }),in:0...max(10,Double(simd_length(preview.scene.sizeMetres))*500))
                Text(measures.length(preview.gapMM)).monospacedDigit()
            }
            Text("Product and target only. The gap is between bounding boxes. Check actual clearances separately.")
                .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
        }
    }

    private var elements:some View {
        VStack(alignment:.leading,spacing:4) {
            HStack {
                Text("Environmental elements").font(.headline)
                Spacer()
                Button(scene.external.isSubset(of:state.hidden) ? "Overlay environment" : "Product only") {
                    state.showMembers(scene.external,visible:scene.external.isSubset(of:state.hidden))
                    state.focusProduct(nil)
                    if !scene.external.isSubset(of:state.hidden) { state.resetCamera() }
                }.accessibilityIdentifier("toggle-environment")
            }
            HStack(spacing:5) {
                if state.assemblyColors == .contrast {
                    Circle().fill(Color(nsColor:PartContrast.color(ReviewScene.referenceTint))).frame(width:9,height:9)
                }
                Text("References only · excluded from product parts").font(.caption).foregroundStyle(.secondary)
            }
            ScrollView {
                VStack(spacing:3) {
                    ForEach(scene.references) { group in reference(group) }
                }
            }.frame(maxHeight:182).fixedSize(horizontal:false,vertical:true)
        }
    }

    private var product:some View {
        VStack(alignment:.leading,spacing:6) {
            HStack {
                if scene.canGroup {
                    Button {
                        expanded.toggle()
                    } label: {
                        Label("Product groups · \(scene.groups.count)",systemImage:expanded ? "chevron.down" : "chevron.right")
                    }.buttonStyle(.plain).accessibilityIdentifier("product-groups")
                }
                Spacer(minLength:2)
                if !scene.references.isEmpty {
                    eye(scene.external,"environmental elements")
                    Button("Environment · " + summary(scene.external),action:openEnvironment)
                        .buttonStyle(.link).help("Open the Environment chat and place the product near a reference")
                }
            }
            if expanded && scene.canGroup {
                HStack {
                    if let focused = scene.focusedGroup(hidden:state.hidden), let develop {
                        Button("Develop copy of " + focused.title) { develop(focused) }
                            .lineLimit(1).accessibilityIdentifier("develop-group")
                    } else {
                        Text("Focus a group, then ask for changes here.").foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Full product") { state.focusProduct(nil); state.resetCamera() }
                }
                ScrollView {
                    VStack(spacing:2) {
                        ForEach(scene.groups) { group in
                            HStack(spacing:6) {
                                eye(group.members,group.title)
                                Text(group.title).lineLimit(1)
                                Spacer()
                                Text(summary(group.members)).foregroundStyle(.secondary)
                                Button("Focus") { state.focusProduct(group) }
                                    .accessibilityIdentifier("focus-group-" + group.key)
                            }
                        }
                    }
                }.frame(maxHeight:154).fixedSize(horizontal:false,vertical:true)
            }
        }
    }

    var body: some View {
        VStack(spacing:0) {
            Group {
                if environment {
                    if let preview = state.proximity { placement(preview) }
                    else { elements }
                } else { product }
            }.font(.callout).controlSize(.small).padding(.horizontal,14).padding(.vertical,9)
            Divider()
        }
    }
}
