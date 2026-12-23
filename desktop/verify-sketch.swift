// Compile with verify-sketch.sh. Exercise the normal SwiftUI window, bridge and MCP subprocess.
import AppKit
import SwiftUI
import WebKit
import ScreenCaptureKit

@main @MainActor final class SketchCheck {
    static var test: SketchCheck?
    static func main() {
        guard CommandLine.arguments.dropFirst().first == "--verify-sketch" else {
            Main.main()
            return
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        test = SketchCheck()
        Task {
            do { try await test!.verify(); print("Sketch chat test passed"); exit(0) }
            catch { fputs("Sketch chat failed: \(error)\n",stderr); exit(1) }
        }
        DispatchQueue.main.asyncAfter(deadline:.now()+1100){ exit(2) }
        NSApp.run()
    }

    let window = NSWindow(contentRect:NSRect(x:12,y:12,width:1360,height:865),
                          styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
    let chat = CADChatState()
    let workspace = OutpaceWorkspace()
    let dest = URL(fileURLWithPath:CommandLine.arguments[2])

    init() {
        let view = ReviewWindow(chat:chat,workspace:workspace)
        window.contentView=NSHostingView(rootView:view)
        window.title="Outpace"
        window.orderBack(nil)
    }


    func pause() async throws {try await Task.sleep(nanoseconds:180_000_000)}
    func check(_ ok:Bool,_ note:String) throws {
        if !ok { throw NSError(domain:"Outpace",code:1,userInfo:[NSLocalizedDescriptionKey:note]) }
        print(note)
    }

    func windowImage(_ name: String) async throws {
        try await pause()
        let window = self.window.attachedSheet ?? self.window
        guard let view = window.contentView else { return }
        let image: NSBitmapImageRep
        if CGPreflightScreenCaptureAccess(),
           let content = try? await SCShareableContent.current,
           let target = content.windows.first(where: { $0.windowID == CGWindowID(window.windowNumber) }) {
            let filter = SCContentFilter(desktopIndependentWindow: target)
            let config = SCStreamConfiguration()
            config.width = Int(target.frame.width)
            config.height = Int(target.frame.height)
            config.showsCursor = false
            config.ignoreShadowsSingleWindow = true
            let shot = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
            image = NSBitmapImageRep(cgImage: shot)
        } else if let snapshot = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
            view.cacheDisplay(in: view.bounds, to: snapshot)
            image = snapshot
        } else { return }
        try image.representation(using: .png, properties: [:])?.write(to: dest.appendingPathComponent(name+".png"))
    }

    func waitForModel(_ prefix: String) async throws {
        let started = Date()
        var prior = ""
        var seq = 0
        while chat.running {
            try await pause()
            let key = (chat.presentation?.id ?? "") + (chat.status ?? "")
            if prior != key {
                prior = key
                seq += 1
                print("\(prefix) +\(Int(Date().timeIntervalSince(started)))s \(chat.status ?? "")")
                fflush(stdout)
                try await windowImage(prefix + String(format:"-%02d",seq))
            }
        }
        for _ in 1...6 { try await pause() }
        try await windowImage(prefix + "-result")
        if let issue = chat.error { throw ReviewError.invalid(issue) }
        print(chat.history.options.map(\.label))
    }

    func sketch(_ name: String) async throws -> SketchPad {
        workspace.startSketch(chat)
        for _ in 1...4 { try await pause() }
        guard let pad = workspace.sketchPad else {
            throw ReviewError.invalid(workspace.sketchReview?.problem ?? "Missing sketch sheet")
        }
        try await windowImage(name)
        return pad
    }

    func submit(_ name: String) async throws {
        await workspace.modelSketch(chat, provider: .codex, model: "")
        try check(chat.running, workspace.sketchPad?.problem ?? "Started CAD turn")
        try await waitForModel(name)
    }

    func apply(_ name: String) async throws {
        guard let option = chat.history.options.first, option.canApply, chat.history.questions?.first == nil else {
            throw ReviewError.invalid("Inspect draft and outstanding question before applying")
        }
        chat.apply(option)
        try await waitForModel(name)
        try check(chat.history.applied == option.id && chat.history.pinnedSketches == nil && chat.history.needsExport == false,
                  "Applied and exported the reviewed revision, detached the drawing")
    }

    func draw(_ pad: SketchPad, _ name: String, _ tool: SketchStroke.Tool, _ ink: SketchStroke.Ink,
              _ from: CGPoint, _ to: CGPoint, _ face: BoardFace) async throws {
        pad.tool = tool
        pad.ink = ink
        for index in 1...12 {
            let t = CGFloat(index)/12
            pad.drag(from: from, to: CGPoint(x: from.x + t*(to.x-from.x), y: from.y + t*(to.y-from.y)), on: face)
            try await windowImage(name + String(format:"-%02d", index))
        }
        pad.finishStroke()
    }

    func verifyConstraints() async throws {
        let pad = try await sketch("01-blank")
        try check(window.attachedSheet == nil && workspace.drawingMode,"In-place canvas")
        try await draw(pad,"02-stock",.box,.blue,CGPoint(x:110,y:220),CGPoint(x:610,y:500),.top)
        try await draw(pad,"03-hole",.oval,.red,CGPoint(x:340,y:340),CGPoint(x:380,y:380),.top)
        pad.constrained=true
        pad.values=["width":"80","depth":"45","height":"8","diameter":"6"]
        try await windowImage("04-sized")
        workspace.drawingMode=false
        try await pause()
        workspace.startSketch(chat)
        try check(workspace.sketchPad === pad,"Toggle keeps unsubmitted ink")
        await workspace.rebuild(chat)
        try check(chat.running,pad.problem ?? "Started native constraint solve")
        try await waitForModel("05-solid")
        func driven(_ name:String) async throws -> SketchPad {
            for _ in 1...160 {
                if let p = workspace.sketchPad, p.drivers["board_stock"] != nil && p.run == workspace.sketchReview?.active?.id {
                    try await windowImage(name)
                    return p
                }
                try await pause()
            }
            throw ReviewError.invalid(workspace.sketchPad?.problem ?? workspace.sketchReview?.problem ?? "Driving controls missing on "+name)
        }
        let active = try await driven("06-projections")
        try check(active.values["width"]=="80","Width read back from first preview")
        workspace.drawingMode=false
        try await windowImage("07-3d")
        workspace.startSketch(chat)
        active.values["width"]="120"
        active.values["height"]="15"
        try await windowImage("08-width")
        await workspace.rebuild(chat)
        try check(chat.running,active.problem ?? "Resize draft")
        try await waitForModel("09-rebuilt")
        let resized = try await driven("10-linked")
        try check(resized.values["width"]=="120" && resized.values["height"]=="15","Dimensions read back")
        try await apply("11-saved")
        let accepted=try await driven("12-accepted")
        accepted.choose("board_hole_1")
        accepted.values["diameter"]="14"
        try await windowImage("13-diameter")
        await workspace.rebuild(chat)
        try check(chat.running,accepted.problem ?? "Edit applied design")
        try await waitForModel("14-revised")
        let final=try await driven("15-final")
        try check(final.drivers["board_hole_1"]?["diameter"]==14,"Updated through-hole")
        workspace.drawingMode=false
        try await windowImage("16-review")
        try await apply("17-export")
    }

    func verify() async throws {
        for _ in 1...6 { try await pause() }
        try check(chat.history.revision == nil && chat.history.messages.isEmpty, "Isolated blank design")
        if ProcessInfo.processInfo.environment["OUTPACE_VERIFY_DRIVERS"] == "1" { return try await verifyConstraints() }
        try await windowImage("01-new")
        let pad = try await sketch("02-blank")
        try await draw(pad,"02-edge",.line,.blue,CGPoint(x:104,y:385),CGPoint(x:616,y:385),.front)
        pad.updateLabel("80 mm wide")
        try check(pad.strokes[0].endpoints(in:.side)[0] == pad.strokes[0].endpoints(in:.side)[1], "End-on side projection")
        try await windowImage("03-edge")
        pad.tool = .select
        let point = CGPoint(x:360,y:359.5)
        pad.beginMove(at:point,on:.top)
        pad.move(from:point,to:CGPoint(x:360,y:504),on:.top)
        pad.movement = nil
        try check(pad.strokes[0].depth == 215, "Moved only the hidden coordinate")
        try await windowImage("03-depth")
        try await draw(pad,"03-side",.line,.green,CGPoint(x:215,y:385),CGPoint(x:503,y:385),.side)
        pad.updateLabel("45 mm deep")
        try await windowImage("03-side-label")
        try await draw(pad,"03-box",.box,.blue,CGPoint(x:104,y:216),CGPoint(x:616,y:504),.top)
        try await draw(pad,"03-oval",.oval,.red,CGPoint(x:341,y:341),CGPoint(x:379,y:379),.top)
        try check(pad.undo() && pad.strokes.count == 3, "Undo ink")
        pad.redoStroke()
        pad.tool = .text
        pad.addText(at:CGPoint(x:379,y:379),on:.top)
        pad.updateLabel("Ø6 mm through, centered")
        pad.strokes[3].labelAt = CGPoint(x:215,y:110)
        pad.ink = .blue
        pad.addText(at:CGPoint(x:96,y:115),on:.front)
        pad.updateLabel("Aluminum plate. Ask about thickness.")
        try check(pad.note.isEmpty, "All design intent on the whiteboard")
        pad.selected = nil
        try await windowImage("04-sketch")
        try await submit("05-draft")
        guard let first = chat.history.options.first, let question = chat.history.questions?.first else {
            throw ReviewError.invalid("Expected geometry and a design question")
        }
        try check(chat.history.questions?.count == 1, question.prompt)
        let restored = CADChatState().history
        try check(restored.pinnedSketches == nil && restored.messages.contains { $0.sketch != nil },
                  "Drawing stays on the message without an automatic pin")
        chat.setQuestionAnswer(CADQuestionAnswer(choice:.custom, custom:"Make it 8 mm thick."), at:0)
        try await windowImage("06-answer")
        chat.submitDesignAnswers(provider:.codex,model:"")
        try await waitForModel("07-revised")
        guard let next = chat.history.options.first else { throw ReviewError.invalid("No revised option") }
        try check(first.revision != next.revision && next.mass_g > 76 && next.mass_g < 78, "Rebuilt the plate at the chosen thickness")
        try await apply("08-saved")
        let overlay = try await sketch("09-overlay")
        try check(!overlay.markup && overlay.board?.views.count == 3, "Rendering three orthographic CAD views")
        try await draw(overlay, "09-arrow", .arrow, .red, CGPoint(x:530,y:172),CGPoint(x:365,y:355),.top)
        overlay.updateLabel("Enlarge to Ø16 mm")
        overlay.strokes[0].labelAt = CGPoint(x:254,y:64)
        overlay.note = "Keep all other dimensions unchanged."
        try await windowImage("10-marked")
        try await submit("11-changed")
        guard let last = chat.history.options.first else { throw ReviewError.invalid("Missing edited option") }
        try check(last.revision != next.revision && last.mass_g > 72 && last.mass_g < 75, "Larger bore and reduced mass")
        try await apply("12-finished")
    }
}
