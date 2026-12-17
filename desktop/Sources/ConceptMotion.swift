import SwiftUI
import SceneKit
import Metal

/// Bounded poses from the review. Playback never advances CAD or calls the model.
struct MotionSequence: Codable, Equatable {
    struct Phase: Codable, Equatable {
        let at: Int
        let title, action: String
    }
    struct Move: Codable, Equatable {
        let parts: [Int]
        let start, end: Int
        let travel, pivot: [Double]?
        let axis: String?
        let degrees: Double

        func apply(_ t: Double, to nodes: [SCNNode]) {
            let u = Float(MotionSequence.ease(t, start, end))
            guard u > 0 else {return}
            let direction: SIMD3<Float> = axis == "x" ? [1,0,0] : axis == "y" ? [0,1,0] : [0,0,1]
            let rotation = simd_quatf(angle: Float(degrees) * .pi / 180 * u, axis: direction)
            func vector(_ a: [Double]?) -> SIMD3<Float>? {
                guard let a, a.count == 3 else {return nil}
                return [Float(a[0]),Float(a[1]),Float(a[2])]
            }
            let stride = (vector(travel) ?? .zero) * u
            for i in parts where nodes.indices.contains(i) {
                let node = nodes[i]
                let center = vector(pivot) ?? node.simdPosition
                node.simdPosition = center + rotation.act(node.simdPosition - center) + stride
                node.simdOrientation = rotation * node.simdOrientation
            }
        }
    }

    let phases: [Phase]
    let moves: [Move]
    static func ease(_ fraction: Double, _ start: Int, _ end: Int) -> Double {
        let u = max(0, min(1, (fraction * 100 - Double(start)) / Double(max(1,end-start))))
        return u * u * (3 - 2 * u)
    }
}

extension WorkflowConcept {
    var hasMotion: Bool { openerStyle != nil || squeezeView != nil || diagram?.view?.sequence != nil }
}

extension WorkflowDocument {
    var motionConcepts:[WorkflowConcept] {
        guard !reviewNeedsUpdate else {return []}
        return review?.concepts.filter(\.hasMotion) ?? []
    }
}

/// A fixed camera fits the swept bounds once, so the scale does not breathe when scrubbing.
@MainActor final class MotionRig {
    let title: String
    let phases: [MotionSequence.Phase]
    let world = SCNScene()
    let camera = SCNNode()
    let renderer: SCNRenderer
    var pose: (Double) -> Void = { _ in }
    var detailCamera: SCNNode?
    var progress: ((Double) -> Double)?

    init?(_ concept: WorkflowConcept) {
        guard let device = MTLCreateSystemDefaultDevice() else {return nil}
        renderer = SCNRenderer(device: device, options: nil)
        title = concept.name
        if let style = concept.openerStyle {
            phases = OpenerMotion.phases(style)
            OpenerMotion.build(self,style)
        } else if let scene = concept.squeezeView {
            let nodes = scene.parts.compactMap(UseRenderer.node)
            guard nodes.count == scene.parts.count else {return nil}
            phases = RimMotion.phases(scene.parts[14].shape=="wheel")
            RimMotion.build(self,scene,nodes)
        } else if let scene = concept.diagram?.view, let sequence = scene.sequence,
                  (2...6).contains(sequence.phases.count), (1...32).contains(sequence.moves.count),
                  (2...24).contains(scene.parts.count) {
            phases = sequence.phases
            let nodes = scene.parts.compactMap(UseRenderer.node)
            guard nodes.count == scene.parts.count, sequence.moves.allSatisfy({ m in
                m.start >= 0 && m.start < m.end && m.end <= 100 && !m.parts.isEmpty &&
                m.parts.allSatisfy(nodes.indices.contains)
            }) else { return nil }
            for n in nodes {world.rootNode.addChildNode(n)}
            let origins = nodes.map(\.simdTransform)
            pose = { t in
                for (i,n) in nodes.enumerated() {n.simdTransform = origins[i]}
                for move in sequence.moves {move.apply(t,to:nodes)}
            }
            fit(nodes)
        } else {return nil}
        func light(_ type: SCNLight.LightType, _ power: CGFloat, _ at: SCNVector3) {
            let node = SCNNode()
            node.light = SCNLight()
            node.light?.type = type
            node.light?.intensity = power
            node.position = at
            if type != .ambient {node.look(at:SCNVector3Zero)}
            world.rootNode.addChildNode(node)
        }
        light(.ambient,325,SCNVector3Zero)
        light(.directional,915,SCNVector3(-80,145,100))
        light(.directional,610,SCNVector3(100,94,-100))
        renderer.scene = world
        renderer.pointOfView = camera
        renderer.autoenablesDefaultLighting = false
    }

    func lens(_ eye: SCNNode, center: SIMD3<Float>, direction: SIMD3<Float>, scale: Double) {
        let config = SCNCamera()
        config.usesOrthographicProjection = true
        config.orthographicScale = scale
        config.zFar = 5000
        eye.camera = config
        eye.simdPosition = center + simd_normalize(direction)*1800
        eye.simdLook(at:center)
        world.rootNode.addChildNode(eye)
    }

    private var portraitScale = 1.0
    private func fit(_ nodes: [SCNNode]) {
        lens(camera,center:.zero,direction:[0.34,0.5,1],scale:1)
        var lo = SIMD3<Float>(repeating:.greatestFiniteMagnitude)
        var hi = -lo
        for tick in 0...64 {
            pose(Double(tick)/64)
            for n in nodes {
                let (a,b) = n.boundingBox
                for x in [a.x,b.x] {
                    for y in [a.y,b.y] {
                        for z in [a.z,b.z] {
                            let point = camera.simdConvertPosition([Float(x),Float(y),Float(z)],from:n)
                            lo = simd_min(point,lo)
                            hi = simd_max(point,hi)
                        }
                    }
                }
            }
        }
        let c = (lo+hi)/2
        camera.simdPosition = camera.simdConvertPosition([c.x,c.y,c.z+1800],to:world.rootNode)
        camera.camera?.orthographicScale = Double(max(hi.y-lo.y,(hi.x-lo.x)*0.59))*0.55
        portraitScale = Double(max(hi.y-lo.y,(hi.x-lo.x)*0.94))*0.55
    }

    func phase(_ t:Double) -> MotionSequence.Phase {
        phases.last {Double($0.at) <= 100*t + 0.0001} ?? phases[0]
    }

    func sample(_ t: Double, quality: Bool, tall: Bool) -> (NSImage,NSImage?) {
        SCNTransaction.begin()
        SCNTransaction.disableActions = true
        pose(t)
        SCNTransaction.commit()
        SCNTransaction.flush()
        let w = quality ? 768.0 : 480.0
        func render(_ height: Double) -> NSImage {
            renderer.snapshot(atTime:0, with:CGSize(width:w,height:height),
                              antialiasingMode:quality ? .multisampling4X : .multisampling2X)
        }
        renderer.pointOfView = camera
        // Use the cutaway space for a larger main view in single-view exports.
        let height = tall ? 0.93 : 0.58
        let scale = camera.camera?.orthographicScale ?? 1
        if tall { camera.camera?.orthographicScale = max(scale,portraitScale) }
        let hero = render(w*height)
        if tall { camera.camera?.orthographicScale = scale }
        guard let detailCamera else {return (hero,nil)}
        renderer.pointOfView = detailCamera
        let detail = render(w*0.37)
        renderer.pointOfView = camera
        return (hero,detail)
    }
}
