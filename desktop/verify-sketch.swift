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
        try check(chat.history.applied == option.id && chat.history.sketch == nil && chat.history.needsExport == false,
                  "Applied and exported the reviewed revision, detached the drawing")
    }

    func draw(_ pad: SketchPad, _ name: String, _ tool: SketchStroke.Tool, _ ink: SketchStroke.Ink,
              _ from: CGPoint, _ to: CGPoint) async throws {
        pad.tool = tool
        pad.ink = ink
        for index in 1...12 {
            let t = CGFloat(index)/12
            pad.drag(from: from, to: CGPoint(x: from.x + t*(to.x-from.x), y: from.y + t*(to.y-from.y)))
            try await windowImage(name + String(format:"-%02d", index))
        }
        pad.finishStroke()
    }

    func verify() async throws {
        for _ in 1...6 { try await pause() }
        try check(chat.history.revision == nil && chat.history.messages.isEmpty, "Isolated blank design")
        try await windowImage("01-new")
        let pad = try await sketch("02-blank")
        try await draw(pad, "02-box", .box, .blue, CGPoint(x:166,y:134),CGPoint(x:934,y:566))
        try await windowImage("03-outline")
        try await draw(pad, "03-oval", .oval, .blue, CGPoint(x:521,y:321),CGPoint(x:579,y:379))
        try check(pad.undo() && pad.strokes.count == 1, "Undo ink")
        if let last = pad.redo.popLast() { pad.strokes.append(last) }
        pad.note = "80 × 45 mm aluminum plate. Ø6 mm through-hole. Ask me about thickness."
        try await windowImage("04-sketch")
        try await submit("05-draft")
        guard let first = chat.history.options.first, let question = chat.history.questions?.first else {
            throw ReviewError.invalid("Expected geometry and a design question")
        }
        try check(chat.history.questions?.count == 1, question.prompt)
        try check(CADChatState().history.sketch == chat.history.sketch && chat.history.sketch != nil, "Sketch restored with project")
        chat.setQuestionAnswer(CADQuestionAnswer(choice:.custom, custom:"Make it 8 mm thick."), at:0)
        try await windowImage("06-answer")
        chat.submitDesignAnswers(provider:.codex,model:"")
        try await waitForModel("07-revised")
        guard let next = chat.history.options.first else { throw ReviewError.invalid("No revised option") }
        try check(first.revision != next.revision && next.mass_g > 76 && next.mass_g < 78, "Rebuilt the plate at the chosen thickness")
        try await apply("08-saved")
        let overlay = try await sketch("09-overlay")
        try check(overlay.markup, "Using CAD snapshot")
        let w = overlay.size.width, h = overlay.size.height
        try await draw(overlay, "09-arrow", .arrow, .red, CGPoint(x:w*0.78,y:h*0.2),CGPoint(x:w*0.50,y:h*0.44))
        overlay.note = "Enlarge the hole at the arrow to 16 mm diameter. Keep the rest unchanged."
        try await windowImage("10-marked")
        try await submit("11-changed")
        guard let last = chat.history.options.first else { throw ReviewError.invalid("Missing edited option") }
        try check(last.revision != next.revision && last.mass_g > 72 && last.mass_g < 75, "Larger bore and reduced mass")
        try await apply("12-finished")
    }
}
