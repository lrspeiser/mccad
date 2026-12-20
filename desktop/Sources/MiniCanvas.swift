import SwiftUI
import SceneKit

/// A small static view of signed geometry. Only the main canvas owns a live SCNView.
struct MiniCanvas: View {
    let model: ReviewScene?
    let keys: Set<String>
    var accent: Set<String> = []
    var symbol = "cube.transparent"
    var format: String?
    var wide = false
    @State private var image: NSImage?
    private struct Identity: Hashable {
        let model: ObjectIdentifier?
        let keys, accent: Set<String>
        let wide: Bool
    }
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius:8).fill(Self.paper)
            if let image {
                Image(nsImage:image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius:8))
            } else if let format {
                VStack(spacing:3) {
                    Image(systemName:symbol).font(.system(size:15))
                    Text(format.uppercased()).font(.system(size:10,weight:.bold,design:.rounded))
                        .lineLimit(1).minimumScaleFactor(0.65)
                }.padding(3).foregroundStyle(OutpacePalette.teal)
            } else {
                Image(systemName:symbol).foregroundStyle(.secondary)
            }
        }
        .accessibilityHidden(true)
        .task(id:Identity(model:model.map(ObjectIdentifier.init),keys:keys,accent:accent,wide:wide)) {
            image = nil
            guard let model, !keys.isEmpty else { return }
            await Task.yield()
            guard !Task.isCancelled else { return }
            image = model.miniature(keys,accent:accent,wide:wide)
        }
    }

    static let paper = Color(red:0.09,green:0.145,blue:0.17)
}

/// Scoped to one model. The image cache never retains another revision or its nodes.
final class MiniCanvasImages {
    private let cache = NSCache<NSString,NSImage>()
    private lazy var renderer = MTLCreateSystemDefaultDevice().map { SCNRenderer(device:$0, options:nil) }
    init() {
        cache.countLimit = 80
        cache.totalCostLimit = 16 * 1024 * 1024
    }

    func image(_ parts:Set<String>, accent:Set<String>, wide:Bool, in model:ReviewScene) -> NSImage? {
        guard !parts.isEmpty, parts.count <= 256, let renderer else { return nil }
        let token = (wide ? "W" : "S") + parts.sorted().map {
            (accent.contains($0) ? "+" : "-") + String($0.utf8.count) + ":" + $0
        }.joined()
        if let hit=cache.object(forKey:token as NSString) {return hit}
        guard let scene=ReviewScene(guide:model,parts:parts,separated:wide && !accent.isEmpty,accent:accent) else {return nil}
        let size = wide ? CGSize(width:288,height:160) : CGSize(width:208,height:208)
        scene.frameIllustration(focus:[],aspect:Float(size.width / size.height))
        renderer.scene=scene.scene
        renderer.pointOfView=scene.camera
        defer { renderer.pointOfView=nil;renderer.scene=nil }
        let result=renderer.snapshot(atTime:0, with:size, antialiasingMode:.multisampling2X)
        cache.setObject(result,forKey:token as NSString,cost:Int(size.width*size.height*4))
        return result
    }
}
