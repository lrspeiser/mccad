// Isolated, synthetic UI. The test client supplies the actual review and
// switches panels through Outpace MCP. The host never opens a user's workspace.
import SwiftUI
import AppKit
import SceneKit

@main @MainActor enum EnvironmentCheck {
    static func main() {
        guard CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--environment-check" else {
            Main.main()
            return
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        Task {
            do {try await check();exit(0)}
            catch {print("Failed",error);exit(1)}
        }
        NSApp.run()
    }

    static func partView(_ root:NSView) -> PartView? {
        if let view=root as? PartView,view.scene != nil {return view}
        for child in root.subviews {
            if let view=partView(child) {return view}
        }
        return nil
    }

    static func checkColors() {
        func cube(_ start: Float) -> Bounds {
            Bounds(lo: SIMD3(start,0,0), hi: SIMD3(start+1,1,1))
        }
        let boxes = ["body":cube(0), "clip":cube(1), "repeat":cube(40), "spacer":cube(2.01)]
        let meshes = ["body":1, "clip":2, "repeat":1, "spacer":3]
        let first = PartContrast.assign(boxes,meshes:meshes)
        let reverse = Dictionary(uniqueKeysWithValues:boxes.reversed().map { ($0.key,$0.value) })
        precondition(first == PartContrast.assign(reverse,meshes:meshes))
        precondition(first["body"] == first["repeat"] && first["body"] != first["clip"])
        precondition(first["clip"] != first["spacer"] && !first.values.contains(PartContrast.selected))
        precondition(PartContrast.assign(["body":cube(0)],meshes:meshes).isEmpty)
        let stack = Dictionary(uniqueKeysWithValues:(0..<200).map { ("part-\($0)",cube(0)) })
        let dense = PartContrast.assign(stack,meshes:[:])
        precondition(dense.count == stack.count && Set(dense.values).count == PartContrast.shades.count)
    }

    static func checkChatChoices() {
        var conversation=CADChatHistory()
        var doc=WorkflowDocument()
        conversation.messages=[
            CADChatMessage(role:"user",text:"Build a folding stand."),
            CADChatMessage(role:"assistant",text:"How should it move?\n\n- **Fold (recommended)** — saves space.\n- **Slide** — stays level."),
            CADChatMessage(role:"user",text:"Slide — stays level."),
            CADChatMessage(role:"assistant",text:"What base?\n- **Mounted** — stable.\n- **Portable** — easy to carry.")
        ]
        let first=ChatDecisions(conversation,doc)!
        precondition(first.answered.count==1 && first.answered[0].selection==1 && !first.isCanOpener)
        precondition(first.current?.question=="What base?" && first.current?.selection==nil)
        precondition(ChatDecisions.parse("Parts\n- Wheel\n- Knob")==nil)
        precondition(ChatDecisions.parse("Why?\n- A\n- B")==nil)
        doc.decision=CADDesignQuestion(prompt:"Which support?",suggestion:"Pivot — compact",
            alternatives:["Clamp — fixed"],principles:["lever","clamp"])
        let pending=ChatDecisions(conversation,doc)!
        precondition(pending.items.count==2 && pending.current?.structured==true)
        precondition(pending.current?.choices.last?.drawing=="clamp")
        precondition(pending.current?.choices.first?.recommended==true && pending.current?.selection==nil)
        precondition(ChatDecisions.parse(doc.decision!.text)?.choices.count==2)
        let marks = [
            CADDesignQuestion.Mark(shape:"box",tone:"part",label:"Rail",xyxy:[10,72,90,90]),
            CADDesignQuestion.Mark(shape:"box",tone:"interface",label:"Pad",xyxy:[20,38,45,72]),
            CADDesignQuestion.Mark(shape:"arrow",tone:"action",label:"Move",xyxy:[45,56,85,56])
        ]
        doc.decision?.diagrams=[marks,Array(marks.reversed())]
        let illustrated=ChatDecisions(conversation,doc)!
        precondition(illustrated.current?.choices.first?.marks==marks)
        let renderer=ImageRenderer(content:MarkDiagram(marks:marks).frame(width:300,height:164))
        precondition(renderer.cgImage?.width==300)
        precondition(UseSketch.match("Household cans") == .household)
        precondition(UseSketch.match("Household and commercial cans") == .commercial)
        precondition(conversation.canAdvance(doc))
        precondition(IntakeTask.isDone(" I’m done! "))
        precondition(!IntakeTask.isDone("I'm done with the handle only."))
        conversation.messages.append(CADChatMessage(role:"user",text:"I'm done",intake:"concepts"))
        precondition(ChatDecisions(conversation,doc)?.answered.count==1)
        precondition(ChatDecisions(conversation,doc)?.current?.question=="Which support?")
        conversation.revision="rev"
        precondition(!conversation.canAdvance(doc))
        precondition(ChatDecisions(conversation,doc)==nil)
    }

    static func check() async throws {
        let dest=URL(fileURLWithPath:CommandLine.arguments[2],isDirectory:true)
        precondition(AppPaths.workspace.standardizedFileURL == dest.appendingPathComponent("workspace",isDirectory:true).standardizedFileURL)
        checkColors()
        checkChatChoices()
        let key=CADProjectKey(project:"kitchen")
        let workflow=WorkflowState()
        workflow.open(key)
        let doc=workflow.document
        precondition(doc.review?.concepts.count==2)
        let source="Keep a wet rim engaged.\n\nCheck slippage.\nMeasure hand force."
        let report=OperatingReview(setting:"At a kitchen counter with damp hands and limited drawer space.",
            interfaces:["Can rim","Lid","User’s hand"], job:"Open a can without losing grip on the rim.",
            scene:"workspace",steps:["Grip the rim","Cut the lid","Release the lid"],
            limits:[
                .init(label:"Can diameter",kind:"diameter",basis:"user",condition:"Fit the smallest and largest can in the set.",quote:"Try cans up to 100 mm across.",mm:100),
                .init(label:"Wet grip",kind:"other",basis:"user",condition:"Maintain contact through a full turn.",quote:"Keep a wet rim engaged."),
                .init(label:"Hand force",kind:"other",basis:"unknown",condition:"Measure the force needed to start the cut.")],
            question:"Which task should guide the first comparison?",
            choices:[.init(label:"Hold a wet rim",consequence:"Prioritize consistent contact.",focus_step:1),
                     .init(label:"Reduce hand effort",consequence:"Allow a longer handle.",focus_step:2)],
            brief_version:doc.brief_version,answer:"Hold a wet rim")
        var mock=CADChatHistory()
        mock.project=key.project
        mock.title="Kitchen can opener"
        mock.operatingReview=report
        mock.goalBrief=GoalBrief(mission:report.job,objectives:[ProductGoal(outcome:source,test:"Compare both approaches.",required:true)])
        mock.messages=[CADChatMessage(role:"user",text:"Design a kitchen can opener.\n\n"+source),
            CADChatMessage(role:"assistant",text:"**Wet grip** is the first priority.\n\nCompare the two mechanisms on the same set of cans.")]
        try CADChatLibrary(workspace:AppPaths.workspace).save(mock)
        let chat=CADChatState()
        let workspace=OutpaceWorkspace()
        workspace.page = .design
        let groups=ChatMarkdown.groups(ChatMarkdown.blocks("**A**\n\nB\n\n1. C\n2. D"))
        precondition(groups.count==1 && String(groups[0].text.characters)=="A\n\nB\n\n1. C\n2. D")
        precondition(report.copied(.metric).contains("100 mm") && report.copied(.imperial).contains("in"))
        precondition(chat.confirmOperatingChoice(report,answer:source,version:doc.brief_version))
        precondition(CADChatState().history.operatingReview?.answer == source)
        precondition(chat.confirmOperatingChoice(report,answer:report.answer!,version:doc.brief_version))
        // A restored, paused queue must allow previews without sending anything.
        chat.draft = "Keep this pending while I compare directions."
        chat.enqueue(provider:.codex, model:"")
        let queued = chat.history.queue.first!
        precondition(chat.queuePaused && !chat.running)
        let win=NSWindow(contentRect:NSRect(x:-4000,y:-4000,width:1360,height:865),styleMask:[.borderless],backing:.buffered,defer:false)
        let host=NSHostingView(rootView: ReviewWindow(chat:chat,workspace:workspace)
            .frame(width:1360,height:865).environment(\.colorScheme,.dark).tint(OutpacePalette.teal))
        win.appearance=NSAppearance(named:.darkAqua)
        win.contentView=host
        win.orderBack(nil)
        for name in ["environment","options","design","second"] {
            var ready=false
            for _ in 0..<160 {
                try await Task.sleep(nanoseconds:250_000_000)
                let id=chat.history.chosen(in:doc)?.id
                if name=="second" ? id=="wheel" : workspace.panel?.id == name {
                    ready=true
                    break
                }
            }
            if !ready { throw CocoaError(.fileReadUnknown) }
            if name == "options" {
                precondition(chat.history.queue.map(\.id) == [queued.id] && chat.queuePaused && !chat.running)
                precondition(chat.history.operatingReview?.answer == report.answer && chat.history.messages.count == mock.messages.count)
                chat.removeQueued(queued.id,edit:true)
                precondition(chat.history.queue.isEmpty && chat.draft == queued.text)
                chat.draft = ""
            }
            try await Task.sleep(nanoseconds:550_000_000)
            host.layoutSubtreeIfNeeded()
            let image:NSBitmapImageRep
            if !doc.evidence.isEmpty && (name=="design" || name=="second") {
                // NSView.cacheDisplay omits Metal content. Capture SceneKit directly for CAD.
                guard let view=partView(host), let tiff=view.snapshot().tiffRepresentation,
                      let result=NSBitmapImageRep(data:tiff) else {throw CocoaError(.fileWriteUnknown)}
                image=result
            } else {
                guard let result=host.bitmapImageRepForCachingDisplay(in:host.bounds) else {throw CocoaError(.fileWriteUnknown)}
                host.cacheDisplay(in:host.bounds,to:result)
                image=result
            }
            try image.representation(using:.png,properties:[:])!.write(to:dest.appendingPathComponent(name+".png"))
            print("Captured",name)
            fflush(stdout)
        }
        let saved=CADChatState().history
        precondition(saved.chosen(in:doc)?.id=="wheel" && saved.applied==nil && saved.revision==nil)
        var stale=doc
        stale.brief_version += 1
        precondition(saved.chosen(in:stale)==nil)
        print("Selection restored. Stale choice and unintended apply checks passed.")
    }
}
