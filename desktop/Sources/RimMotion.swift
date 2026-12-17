import SceneKit

/// Compatibility binding for older squeeze-driven scene layouts. The actual
/// primitives, axes, rim radius and handle pivot come from the project view.
/// Newly authored views supply their own sequence, which always takes priority.
extension WorkflowConcept {
    var squeezeView: UseScene? {
        guard let scene = diagram?.view, scene.sequence == nil, scene.parts.count == 18 else {return nil}
        let p = scene.parts
        let context = (approach + " " + (diagram?.action ?? "")).lowercased()
        guard context.contains("seam"),context.contains("squeez"),context.contains("cutter"),
              p[0].shape == "box", p[1].shape == "cylinder", p[2].shape == "cylinder",
              p[3].shape == "ring", p[6].shape == "wheel", p[6].rotation == [90,0,0],
              p[11].finish == "moving", p[12].shape == "wheel", p[13].shape == "wheel",
              p[13].rotation == [90,0,0], p[13].finish == "contact",
              p.allSatisfy({$0.center.count == 3 && $0.size.count == 3 && $0.size.allSatisfy { $0 > 0 }}),
              (p[14].shape == "wheel" ? context.contains("motor") : context.contains("ratchet"))
        else {return nil}
        return scene
    }
}

@MainActor enum RimMotion {
    static func phases(_ pair:Bool) -> [MotionSequence.Phase] {
        [
            .init(at:0,title:"Seat",action:"Lower the guide until both pads rest on the rolled seam."),
            .init(at:14,title:"Grip",action:pair ?
                  "The rocker pivots into place. Both lower wheels must meet the seam." :
                  "Squeeze to lift one toothed wheel under the seam. The clamp latches."),
            .init(at:28,title:"Pierce",action:"With the rim seated, the cam pushes the cutter through the lid just inside the seam."),
            .init(at:41,title:"Feed",action:pair ?
                  "Hold the handles closed. The motor drives one wheel while the second rolls freely." :
                  "Each squeeze advances the can. Relax to reset the lever while the clamp stays latched."),
            .init(at:86,title:"Release",action:pair ?
                  "Relax to stop the motor. Lift the cutter before releasing both wheels." :
                  "Stop pumping. Lift the cutter before releasing the feed wheel.")
        ]
    }

    static func build(_ rig:MotionRig, _ scene:UseScene, _ nodes:[SCNNode]) {
        let root = rig.world.rootNode
        let p = scene.parts
        let pair = p[14].shape == "wheel"
        let lower = pair ? [13,14] : [13]
        for n in nodes {root.addChildNode(n)}
        // In the inset hide the shell and the near side of the linkage. Ghost the
        // rolled seam so we can see the blade descend behind it.
        for i in [8,9,10,11,12,15,16,17] + (pair ? [] : [14]) {
            nodes[i].categoryBitMask = 2
            nodes[i].enumerateChildNodes { n,_ in n.categoryBitMask = 2 }
        }
        nodes[3].categoryBitMask = 2
        let ghost = nodes[3].clone()
        ghost.categoryBitMask = 4
        ghost.opacity = 0.32
        root.addChildNode(ghost)
        let cutter = nodes[6]
        cutter.geometry?.firstMaterial = UseRenderer.material("moving")
        let rest = nodes.map(\.simdTransform)
        func marker(_ parent:SCNNode,_ center:[Double],_ size:[Double],_ finish:String) {
            if let stripe = UseRenderer.node(.init(shape:"box",center:center,size:size,finish:finish)) {
                parent.addChildNode(stripe)
            }
        }
        for i in [6]+lower {
            marker(nodes[i],[0,0.49,0.31],[0.09,0.09,0.31],"ceramic")
        }
        for j in 0..<18 {
            let tooth = SCNNode()
            tooth.eulerAngles.y = CGFloat(j) * .pi/9
            nodes[13].addChildNode(tooth)
            marker(tooth,[0,0,0.49],[0.085,0.95,0.048],"contact")
        }
        let center = nodes[1].simdPosition
        let radius = p[1].size[0]/2
        let cutRadius = p[6].center[2] - p[1].center[2]
        let top = p[2].center[1]+p[2].size[1]/2
        let stripe = SCNNode()
        stripe.simdPosition = center
        root.addChildNode(stripe)
        for j in 0..<12 {
            let holder = SCNNode()
            holder.eulerAngles.y=CGFloat(j) * .pi/6
            stripe.addChildNode(holder)
            marker(holder,[0,0,radius],[j==0 ? 2:0.5,18,0.24],j==0 ? "contact":"steel")
        }
        let trail = SCNNode()
        trail.position=SCNVector3(p[1].center[0],top+0.10,p[1].center[2])
        root.addChildNode(trail)
        let pieces = OpenerMotion.cutPath(trail,radius:cutRadius,begin:.pi/2)
        let ref = nodes[12].simdPosition
        let rocker = nodes[16].simdPosition
        let detail = SCNNode()
        rig.lens(rig.camera,center:[0,-1,3],direction:[0.32,0.60,1],scale:37)
        rig.camera.camera?.categoryBitMask = 3
        rig.lens(detail,center:[center.x,7,20],direction:[0.18,0.20,1],scale:18)
        detail.camera?.categoryBitMask = 5
        rig.detailCamera = detail
        func advance(_ t:Double) -> Double {
            let v = min(1,max(0,(t-0.42)/0.43))
            if pair {return v}
            let phase = 6.0*v
            let stroke = min(1,2*(phase-floor(phase)))
            return (floor(phase)+stroke*stroke*(3-2*stroke))/6
        }
        rig.progress = advance
        func rotate(_ n:SCNNode, _ pivot:SIMD3<Float>, _ angle:Double) {
            let q = simd_quatf(angle:Float(angle),axis:[0,0,1])
            n.simdPosition = pivot + q.act(n.simdPosition-pivot)
            n.simdOrientation = q * n.simdOrientation
        }
        func update(_ t:Double) {
            for i in nodes.indices {nodes[i].simdTransform=rest[i]}
            let seat=MotionSequence.ease(t,1,14)-MotionSequence.ease(t,96,100)
            detail.camera?.orthographicScale = 18 + 5*(1-seat)
            let grip=MotionSequence.ease(t,14,26)-MotionSequence.ease(t,92,97)
            let pierce=MotionSequence.ease(t,28,39)-MotionSequence.ease(t,86,92)
            let hold=MotionSequence.ease(t,40,43)-MotionSequence.ease(t,84,87)
            let v = min(1,max(0,(t-0.42)/0.43))
            let pump = pair ? hold : (1-cos(v*12*Double.pi))*0.5
            let feed = advance(t)
            let angle = feed * 2 * Double.pi
            stripe.eulerAngles.y=angle
            trail.eulerAngles.y=angle
            for (i,n) in pieces.enumerated() {n.isHidden = i >= Int(Double(pieces.count)*feed)}
            rotate(nodes[11],ref,0.10*grip + 0.14*pump)
            for i in 13..<18 {
                if pair && i <= 15 { rotate(nodes[i],rocker,-0.28*(1-grip)) }
                nodes[i].position.y -= 5*(1-grip)
                nodes[i].position.z += 6*(1-grip)
            }
            for i in lower {
                rotate(nodes[i],nodes[i].simdPosition,-angle*radius/(p[i].size[0]*0.5))
            }
            if !pair { rotate(nodes[15],nodes[15].simdPosition,-angle*radius/(p[13].size[0]*0.5)) }
            let drop = (p[6].center[1]-p[6].size[0]*0.5-top+1.4)*pierce
            for i in [6,7] { nodes[i].position.y -= drop }
            rotate(cutter,cutter.simdPosition,angle*cutRadius/(p[6].size[0]*0.5))
            for i in 4..<18 {nodes[i].position.y += 8*(1-seat)}
        }
        rig.pose = update
    }
}
