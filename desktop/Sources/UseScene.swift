import SwiftUI
import SceneKit
import Metal

/// A local illustration. No URLs, scripts, meshes, measurements or CAD handles.
struct UseScene: Codable, Equatable {
    struct Part: Codable, Equatable {
        let shape: String
        let center, size: [Double]
        let finish: String
        var rotation: [Double]?
    }
    let caption: String
    let parts: [Part]
    var motion: [[Double]]?
    var sequence: MotionSequence? = nil
}

struct InUsePicture: View {
    let scene: UseScene
    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            if let image = UseRenderer.picture(scene) {
                Image(nsImage: image).resizable().scaledToFit()
                    .background(LinearGradient(colors: [Color(red:0.13, green:0.22, blue:0.26),
                                                      OutpacePalette.surface], startPoint:.top, endPoint:.bottom))
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                    .accessibilityLabel(scene.caption)
            }
            Text("Illustration · " + scene.caption).font(.caption)
                .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
        }
    }
}

enum UseRenderer {
    static let cache: NSCache<NSData, NSImage> = {
        let cache = NSCache<NSData, NSImage>()
        cache.countLimit = 24
        return cache
    }()

    static func material(_ finish: String) -> SCNMaterial {
        let material = SCNMaterial()
        let rgb: (CGFloat, CGFloat, CGFloat)
        switch finish {
        case "steel": rgb = (0.69, 0.76, 0.81)
        case "wood": rgb = (0.60, 0.42, 0.28)
        case "rubber": rgb = (0.13, 0.18, 0.21)
        case "ceramic": rgb = (0.88, 0.86, 0.77)
        case "contact": rgb = (1.0, 0.60, 0.16)
        case "moving": rgb = (0.09, 0.73, 0.66)
        default: rgb = (0.33, 0.46, 0.54)
        }
        material.diffuse.contents = NSColor(srgbRed:rgb.0, green:rgb.1, blue:rgb.2, alpha:1)
        material.lightingModel = .blinn
        material.shininess = finish == "steel" ? 0.55 : 0.24
        material.specular.contents = NSColor(white: finish == "steel" ? 0.8 : 0.22, alpha:1)
        return material
    }

    static func node(_ part: UseScene.Part) -> SCNNode? {
        guard part.center.count == 3, part.center.allSatisfy({abs($0) <= 100}),
              part.size.count == 3, part.size.allSatisfy({$0 > 0 && $0 <= 160}) else {return nil}
        let s = part.size.map { CGFloat(max(0.05,$0)) }
        let geometry: SCNGeometry
        switch part.shape {
        case "box":
            geometry = SCNBox(width:s[0], height:s[1], length:s[2], chamferRadius:s.min()! * 0.2)
        case "cylinder", "wheel": geometry = SCNCylinder(radius:0.5, height:1)
        case "capsule": geometry = SCNCapsule(capRadius:0.5, height:4)
        case "sphere": geometry = SCNSphere(radius:0.5)
        case "ring": geometry = SCNTorus(ringRadius:0.445, pipeRadius:0.055)
        default: return nil
        }
        geometry.firstMaterial = material(part.finish)
        let object = SCNNode(geometry:geometry)
        if part.shape != "box" {
            let height = part.shape == "ring" ? 0.11 : part.shape == "capsule" ? 4.0 : 1.0
            object.scale = SCNVector3(s[0], s[1]/height, s[2])
        }
        if part.shape == "wheel" {
            let hub = SCNNode(geometry:SCNCylinder(radius:0.22,height:1.16))
            hub.geometry?.firstMaterial = material("steel")
            object.addChildNode(hub)
        }
        let p = part.center
        object.position = SCNVector3(p[0],p[1],p[2])
        if let r = part.rotation, r.count == 3, r.allSatisfy({abs($0) <= 360}) {
            object.eulerAngles = SCNVector3(r[0] * .pi/180, r[1] * .pi/180, r[2] * .pi/180)
        }
        return object
    }

    static func picture(_ spec: UseScene) -> NSImage? {
        guard (2...24).contains(spec.parts.count) else {return nil}
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        guard let key = try? encoder.encode(spec) as NSData else { return nil }
        if let prior = cache.object(forKey:key) { return prior }
        guard let device = MTLCreateSystemDefaultDevice() else { return nil }
        let world = SCNScene()
        let root = world.rootNode
        let eye = SCNNode()
        eye.camera = SCNCamera()
        eye.camera?.usesOrthographicProjection = true
        eye.position = SCNVector3(160, 245, 520)
        eye.look(at:SCNVector3Zero)
        eye.camera?.zFar = 1400
        root.addChildNode(eye)
        var lo = SIMD3<Float>(repeating:.greatestFiniteMagnitude)
        var hi = -lo
        func include(_ v: SIMD3<Float>) {
            lo = simd_min(lo, v)
            hi = simd_max(hi, v)
        }
        for part in spec.parts {
            guard let object = node(part) else { return nil }
            root.addChildNode(object)
            let (a,b) = object.boundingBox
            for x in [a.x,b.x] {
                for y in [a.y,b.y] {
                    for z in [a.z,b.z] {
                        include(eye.simdConvertPosition(SIMD3(Float(x),Float(y),Float(z)), from:object))
                    }
                }
            }
        }
        if let points = spec.motion, points.count == 2,
           points.allSatisfy({ $0.count == 3 && $0.allSatisfy { abs($0) <= 100 } }) {
            let ends = points.map { SIMD3(Float($0[0]),Float($0[1]),Float($0[2])) }
            let delta = ends[1] - ends[0]
            let length = simd_length(delta)
            if length > 0.1 {
                for end in ends { include(eye.simdConvertPosition(end, from:root)) }
                let arrow = SCNNode()
                arrow.simdPosition = ends[0]
                arrow.simdOrientation = simd_quatf(from:SIMD3(0,1,0),to:simd_normalize(delta))
                let h = CGFloat(length)
                let tip = min(h * 0.4, CGFloat(hi.x-lo.x) * 0.07)
                let stem = SCNNode(geometry:SCNCylinder(radius:tip*0.12,height:h-tip))
                stem.position.y = (h-tip)/2
                let cone = SCNNode(geometry:SCNCone(topRadius:0,bottomRadius:tip*0.44,height:tip))
                cone.position.y = h-tip/2
                for piece in [stem,cone] {
                    piece.geometry?.firstMaterial = material("contact")
                    arrow.addChildNode(piece)
                }
                root.addChildNode(arrow)
            }
        }
        let center = (lo + hi) * 0.5
        let extent = hi - lo
        eye.simdPosition = eye.simdConvertPosition(SIMD3(center.x, center.y, 0), to:root)
        eye.camera?.orthographicScale = Double(max(extent.y,extent.x/2)) * 0.54
        func light(_ kind: SCNLight.LightType, _ power: CGFloat, _ position: SCNVector3) {
            let node = SCNNode()
            node.light = SCNLight()
            node.light?.type = kind
            node.light?.intensity = power
            node.position = position
            if kind != .ambient {node.look(at:SCNVector3Zero)}
            root.addChildNode(node)
        }
        light(.ambient,340,SCNVector3Zero)
        light(.directional,900,SCNVector3(-130,230,150))
        light(.directional,640,SCNVector3(160,130,-140))
        let renderer = SCNRenderer(device:device,options:nil)
        renderer.scene = world
        renderer.pointOfView = eye
        let image = renderer.snapshot(atTime:0,with:CGSize(width:840,height:420),antialiasingMode:.multisampling4X)
        cache.setObject(image,forKey:key)
        return image
    }
}
