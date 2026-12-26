import AppKit
import Foundation
import SceneKit
import simd

struct Bounds {
    var lo = SIMD3<Float>(repeating: .infinity)
    var hi = SIMD3<Float>(repeating: -.infinity)

    mutating func include(_ value: SIMD3<Float>) {
        lo = simd_min(lo, value)
        hi = simd_max(hi, value)
    }

    var corners: [SIMD3<Float>] {
        (0..<8).map { bits in
            SIMD3(bits & 1 == 0 ? lo.x : hi.x, bits & 2 == 0 ? lo.y : hi.y,
                  bits & 4 == 0 ? lo.z : hi.z)
        }
    }

    func translated(_ offset: SIMD3<Float>) -> Bounds {
        Bounds(lo: lo + offset, hi: hi + offset)
    }

    func overlaps(_ other: Bounds) -> Bool {
        let common = simd_min(hi, other.hi) - simd_max(lo, other.lo)
        return common.x > 1e-5 && common.y > 1e-5 && common.z > 1e-5
    }
}

struct CADWireframe: Decodable {
    let polylines_mm: [[[Float]]]
}

final class ReviewScene {
    weak var drawingView: SCNView?
    private lazy var miniatures = MiniCanvasImages()
    func miniature(_ keys:Set<String>, accent:Set<String>, wide:Bool) -> NSImage? {
        miniatures.image(keys,accent:accent,wide:wide,in:self)
    }
    let scene = SCNScene()
    let camera = SCNNode()
    private let aim = SCNNode()
    private var indexed: [String: SCNNode] = [:]
    private var bounds: [String: Bounds] = [:]
    private var homes: [String: SIMD3<Float>] = [:]
    private var annotations: [SCNNode] = []
    private var meshIDs: [String:Int] = [:]
    private var contrastShades: [String:Int]?
    private(set) var partShades: [String:Int] = [:]
    private var emphasized: String?
    private var originalColors: [String: [Any?]] = [:]
    private var scaleNode: SCNNode?
    private var edgeWireframe: SCNNode?
    private var showingWireframe = false
    private var scaleBounds: Bounds?
    private var previous: String?
    private var total = Bounds()

    var names: [String] { indexed.keys.sorted() }
    var modelBounds: Bounds { total }
    func combinedBounds(_ keys:Set<String>) -> Bounds? {
        guard !keys.isEmpty else { return nil }
        var combined = Bounds()
        for key in keys {
            guard let box = bounds[key] else { return nil }
            combined.include(box.lo)
            combined.include(box.hi)
        }
        return combined
    }

    /// Only called on a disposable preview scene. Compute every pose from home.
    func placeProduct(_ product:Set<String>, near target:SceneContents.Group,
                      side:ProximityPreview.Side, gapMM:Double) throws -> ProximityPreview {
        guard product.isDisjoint(with:target.members), gapMM.isFinite, (0...100000).contains(gapMM),
              let a = combinedBounds(product), let b = combinedBounds(target.members) else {
            throw ReviewError.invalid("Choose a reference and a valid gap for this model.")
        }
        let move = ProximityPreview.translation(product:a,target:b,side:side,gapMM:gapMM)
        let hidden = Set(names).subtracting(product).subtracting(target.members)
        for (key,node) in indexed {
            node.isHidden = hidden.contains(key)
            if let home = homes[key] { node.simdWorldPosition = product.contains(key) ? home + move : home }
        }
        var combined = a.translated(move)
        combined.include(b.lo)
        combined.include(b.hi)
        resetCamera(framing:combined)
        return ProximityPreview(scene:self,target:target,hidden:hidden,offset:move,gapMM:gapMM,side:side)
    }

    func boundsForPair(_ pair:[String]) -> Bounds? {
        let boxes = pair.compactMap { bounds[$0] }
        guard boxes.count == 2 else { return nil }
        var frame = boxes[0]
        for point in boxes[1].corners { frame.include(point) }
        return frame
    }
    var framingBounds: Bounds {
        var combined = total
        if let scaleBounds { for corner in scaleBounds.corners { combined.include(corner) } }
        return combined
    }
    var cameraTarget: SIMD3<Float> { aim.simdPosition }
    private var section: SectionPlane?
    var sizeMetres: SIMD3<Float> { total.hi - total.lo }

    // The viewer uses Y-up metres. Report the world-aligned envelope in CAD XYZ.
    func envelopeMM(_ key:String) -> [Double]? {
        guard let b=bounds[key] else { return nil }
        let d = (b.hi-b.lo)*1000
        return [Double(d.x), Double(d.z), Double(d.y)]
    }

    func centre(of part: String) -> SIMD3<Float>? {
        bounds[part].map { ($0.lo + $0.hi) / 2 }
    }

    init(data: Data) throws {
        func invalid() -> ReviewError { .invalid("The bundle contains an unsupported or invalid GLB.") }
        func uint(_ offset: Int) -> Int {
            data.withUnsafeBytes { Int(UInt32(littleEndian: $0.loadUnaligned(fromByteOffset: offset, as: UInt32.self))) }
        }
        guard data.count >= 28, Data(data.prefix(4)) == Data("glTF".utf8),
              uint(4) == 2, uint(8) == data.count else { throw invalid() }
        let jsonEnd = 20 + uint(12)
        guard jsonEnd + 8 <= data.count, uint(16) == 0x4E4F534A,
              uint(jsonEnd + 4) == 0x004E4942, jsonEnd + 8 + uint(jsonEnd) == data.count,
              let doc = try JSONSerialization.jsonObject(with: data.subdata(in: 20..<jsonEnd)) as? JSONObject,
              let views = doc["bufferViews"] as? [JSONObject],
              let accessors = doc["accessors"] as? [JSONObject],
              let meshes = doc["meshes"] as? [JSONObject],
              let nodes = doc["nodes"] as? [JSONObject],
              let scenes = doc["scenes"] as? [JSONObject], let first = scenes.first,
              let roots = first["nodes"] as? [Int]
        else { throw invalid() }
        let bin = jsonEnd + 8
        let materials = doc["materials"] as? [JSONObject] ?? []

        func accessor(_ id: Int, expected: Int, width: Int) throws -> (offset: Int, count: Int) {
            guard accessors.indices.contains(id),
                  let v = accessors[id]["bufferView"] as? Int, views.indices.contains(v),
                  let count = accessors[id]["count"] as? Int, count > 0, count <= 10_000_000,
                  let size = views[v]["byteLength"] as? Int, size >= 0,
                  accessors[id]["componentType"] as? Int == expected,
                  views[v]["buffer"] as? Int == 0,
                  views[v]["byteStride"] == nil
            else { throw invalid() }
            let start = views[v]["byteOffset"] as? Int ?? 0
            let extra = accessors[id]["byteOffset"] as? Int ?? 0
            guard start >= 0, extra >= 0, size <= data.count - bin,
                  start <= data.count - bin - size, extra <= size, count * width <= size - extra
            else { throw invalid() }
            return (bin + start + extra, count)
        }

        var built: [Int: SCNGeometry] = [:]
        func resolvedMesh(_ id: Int) throws -> SCNGeometry {
            if let known = built[id] { return known }
            guard meshes.indices.contains(id),
                  let faces = meshes[id]["primitives"] as? [JSONObject], let first = faces.first,
                  let attribs = first["attributes"] as? [String: Int], let pos = attribs["POSITION"]
            else { throw invalid() }
            let xyz = try accessor(pos, expected: 5126, width: 12)
            let vertices: [SIMD3<Float>] = data.withUnsafeBytes { buffer in
                (0..<xyz.count).map { n in
                    let location = xyz.offset + n * 12
                    return SIMD3(
                        buffer.loadUnaligned(fromByteOffset: location, as: Float.self),
                        buffer.loadUnaligned(fromByteOffset: location + 4, as: Float.self),
                        buffer.loadUnaligned(fromByteOffset: location + 8, as: Float.self)
                    )
                }
            }
            guard vertices.allSatisfy({ $0.x.isFinite && $0.y.isFinite && $0.z.isFinite })
            else { throw invalid() }
            var normals = Array(repeating: SIMD3<Float>.zero, count: vertices.count)
            var elements: [SCNGeometryElement] = [], finishes: [SCNMaterial] = []
            for face in faces {
                guard let details = face["attributes"] as? [String: Int], details["POSITION"] == pos,
                      let id = face["indices"] as? Int, (face["mode"] as? Int ?? 4) == 4
                else { throw invalid() }
                let info = try accessor(id, expected: 5125, width: 4)
                guard info.count.isMultiple(of: 3) else { throw invalid() }
                try data.withUnsafeBytes { buffer in
                    for i in stride(from: 0, to: info.count, by: 3) {
                        func index(_ n: Int) -> Int {
                            Int(buffer.loadUnaligned(fromByteOffset: info.offset + 4 * (i + n), as: UInt32.self))
                        }
                        let (a, b, c) = (index(0), index(1), index(2))
                        guard vertices.indices.contains(a), vertices.indices.contains(b),
                              vertices.indices.contains(c) else { throw invalid() }
                        let normal = simd_cross(vertices[b] - vertices[a], vertices[c] - vertices[a])
                        normals[a] += normal; normals[b] += normal; normals[c] += normal
                    }
                }
                elements.append(SCNGeometryElement(
                    data: data.subdata(in: info.offset..<(info.offset + info.count * 4)),
                    primitiveType: .triangles, primitiveCount: info.count / 3, bytesPerIndex: 4
                ))
                let material = SCNMaterial()
                material.lightingModel = .blinn
                material.isDoubleSided = true
                if let index = face["material"] as? Int, materials.indices.contains(index),
                   let info = materials[index]["pbrMetallicRoughness"] as? JSONObject,
                   let color = info["baseColorFactor"] as? [Double], color.count == 4 {
                    material.diffuse.contents = NSColor(srgbRed: color[0], green: color[1],
                        blue: color[2], alpha: 1)
                    material.transparency = CGFloat(color[3])
                } else {
                    material.diffuse.contents = NSColor(srgbRed: 0.56, green: 0.65, blue: 0.71, alpha: 1)
                }
                material.specular.contents = NSColor(white: 0.42, alpha: 1)
                material.shininess = 22
                finishes.append(material)
            }
            let geometry = SCNGeometry(sources: [
                SCNGeometrySource(vertices: vertices.map { SCNVector3($0.x, $0.y, $0.z) }),
                SCNGeometrySource(normals: normals.map {
                    let n = simd_length_squared($0) > 1e-20 ? simd_normalize($0) : SIMD3<Float>(0, 1, 0)
                    return SCNVector3(n.x, n.y, n.z)
                })
            ], elements: elements)
            geometry.materials = finishes
            built[id] = geometry
            return geometry
        }

        var seen = Set<Int>()
        func place(_ id: Int, in parent: SCNNode, depth: Int) throws {
            guard depth < 96, nodes.indices.contains(id), seen.insert(id).inserted
            else { throw invalid() }
            let raw = nodes[id], node = SCNNode()
            if let encoded = raw["matrix"] {
                guard let numbers = encoded as? [NSNumber], numbers.count == 16 else { throw invalid() }
                let values = numbers.map(\.floatValue)
                guard values.allSatisfy({ $0.isFinite }) else { throw invalid() }
                node.simdTransform = simd_float4x4(
                    SIMD4(values[0], values[1], values[2], values[3]),
                    SIMD4(values[4], values[5], values[6], values[7]),
                    SIMD4(values[8], values[9], values[10], values[11]),
                    SIMD4(values[12], values[13], values[14], values[15]))
            } else if raw["translation"] != nil || raw["rotation"] != nil || raw["scale"] != nil {
                throw invalid()
            }
            parent.addChildNode(node)
            if let mesh = raw["mesh"] as? Int {
                node.geometry = try resolvedMesh(mesh)
                node.categoryBitMask = 1
                let title = (raw["name"] as? String ?? "part-\(id)")
                let key = title.split(separator: " ").first.map(String.init) ?? "part-\(id)"
                guard indexed[key] == nil else { throw invalid() }
                node.name = key
                indexed[key] = node
                meshIDs[key] = mesh
                let world = worldBounds(node)
                for corner in world.corners { total.include(corner) }
                bounds[key] = world
                homes[key] = node.simdWorldPosition
            }
            for child in raw["children"] as? [Int] ?? [] { try place(child, in: node, depth: depth + 1) }
        }

        for root in roots { try place(root, in: scene.rootNode, depth: 0) }
        guard !indexed.isEmpty else { throw invalid() }
        scene.background.contents = NSColor(srgbRed: 0.092, green: 0.136, blue: 0.17, alpha: 1)
        camera.camera = SCNCamera()
        camera.camera?.fieldOfView = 34
        scene.rootNode.addChildNode(camera)
        scene.rootNode.addChildNode(aim)
        let light = SCNNode()
        light.light = SCNLight()
        light.light?.type = .ambient
        light.light?.intensity = 600
        scene.rootNode.addChildNode(light)
        let sun = SCNNode()
        sun.light = SCNLight()
        sun.light?.type = .directional
        sun.light?.intensity = 1150
        sun.eulerAngles = SCNVector3(-0.85, 0.54, 0.12)
        scene.rootNode.addChildNode(sun)
        resetCamera()
    }

    private func worldBounds(_ node: SCNNode) -> Bounds {
        let (a, b) = node.boundingBox
        let local = Bounds(lo: SIMD3(Float(a.x), Float(a.y), Float(a.z)),
                           hi: SIMD3(Float(b.x), Float(b.y), Float(b.z)))
        var result = Bounds()
        for corner in local.corners {
            let point = node.simdWorldTransform * SIMD4(corner.x, corner.y, corner.z, 1)
            result.include(SIMD3(point.x, point.y, point.z))
        }
        return result
    }

    func applyMotion(_ frame: MotionReview.Frame) {
        previous = nil
        total = Bounds()
        SCNTransaction.begin()
        SCNTransaction.disableActions = true
        for (name, pose) in frame.poses {
            guard let node = indexed[name] else { continue }
            let r = pose.rotation
            let t = pose.origin
            node.simdTransform = simd_float4x4(
                SIMD4(r[0][0], r[1][0], r[2][0], 0),
                SIMD4(r[0][1], r[1][1], r[2][1], 0),
                SIMD4(r[0][2], r[1][2], r[2][2], 0),
                SIMD4(t[0], t[1], t[2], 1))
            homes[name] = node.simdWorldPosition
            let world = worldBounds(node)
            bounds[name] = world
            for corner in world.corners { total.include(corner) }
        }
        SCNTransaction.commit()
    }

    func resetCamera(preset: CameraPreset = .isometric, projection: Projection = .perspective,
                     framing: Bounds? = nil) {
        let bounds = framing ?? total
        let center = (bounds.lo + bounds.hi) / 2
        let radius = max(simd_length(bounds.hi - bounds.lo), 0.04)
        aim.simdPosition = center
        camera.simdPosition = center + simd_normalize(preset.direction) * (1.8 * radius)
        camera.camera?.zNear = Double(radius) * 0.01
        camera.camera?.zFar = Double(radius) * 16
        camera.camera?.usesOrthographicProjection = projection == .parallel
        camera.camera?.orthographicScale = Double(radius) * 0.8
        camera.simdLook(at: center, up: preset.up, localFront: SIMD3(0, 0, -1))
    }

    var pose: ReviewCameraPose { ReviewCameraPose(node: camera, target: cameraTarget) }

    func applyCamera(_ pose: ReviewCameraPose) {
        pose.apply(to: camera)
        aim.simdPosition = pose.target
    }

    func loadWireframe(_ polylines: [[[Float]]]) {
        var points: [SCNVector3] = []
        var segments: [Int32] = []
        for line in polylines where line.count > 1 && line.allSatisfy({ $0.count == 3 }) {
            let base = Int32(points.count)
            points += line.map { SCNVector3($0[0] / 1_000, $0[2] / 1_000, -$0[1] / 1_000) }
            for index in 1..<line.count {
                segments += [base + Int32(index - 1), base + Int32(index)]
            }
        }
        guard !segments.isEmpty else { return }
        let material = SCNMaterial()
        material.diffuse.contents = NSColor(red: 0.46, green: 0.86, blue: 0.98, alpha: 1)
        material.lightingModel = .constant
        let lines = SCNGeometryElement(indices: segments, primitiveType: .line)
        let geometry = SCNGeometry(sources: [SCNGeometrySource(vertices: points)], elements: [lines])
        geometry.materials = [material]
        edgeWireframe?.removeFromParentNode()
        let node = SCNNode(geometry: geometry)
        node.isHidden = true
        scene.rootNode.addChildNode(node)
        edgeWireframe = node
    }

    /// Checkpoints contain final world transforms, not a kinematic trajectory.
    /// Never reconstruct a previous frame by subtracting translations from rotated geometry.
    func poseDiscrepancies(_ changes: [CADIteration.Change]) -> [String] {
        changes.compactMap { change in
            guard let node = indexed[change.occurrence], let home = homes[change.occurrence],
                  simd_distance(node.simdWorldPosition,home) < 0.000001 else { return change.occurrence }
            return nil
        }
    }

    /// A second scene, sharing only immutable mesh data. Never feeds back into placement, picks or export.
    init?(guide source: ReviewScene, parts: Set<String>, separated: Bool, accent: Set<String> = [], entry: GuideLayout.Face? = nil) {
        let keys = parts.sorted()
        guard !keys.isEmpty, keys.allSatisfy({source.indexed[$0] != nil}) else {return nil}
        var frames = [String:Bounds]()
        for key in keys { frames[key] = source.bounds[key] }
        let additions=separated ? GuideLayout.changes(frames,added:accent,entry:entry) : [:]
        let presentation = GuideLayout.offsets(frames,separated:separated && (accent.isEmpty || entry == nil))
        for key in keys {
            guard let original=source.indexed[key], let geom=original.geometry,
                  let frame=frames[key], let offset=additions[key]?.offset ?? presentation[key] else {return nil}
            guard let mesh=geom.copy() as? SCNGeometry else {return nil}
            mesh.shaderModifiers=nil
            let material=SCNMaterial()
            material.isDoubleSided=true
            material.lightingModel = .blinn
            // The guide always uses its own ink, independent of CAD selections and section planes.
            let colors: [NSColor] = [
                NSColor(srgbRed:0.72,green:0.80,blue:0.84,alpha:1),
                NSColor(srgbRed:0.46,green:0.58,blue:0.68,alpha:1),
                NSColor(srgbRed:0.87,green:0.88,blue:0.84,alpha:1)]
            material.diffuse.contents = accent.contains(key) ?
                NSColor(srgbRed:0.13,green:0.89,blue:0.74,alpha:1) : colors[indexed.count % colors.count]
            material.specular.contents=NSColor(white:0.24,alpha:1)
            mesh.materials=[material]
            let node = SCNNode(geometry:mesh)
            node.name = key
            node.simdTransform = original.simdWorldTransform
            // Ignore transient drag offsets in the editable view.
            node.simdPosition = (source.homes[key] ?? original.simdWorldPosition) + offset
            scene.rootNode.addChildNode(node)
            indexed[key]=node
            homes[key]=node.simdWorldPosition
            bounds[key]=frame.translated(offset)
            for p in frame.corners {total.include(p+offset)}
        }
        scene.background.contents = NSColor(srgbRed:0.09,green:0.145,blue:0.17,alpha:1)
        for mark in additions.values {
            alignmentArrow(from:mark.edge,to:mark.rim)
        }
        if separated && accent.isEmpty && keys.count <= 64 {
            var points=[SCNVector3]()
            for key in keys {
                guard let offset=presentation[key], let box=frames[key], simd_length_squared(offset)>0 else {continue}
                let home=(box.hi+box.lo)/2
                for i in 0..<12 {
                    for u:Float in [0,0.6] {
                        let p=home+offset*((Float(i)+u)/12)
                        points.append(SCNVector3(p.x,p.y,p.z))
                    }
                }
            }
            if !points.isEmpty {
                let lines=SCNGeometry(sources:[SCNGeometrySource(vertices:points)],
                    elements:[SCNGeometryElement(indices:points.indices.map{Int32($0)},primitiveType:.line)])
                let finish=SCNMaterial()
                finish.lightingModel = .constant
                finish.diffuse.contents=NSColor(srgbRed:0.5,green:0.99,blue:0.9,alpha:1)
                lines.materials=[finish]
                let guide=SCNNode(geometry:lines)
                guide.categoryBitMask=2
                scene.rootNode.addChildNode(guide)
            }
        }
        for light in source.scene.rootNode.childNodes where light.light != nil {
            scene.rootNode.addChildNode(light.clone())
        }
        camera.camera=SCNCamera()
        camera.camera?.fieldOfView=34
        scene.rootNode.addChildNode(camera)
        scene.rootNode.addChildNode(aim)
        resetCamera(projection:.parallel)
        camera.camera?.orthographicScale = Double(max(simd_length(sizeMetres),0.001))*0.61
    }

    /// The arrow spans the added gap only. Both ends are derived from the
    /// guide scene, with no movement or selectable geometry in the source.
    private func alignmentArrow(from:SIMD3<Float>,to:SIMD3<Float>) {
        let length=simd_distance(to,from)
        guard length>0.000001 else {return}
        let orientation=simd_quatf(from:SIMD3<Float>(0,1,0),to:simd_normalize(to-from))
        let ink=SCNMaterial()
        ink.lightingModel = .constant
        ink.diffuse.contents=NSColor(srgbRed:1,green:0.78,blue:0.30,alpha:1)
        func segment(_ shape:SCNGeometry,_ position:Float) {
            shape.materials=[ink]
            let node=SCNNode(geometry:shape)
            node.simdOrientation=orientation
            node.simdPosition=from+(to-from)*position
            node.categoryBitMask=2
            scene.rootNode.addChildNode(node)
        }
        let span=CGFloat(length)
        segment(SCNCylinder(radius:span*0.036,height:span*0.61),0.365)
        segment(SCNCone(topRadius:0,bottomRadius:span*0.12,height:span*0.29),0.81)
    }

    func setDisplay(_ display: ModelDisplay, section plane: SectionPlane?) {
        section = plane
        showingWireframe = display == .wireframe && edgeWireframe != nil && section == nil
        edgeWireframe?.isHidden = !showingWireframe
        for node in indexed.values {
            guard let geometry = node.geometry else { continue }
            for finish in geometry.materials {
                finish.fillMode = display == .wireframe ? .lines : .fill
            }
            if let plane {
                let axis = plane.worldNormal
                let at = plane.at_mm / 1000
                let comparison = plane.keep == .lower ? ">" : "<"
                geometry.shaderModifiers = [.fragment: """
                    #pragma body
                    float3 reviewWorld = (scn_frame.inverseViewTransform * float4(_surface.position, 1.0)).xyz;
                    if (dot(reviewWorld, float3(\(axis.x), \(axis.y), \(axis.z))) \(comparison) \(at))
                        discard_fragment();
                    """]
            } else {
                geometry.shaderModifiers = nil
            }
        }
    }

    func visibleHit(_ hit: SCNHitTestResult) -> Bool {
        section?.contains(hit.worldCoordinates) ?? true
    }

    func update(active: String?, cadOffset: SIMD3<Float>, highlighted: Set<String>,
                hidden: Set<String>) -> [String] {
        if let previous, let home = homes[previous] { indexed[previous]?.simdWorldPosition = home }
        previous = active
        emphasize(active)
        let world = SIMD3(cadOffset.x, cadOffset.z, -cadOffset.y) / 1000
        if let active, let home = homes[active] { indexed[active]?.simdWorldPosition = home + world }
        for (key, node) in indexed { node.isHidden = showingWireframe || hidden.contains(key) }
        var hits: [String] = []
        if let active, let original = bounds[active], simd_length_squared(world) > 0 {
            let shifted = original.translated(world)
            hits = bounds.compactMap { key, value in key != active && shifted.overlaps(value) ? key : nil }.sorted()
        }
        for box in annotations { box.removeFromParentNode() }
        annotations = []
        let selected = active.map { Set([$0]) } ?? []
        for key in highlighted.union(hits).union(selected).sorted().prefix(60) where !hidden.contains(key) && section == nil {
            guard let original = bounds[key] else { continue }
            let box = key == active ? original.translated(world) : original
            show(box, selected: key == active)
        }
        return hits
    }

    /// Fit the projected bounds instead of the longest diagonal. Long tools
    /// can use the width of the page without clipping in narrow thumbnails.
    func frameIllustration(focus:Set<String>,aspect:Float,eye:SIMD3<Float>? = nil,margin:Double = 1) {
        let boxes = focus.compactMap {bounds[$0]}
        let targets = boxes.isEmpty ? Array(bounds.values) : boxes
        let forward=eye ?? simd_normalize(CameraPreset.isometric.direction)
        let right=simd_normalize(simd_cross(SIMD3<Float>(0,1,0),forward))
        let up=simd_cross(forward,right)
        var frame=Bounds()
        for box in targets {
            for p in box.corners {frame.include(SIMD3(simd_dot(p,right),simd_dot(p,up),simd_dot(p,forward)))}
        }
        let half=(frame.hi-frame.lo)*0.5
        let middle=(frame.hi+frame.lo)*0.5
        let center=right*middle.x+up*middle.y+forward*middle.z
        let radius=max(simd_length(sizeMetres),0.001)
        aim.simdPosition=center
        camera.simdPosition=center+forward*(2*radius)
        camera.simdLook(at:center)
        camera.camera?.zNear=Double(radius)*0.001
        camera.camera?.zFar=Double(radius)*6
        camera.camera?.orthographicScale=Double(max(half.y,half.x/max(aspect,0.1),0.00001))*(boxes.isEmpty ? 1.18 : 1.24)*margin
    }

    func swatch(_ key: String) -> NSColor? {
        guard let hex = partShades[key] else { return nil }
        return PartContrast.color(key == emphasized ? PartContrast.selected : hex)
    }

    private func emphasize(_ active: String?) {
        guard !partShades.isEmpty, active != emphasized else { return }
        let old = emphasized
        emphasized = active
        for name in [old, active].compactMap({$0}) {
            guard let color = swatch(name) else { continue }
            for material in indexed[name]?.geometry?.materials ?? [] { material.diffuse.contents = color }
        }
    }

    static let referenceTint = 0xF3A649
    func setAssemblyColors(_ groups: [String: Int]?, muted: Bool = false, references:Set<String> = []) {
        if muted, contrastShades == nil {
            contrastShades = PartContrast.assign(bounds,meshes:meshIDs)
        }
        partShades = muted ? (contrastShades ?? [:]) : [:]
        if muted {
            for key in references where indexed[key] != nil { partShades[key] = Self.referenceTint }
        }
        emphasized = nil
        for name in names {
            guard let node = indexed[name], let original = node.geometry else { continue }
            if originalColors[name] == nil {
                guard groups != nil || !partShades.isEmpty, let independent = original.copy() as? SCNGeometry else { continue }
                independent.materials = original.materials.compactMap { $0.copy() as? SCNMaterial }
                originalColors[name] = independent.materials.map { $0.diffuse.contents }
                node.geometry = independent
            }
            guard let geometry = node.geometry else { continue }
            let restore = originalColors[name] ?? []
            let tint = groups.flatMap { group -> NSColor? in
                guard let index = group[name] else { return NSColor(srgbRed: 0.56, green: 0.59, blue: 0.62, alpha: 1) }
                let hue = Double(index) * 0.61803398875
                return NSColor(hue: hue.truncatingRemainder(dividingBy: 1), saturation: 0.69, brightness: 0.86, alpha: 1)
            }
            for (index, material) in geometry.materials.enumerated() {
                material.diffuse.contents = swatch(name) ?? tint ?? (restore.indices.contains(index) ? restore[index] : nil)
            }
        }
    }

    func setScaleReference(_ reference: ScaleReference) {
        scaleNode?.removeFromParentNode()
        scaleNode = nil
        scaleBounds = nil
        guard reference != .hidden else { return }
        let height: Float = reference == .card ? 0.054 : 1.75
        let width: Float = reference == .card ? 0.086 : 0.51
        let floor = total.lo.y
        let gap = max(width * 0.22, sizeMetres.x * 0.12)
        let x = total.hi.x + gap + width / 2
        let z = (total.lo.z + total.hi.z) / 2
        let group = SCNNode()
        group.simdPosition = SIMD3(x, floor, z)
        group.categoryBitMask = 2
        let material = SCNMaterial()
        material.diffuse.contents = NSColor(srgbRed: 0.34, green: 0.69, blue: 0.78, alpha: 1)
        material.transparency = 0.62
        func add(_ geometry: SCNGeometry, _ offsetX: Float, _ y: Float) {
            geometry.materials = [material]
            let node = SCNNode(geometry: geometry)
            node.simdPosition = SIMD3(offsetX, y, 0)
            node.categoryBitMask = 2
            group.addChildNode(node)
        }
        if reference == .card {
            add(SCNBox(width: 0.086, height: 0.054, length: 0.001, chamferRadius: 0.0005), 0, 0.027)
        } else {
            add(SCNSphere(radius: 0.103), 0, 1.647)
            add(SCNBox(width: 0.32, height: 0.64, length: 0.18, chamferRadius: 0.045), 0, 1.23)
            for side: Float in [-1, 1] {
                add(SCNBox(width: 0.075, height: 0.56, length: 0.11, chamferRadius: 0.025), side * 0.209, 1.17)
                add(SCNBox(width: 0.115, height: 0.92, length: 0.14, chamferRadius: 0.025), side * 0.082, 0.46)
            }
        }
        var bounds = Bounds()
        let halfDepth: Float = reference == .card ? 0.0005 : 0.105
        bounds.include(SIMD3(x - width / 2, floor, z - halfDepth))
        bounds.include(SIMD3(x + width / 2, floor + height, z + halfDepth))
        scaleBounds = bounds
        scaleNode = group
        scene.rootNode.addChildNode(group)
    }

    func showCADEdges(_ edges: [CADReviewEdge], selected: CADTopologyReference?) {
        for highlighted in [false, true] {
            var vertices: [SCNVector3] = []
            var indices: [Int32] = []
            for edge in edges where (edge.reference == selected) == highlighted {
                let points = edge.world
                guard points.count > 1 else { continue }
                let first = Int32(vertices.count)
                vertices.append(contentsOf: points)
                for index in 1..<Int32(points.count) {
                    indices += [first + index - 1, first + index]
                }
            }
            guard !indices.isEmpty else { continue }
            let geometry = SCNGeometry(sources: [SCNGeometrySource(vertices: vertices)],
                elements: [SCNGeometryElement(indices: indices, primitiveType: .line)])
            let color = SCNMaterial()
            color.lightingModel = .constant
            color.diffuse.contents = highlighted ? NSColor.systemYellow : NSColor.systemCyan
            color.readsFromDepthBuffer = false
            geometry.materials = [color]
            let node = SCNNode(geometry: geometry)
            node.categoryBitMask = 2
            node.renderingOrder = highlighted ? 62 : 61
            annotations.append(node)
            scene.rootNode.addChildNode(node)
        }
    }

    func showMeasurement(_ pair: [[Double]], passed: Bool?) {
        guard pair.count == 2, pair.allSatisfy({ $0.count == 3 && $0.allSatisfy(\.isFinite) }) else { return }
        let positions = pair.map { SCNVector3(Float($0[0] / 1000), Float($0[2] / 1000), Float(-$0[1] / 1000)) }
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = passed == false ? NSColor.systemOrange : NSColor.systemCyan
        material.readsFromDepthBuffer = false
        let line = SCNGeometry(sources: [SCNGeometrySource(vertices: positions)],
            elements: [SCNGeometryElement(indices: [Int32(0), Int32(1)], primitiveType: .line)])
        line.materials = [material]
        let witness = SCNNode(geometry: line)
        let markerRadius = CGFloat(max(0.0003, min(0.003, simd_length(sizeMetres) * 0.005)))
        for point in positions {
            let dot = SCNSphere(radius: markerRadius)
            dot.materials = [material]
            let marker = SCNNode(geometry: dot)
            marker.position = point
            marker.categoryBitMask = 2
            witness.addChildNode(marker)
        }
        witness.categoryBitMask = 2
        witness.renderingOrder = 60
        annotations.append(witness)
        scene.rootNode.addChildNode(witness)
    }

    private func show(_ bounds: Bounds, selected: Bool) {
        let vertices = bounds.corners.map { SCNVector3($0.x, $0.y, $0.z) }
        let indices: [Int32] = [0,1, 0,2, 0,4, 1,3, 1,5, 2,3, 2,6, 3,7, 4,5, 4,6, 5,7, 6,7]
        let lines = SCNGeometryElement(indices: indices, primitiveType: .line)
        let geo = SCNGeometry(sources: [SCNGeometrySource(vertices: vertices)], elements: [lines])
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = selected ? NSColor.systemCyan : NSColor.systemOrange
        material.readsFromDepthBuffer = false
        geo.materials = [material]
        let target = SCNNode(geometry: geo)
        target.categoryBitMask = 2
        target.renderingOrder = 50
        annotations.append(target)
        scene.rootNode.addChildNode(target)
    }
}
