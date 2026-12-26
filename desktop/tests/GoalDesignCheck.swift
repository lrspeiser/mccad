// Isolated SwiftUI smoke test. Compile with verify-goal-design.sh.
import SwiftUI
import AppKit

@main @MainActor final class GoalDesignCheck {
    static var instance: GoalDesignCheck?
    static func main() {
        guard CommandLine.arguments.dropFirst().first=="--goal-design-check" else {Main.main();return}
        _=NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        instance=GoalDesignCheck()
        Task {
            do {try await instance!.run();print("Outpace goal design UI passed");exit(0)}
            catch {fputs("Check failed \(error)\n",stderr);exit(1)}
        }
        NSApp.run()
    }
    let folder=URL(fileURLWithPath:CommandLine.arguments[2])
    let chat=CADChatState()
    let workflow=WorkflowState()
    let window=NSWindow(contentRect:NSRect(x:-4000,y:-4000,width:930,height:700),styleMask:[.borderless],backing:.buffered,defer:false)
    func run() async throws {
        if let sample = ProcessInfo.processInfo.environment["OUTPACE_TEST_GOAL_RECEIPT"] {
            let review = try JSONDecoder().decode(OpeningReview.Review.self, from:Data(contentsOf:URL(fileURLWithPath:sample)))
            precondition(!review.before.flags.isEmpty && review.alternative?.valid==true)
            precondition(review.alternative?.measurements.isEmpty==false)
        }
        chat.newChat()
        workflow.open(chat.history.key)
        precondition(chat.history.goalsForReview == nil)
        precondition(chat.history.showsFirstMessage(WorkflowDocument()))
        let goal=GoalBrief(mission:"Move a packed tote between stations without shifting the contents.",
            objectives:[ProductGoal(outcome:"Deliver 12 totes per minute",test:"Retest with a full buffer and one interruption per minute",required:true),
                        ProductGoal(outcome:"Fit the existing conveyor",test:"Overall width at most 450 mm",required:true),
                        ProductGoal(outcome:"Reduce moving mass",test:"Compare measured mass with the same payload")])
        chat.receive(["event":"goal_proposal","goals":goal.packet])
        precondition(chat.history.goalsForReview == goal && chat.history.goalBrief == nil)
        precondition(chat.saveGoals(goal))
        precondition(chat.history.goalsForReview == goal && chat.history.proposedGoals == nil)
        precondition(CADChatState().history.goalBrief==goal)
        let payload=try JSONSerialization.data(withJSONObject:goal.packet)
        let read=try JSONDecoder().decode(GoalBrief.self,from:payload)
        precondition(read==goal)
        chat.receive(["event":"goal_proposal","goals":goal.packet])
        precondition(chat.history.proposedGoals==goal)
        chat.clearGoalProposal()
        for area in [GoalArea.goals,.test,.pages,.output] {
            let panel=ChatToolSheet(chat:chat,workflow:workflow,provider:.codex,model:"",visible:nil,area:area,section:{_ in},sketch:{})
            let host=NSHostingView(rootView:panel.frame(width:930,height:700).environment(\.colorScheme,.dark).tint(OutpacePalette.teal).accentColor(OutpacePalette.teal))
            window.contentView=host
            window.appearance=NSAppearance(named:.darkAqua)
            window.orderBack(nil)
            try await Task.sleep(nanoseconds:350_000_000)
            host.layoutSubtreeIfNeeded()
            guard let rep=host.bitmapImageRepForCachingDisplay(in:host.bounds) else {throw CocoaError(.fileWriteUnknown)}
            host.cacheDisplay(in:host.bounds,to:rep)
            try rep.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent(area.rawValue+".png"))
        }
        let background=NSImage(size:NSSize(width:500,height:300),flipped:false){rect in
            NSColor.white.setFill();rect.fill()
            NSColor.darkGray.setFill();NSRect(x:100,y:100,width:300,height:100).fill()
            return true
        }
        let marks=[PageMark(tool:.oval,points:[CGPoint(x:0.2,y:0.25),CGPoint(x:0.42,y:0.75)])]
        let renderer=ImageRenderer(content:MarkedPage(image:background,marks:marks).frame(width:500,height:300))
        let result=NSBitmapImageRep(cgImage:renderer.cgImage!)
        try result.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent("Marker.png"))
        guard let first=result.colorAt(x:260,y:151)?.usingColorSpace(.deviceRGB),first.greenComponent<0.65 else {throw CocoaError(.fileReadCorruptFile)}
        let line=(80...120).compactMap{ result.colorAt(x:$0,y:150)?.usingColorSpace(.deviceRGB) }
        precondition(line.contains{$0.redComponent>0.68 && $0.greenComponent<0.5})
    }
}
