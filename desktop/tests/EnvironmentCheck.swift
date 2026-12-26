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

    // Locate the wide teal action in one column of the fixed-size, offscreen
    // comparison. Dispatch the mouse events only to the test window.
    static func pressOption(_ host:NSView, window:NSWindow, first:Bool) throws {
        guard let bitmap = host.bitmapImageRepForCachingDisplay(in:host.bounds) else {
            throw CocoaError(.fileReadUnknown)
        }
        host.cacheDisplay(in:host.bounds,to:bitmap)
        func teal(_ x:CGFloat, _ y:CGFloat) -> Bool {
            let px = Int(x * CGFloat(bitmap.pixelsWide)/host.bounds.width)
            let py = Int(y * CGFloat(bitmap.pixelsHigh)/host.bounds.height)
            guard let color = bitmap.colorAt(x:px,y:py)?.usingColorSpace(.sRGB) else {return false}
            return color.greenComponent - color.redComponent > 0.2 && color.greenComponent > 0.7 && color.blueComponent > 0.6
        }
        // Find both buttons at their rendered positions. A different chat or
        // sidebar width must not redirect these clicks into another pane.
        for y in stride(from:CGFloat(100),through:host.bounds.height-42,by:4) {
            var spans:[ClosedRange<CGFloat>] = []
            var start:CGFloat?
            for x in stride(from:host.bounds.width/3,through:host.bounds.width-1,by:4) {
                if teal(x,y) && teal(x,y+14) {
                    if start == nil { start=x }
                } else if let left=start {
                    if x-left >= 40 { spans.append(left...x) }
                    start=nil
                }
            }
            // Each control has a dark centered label and a solid margin at either side.
            guard spans.count == 4, spans[1].upperBound-spans[0].lowerBound >= 150,
                  spans[3].upperBound-spans[2].lowerBound >= 150 else {continue}
            let i = first ? 0 : 2
            return try click(host,window:window,x:(spans[i].lowerBound+spans[i+1].upperBound)/2,y:y+7)
        }
        throw ReviewError.invalid("Both comparison buttons must be visible in the Options canvas.")
    }

    static func click(_ host:NSView,window:NSWindow,x:CGFloat,y:CGFloat) throws {
        let local = NSPoint(x:x,y:host.isFlipped ? y : host.bounds.height-y)
        let location = host.convert(local,to:nil)
        print("Clicking native action",local)
        fflush(stdout)
        for kind:NSEvent.EventType in [.leftMouseDown,.leftMouseUp] {
            guard let event=NSEvent.mouseEvent(with:kind,location:location,modifierFlags:[],
                timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:window.windowNumber,
                context:nil,eventNumber:1,clickCount:1,pressure:1) else {throw CocoaError(.fileReadUnknown)}
            window.sendEvent(event)
        }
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
        let setup = UseScene.opener(.setting)
        let cans = setup.parts.filter { $0.shape == "cylinder" && $0.size[1] > 20 }
        precondition(cans.count == 3 && setup.parts.count <= 24)
        // Neither reference can may occupy the space swept by the handles.
        precondition(cans.allSatisfy { $0.center[0] + $0.size[0]/2 < 0 })
        for (i, can) in cans.enumerated() {
            for other in cans.dropFirst(i + 1) {
                let d = hypot(can.center[0]-other.center[0],can.center[2]-other.center[2])
                precondition(d > (can.size[0]+other.size[0])/2)
            }
        }
        for scene in [setup, .opener(.powered), .opener(.spring)] {
            precondition(scene.parts.count <= 24)
            precondition(scene.parts.allSatisfy { part in
                part.size.allSatisfy { $0 > 0 && $0 <= 160 } && part.center.allSatisfy { abs($0) <= 100 }
            })
        }
        precondition(UseScene.opener(.spring) != UseScene.opener(.powered))
        let report=OperatingReview(view:setup, setting:"At a kitchen counter with damp hands and limited drawer space.",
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
        precondition(mock.showsFirstMessage(WorkflowDocument()))
        precondition(!mock.showsFirstMessage(doc))
        let incoming = WorkflowActivityRow(id:"other",text:"Design update",kind:"agent",section:nil,run:nil)
        var shared = WorkflowDocument()
        shared.activity = [incoming]
        precondition(!mock.showsFirstMessage(shared))
        precondition(!mock.showsFirstMessage(WorkflowDocument(), activity:[incoming]))
        mock.messages=[CADChatMessage(role:"user",text:source)]
        precondition(mock.openingRequest == source && !mock.showsFirstMessage(WorkflowDocument()))
        mock.messages=[]
        let long=String(repeating:"工",count:220)
        let plan=GoalBrief(mission:long,objectives:Array(repeating:ProductGoal(outcome:long,test:long),count:10))
        precondition(plan.valid && mock.goalsForReview == nil)
        mock.proposedGoals = plan
        let proposed = try JSONDecoder().decode(CADChatHistory.self,from:JSONEncoder().encode(mock))
        precondition(proposed.goalsForReview == plan && proposed.goalBrief == nil)
        precondition(proposed.showsFirstMessage(WorkflowDocument()))
        mock.proposedGoals = nil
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
        precondition(chat.history.mode == .agent && chat.history.agentLink == nil)
        precondition(chat.setMode(.guided) && CADChatState().history.mode == .guided)
        precondition(chat.setMode(.agent) && CADChatState().history.mode == .agent)
        precondition(!chat.viewChatPreview("unrelated"))
        precondition(chat.confirmOperatingChoice(report,answer:source,version:doc.brief_version))
        precondition(CADChatState().history.operatingReview?.answer == source)
        precondition(chat.confirmOperatingChoice(report,answer:report.answer!,version:doc.brief_version))
        // A restored, paused queue must allow previews without sending anything.
        chat.draft = "Keep this pending while I compare directions."
        chat.enqueue(provider:.codex, model:"")
        let queued = chat.history.queue.first!
        precondition(chat.queuePaused && !chat.running && !chat.setMode(.guided))
        let win=NSWindow(contentRect:NSRect(x:-4000,y:-4000,width:1360,height:865),styleMask:[.borderless],backing:.buffered,defer:false)
        let host=NSHostingView(rootView: ReviewWindow(chat:chat,workspace:workspace)
            .frame(width:1360,height:865).environment(\.colorScheme,.dark).tint(OutpacePalette.teal))
        win.appearance=NSAppearance(named:.darkAqua)
        win.contentView=host
        win.orderBack(nil)
        let ids = doc.review!.concepts.map(\.id)
        var panels=["environment","options","design","second","pressFirst","pressSecond"]
        if ProcessInfo.processInfo.environment["OUTPACE_TEST_SIMULATE"]=="1" {
            precondition(doc.motionConcepts.count==2)
            var old=doc
            old.brief_version += 1
            precondition(old.motionConcepts.isEmpty)
            panels.insert("simulate",at:2)
        }
        for name in panels {
            var ready=false
            for _ in 0..<160 {
                try await Task.sleep(nanoseconds:250_000_000)
                let id=chat.history.chosen(in:doc)?.id
                if name == "second" ? id == ids[1] : workspace.panel?.id == (name.hasPrefix("press") ? "options" : name) {
                    ready=true
                    break
                }
            }
            if !ready { throw CocoaError(.fileReadUnknown) }
            precondition(chat.history.queue.map(\.id) == [queued.id] && chat.queuePaused && !chat.running)
            precondition(chat.history.operatingReview?.answer == report.answer && chat.history.messages.count == mock.messages.count)
            if name == "options" { precondition(chat.canChooseConcept) }
            try await Task.sleep(nanoseconds:550_000_000)
            host.layoutSubtreeIfNeeded()
            if name.hasPrefix("press") {
                let target = name == "pressFirst" ? ids[0] : ids[1]
                try pressOption(host,window:win,first:name == "pressFirst")
                try await Task.sleep(nanoseconds:600_000_000)
                precondition(workspace.panel == .design && chat.history.chosen(in:doc)?.id == target)
                precondition(chat.history.queue.map(\.id) == [queued.id] && chat.queuePaused && !chat.running)
                print("Pressed native Select design",target)
                host.layoutSubtreeIfNeeded()
            }
            let image:NSBitmapImageRep
            if let id = chat.history.chosen(in:doc)?.id, doc.evidence[id]?.review_version == doc.review_version && workspace.panel == .design {
                // NSView.cacheDisplay omits Metal content. Capture SceneKit directly for CAD.
                guard let view=partView(host), let tiff=view.snapshot().tiffRepresentation,
                      let result=NSBitmapImageRep(data:tiff) else {throw CocoaError(.fileWriteUnknown)}
                image=result
            } else {
                guard let result=host.bitmapImageRepForCachingDisplay(in:host.bounds) else {throw CocoaError(.fileWriteUnknown)}
                host.cacheDisplay(in:host.bounds,to:result)
                image=result
            }
            // Check the disclosure and stage buttons on the isolated test window.
            if panels.contains("simulate"), name=="environment" || name=="simulate" {
                let isLimit = name=="environment"
                try click(host,window:win,x:isLimit ? 167:812,y:isLimit ? 404:168)
                try await Task.sleep(nanoseconds:350_000_000)
                host.layoutSubtreeIfNeeded()
                guard let after=host.bitmapImageRepForCachingDisplay(in:host.bounds) else {throw CocoaError(.fileReadUnknown)}
                host.cacheDisplay(in:host.bounds,to:after)
                let evidence = after.representation(using:.png,properties:[:])!
                precondition(evidence != image.representation(using:.png,properties:[:]))
                try evidence.write(to:dest.appendingPathComponent(name+"-detail.png"))
                if isLimit {try click(host,window:win,x:167,y:404)}
            }
            try image.representation(using:.png,properties:[:])!.write(to:dest.appendingPathComponent(name+".png"))
            print("Captured",name)
            fflush(stdout)
        }
        let saved=CADChatState().history
        precondition(saved.chosen(in:doc)?.id == ids[1] && saved.applied==nil && saved.revision==nil)
        var stale=doc
        stale.brief_version += 1
        precondition(saved.chosen(in:stale)==nil)
        precondition(saved.queue.map(\.id) == [queued.id] && saved.queue.first?.text == queued.text)
        precondition(!chat.chooseConcept(doc.review!.concepts[0],in:stale))
        precondition(chat.history.chosen(in:doc)?.id == ids[1])
        chat.removeQueued(queued.id,edit:true)
        precondition(chat.history.queue.isEmpty && chat.draft == queued.text)
        chat.draft = ""
        print("Both designs selected while chat remained paused. Stale review blocked.")
        print("Selection restored. Stale choice and unintended apply checks passed.")
    }
}
