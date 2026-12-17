import SceneKit

/// Compatibility illustration for the two existing handheld mechanisms.
/// The operator holds the tool in the reference frame. Only relative travel is shown.
@MainActor enum OpenerMotion {
    typealias Style = UseScene.OpenerView
    static func phases(_ style:Style) -> [MotionSequence.Phase] {
        let manual = style == .spring
        return [
            .init(at:0,title:"Seat",action:"Lower the guide over the rolled edge. Keep the cutter raised."),
            .init(at:14,title:"Grip",action:manual ?
                "Squeeze to latch the feed wheel under the rim and wind the starter." :
                "Squeeze to latch the feed wheel under the rim and enable the drive."),
            .init(at:28,title:"Pierce",action:"The cutter drops just inside the rim after the lower wheel seats."),
            .init(at:41,title:"Feed",action:manual ?
                "The spring helps start the turn. Rock the knob to advance on each stroke." :
                "Twist once and hold. The motor keeps feeding until you let go."),
            .init(at:86,title:"Release",action:manual ?
                "Stop turning. Raise the cutter before opening the handles." :
                "Let go to stop the drive. Raise the cutter, then open the handles.")
        ]
    }

    static func cutPath(_ parent:SCNNode, radius:Double, begin:Double) -> [SCNNode] {
        let count=180
        let strip = SCNBox(width:0.80,height:0.10,length:radius*2*Double.pi/Double(count)*1.03,chamferRadius:0)
        strip.firstMaterial = UseRenderer.material("rubber")
        return (0..<count).map { i in
            let angle = begin + Double(i)*2 * .pi/Double(count)
            let node = SCNNode(geometry:strip)
            node.position = SCNVector3(radius*cos(angle),0,radius*sin(angle))
            node.eulerAngles.y = -angle
            parent.addChildNode(node)
            return node
        }
    }

    static func build(_ rig:MotionRig, _ style:Style) {
        let manual = style == .spring
        let root = rig.world.rootNode
        func group(_ parent:SCNNode, _ x:Double = 0, _ y:Double = 0, _ z:Double = 0) -> SCNNode {
            let n = SCNNode()
            n.position = SCNVector3(x,y,z)
            parent.addChildNode(n)
            return n
        }
        @discardableResult func part(_ parent: SCNNode,_ shape:String,_ xyz:[Double],_ size:[Double],
                                     _ finish:String,_ rot:[Double]? = nil) -> SCNNode {
            let n = UseRenderer.node(.init(shape:shape,center:xyz,size:size,finish:finish,rotation:rot))!
            parent.addChildNode(n)
            return n
        }
        // Recessed lid, rolled seam, two beads and a witness mark to show relative travel.
        let can = group(root,-24)
        part(can,"cylinder",[0,-19.9,0],[36,36.2,36],"context")
        part(can,"cylinder",[0,-1.42,0],[35.8,0.44,35.8],"steel")
        let rim = part(can,"ring",[0,0,0],[38.2,2.3,38.2],"contact")
        rim.categoryBitMask = 2
        let ghost = rim.clone()
        ghost.categoryBitMask = 4
        ghost.opacity = 0.27
        can.addChildNode(ghost)
        part(can,"ring",[0,-1.2,0],[26,0.5,26],"context")
        for y in [-8.0,-10.0,-29.0,-31.0,-37.4] {
            part(can,"ring",[0,y,0],[36.65,0.7,36.65],"steel")
        }
        for i in 0..<12 {
            let mark = group(can)
            mark.eulerAngles.y = CGFloat(i) * .pi/6
            part(mark,"box",[0,-19.5,18.02],[i == 0 ? 2.1 : 0.45,13,0.18],i == 0 ? "contact" : "steel")
        }
        // A growing kerf indicator follows the lid in its own frame. No material solver.
        let kerf = group(can)
        kerf.position.y = -1.13
        let path = cutPath(kerf,radius:15.45,begin:0)
        let segments = path.count

        let tool = group(root)
        let shell = group(tool)
        let fixed = group(shell,-1,4)
        let lever = group(shell,-1,1)
        for arm in [fixed,lever] {
            part(arm,"box",[10,0,0],[24,3.2,5.4],"steel")
            part(arm,"capsule",[37,0,0],[6,44,7],"rubber",[0,0,90])
            part(arm,"box",[36,0,3.35],[34,1.8,0.75],"moving")
            for j in 0..<5 {
                part(arm,"box",[45+Double(j)*1.55,0,3.65],[0.6,2.7,0.5],"context")
            }
        }
        fixed.eulerAngles.z = 0.13
        part(shell,"box",[-2.9,5,0],[18,6.2,12],"steel")
        part(shell,"cylinder",[0,4,6.5],[4,1.1,4],"rubber",[90,0,0])
        part(shell,"cylinder",[0,4,7],[2,0.6,2],"steel",[90,0,0])
        for z in [-4.6,4.6] {
            part(shell,"box",[-6,1.65,z],[3,1.6,2.2],"rubber")
        }
        let slider = group(tool)
        let carriage = group(tool)
        let blade = group(slider)
        let wheel = group(carriage)
        let side = [0.0,0.0,90.0]
        // The blade axle is radial. The tooth tips rise to the underside of the seam.
        part(blade,"cylinder",[0,0,0],[7.0,0.7,7.0],"steel",side)
        part(blade,"cylinder",[0,0,0],[5.9,0.85,5.9],"moving",side)
        part(blade,"cylinder",[0,0,0],[2.1,2.6,2.1],"rubber",side)
        part(blade,"box",[0.45,1.7,0],[0.23,2.2,0.55],"ceramic")
        part(wheel,"cylinder",[0,0,0],[5.65,1.4,5.65],"contact",side)
        part(wheel,"cylinder",[0,0,0],[3.4,1.8,3.4],"rubber",side)
        part(wheel,"cylinder",[0,0,0],[1.55,3.2,1.55],"steel",side)
        for j in 0..<16 {
            let tooth = group(wheel)
            tooth.eulerAngles.x = CGFloat(j) * .pi/8
            part(tooth,"box",[0,2.86,0],[1.37,0.72,0.60],j==0 ? "ceramic" : "contact")
        }
        part(carriage,"box",[2.7,1.25,0],[2,4.2,3.5],"context")
        part(slider,"box",[1.5,1.85,0],[1.1,4.8,1.9],"context")
        let dial = group(shell,-5,0,0)
        part(shell,"cylinder",[-5,9,0],[12,2.5,12],"rubber")
        if manual {
            part(shell,"cylinder",[-5,12,0],[5,5,5],"steel")
            for j in 0..<4 {part(shell,"ring",[-5,10.5+Double(j),0],[8,0.85,8],"contact")}
            part(dial,"box",[0,16,0],[23,5,7],"moving")
            part(dial,"cylinder",[0,18.7,0],[4,0.55,4],"steel")
            part(dial,"box",[8,18.5,0],[2,0.35,4],"ceramic")
        } else {
            part(shell,"box",[10,10,0],[18,11,13],"context")
            part(shell,"box",[28,12.5,0],[22,8,11],"rubber",[0,0,8])
            part(shell,"box",[10,10,6.6],[12,3,1],"rubber")
            part(shell,"cylinder",[-5,11.8,0],[13,4,13],"rubber")
            part(dial,"cylinder",[0,16,0],[14,4.5,14],"moving")
            part(dial,"box",[0,18.3,3.6],[1.9,0.5,5.5],"ceramic")
        }
        let light = group(shell,10,10,7.2)
        if !manual {part(light,"box",[0,0,0],[9,1.6,0.5],"moving")}
        let detail = SCNNode()
        rig.lens(rig.camera,center:[7,-8,0],direction:[0.25,0.66,1],scale:34)
        rig.lens(detail,center:[-6.6,-0.65,0],direction:[0.86,0.19,1],scale:11.3)
        rig.detailCamera = detail
        // Isolate the moving contact without detaching the handle from its joint.
        shell.enumerateChildNodes { node,_ in node.categoryBitMask = 2 }
        rig.camera.camera?.categoryBitMask = 3
        detail.camera?.categoryBitMask = 5
        func advance(_ t:Double) -> Double {
            let u = min(1,max(0,(t-0.435)/0.408))
            if !manual {return u}
            let cycle = 6*u
            let partial = min(1,(cycle-floor(cycle))*2)
            let drive = (floor(cycle)+partial*partial*(3-2*partial))/6
            return min(1,0.12 * MotionSequence.ease(t,43,48) + 0.88*drive)
        }
        rig.progress = advance
        func updatePose(_ t:Double) {
            let seat = MotionSequence.ease(t,1,14) - MotionSequence.ease(t,96,100)
            let grip = MotionSequence.ease(t,15,26) - MotionSequence.ease(t,93,98)
            let cut = MotionSequence.ease(t,29,39) - MotionSequence.ease(t,87,92)
            let feed = advance(t)
            let turn = 2 * Double.pi * feed
            let active = MotionSequence.ease(t,41,44) - MotionSequence.ease(t,84,87)
            tool.position.y = (1-seat)*5.0
            tool.position.x = (1-seat)*1.8
            lever.eulerAngles.z = -0.345 + grip*0.26
            slider.position = SCNVector3(-8.55,5.5-cut*3.75,0)
            carriage.position = SCNVector3(-5.24+(1-grip)*2.4,-7.6+grip*3.32,0)
            let cycle: Double = (t-0.435) * (12.0 * Double.pi / 0.408)
            let rock: Double = -cos(cycle)
            dial.eulerAngles.y = manual ? active*0.93*rock : active*0.95
            light.isHidden = active < 0.5
            can.eulerAngles.y = turn
            wheel.eulerAngles.x = -turn*18/3.2
            blade.eulerAngles.x = turn*15.45/3.5
            let visible = Int(Double(segments)*feed)
            for (index,piece) in path.enumerated() {piece.isHidden = index >= visible}
        }
        rig.pose = updatePose
    }
}
