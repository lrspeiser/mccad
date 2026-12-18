// Compile with verify-workspace.sh. Exercise the normal SwiftUI window, bridge and MCP subprocess.
import AppKit
import SwiftUI
import WebKit
import ScreenCaptureKit

@main @MainActor final class WorkspaceCheck {
    static var test: WorkspaceCheck?
    static func main() {
        guard CommandLine.arguments.dropFirst().first == "--verify-workspace" else {
            Main.main()
            return
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        test = WorkspaceCheck()
        Task {
            do { try await test!.verify(); print("Single window test passed"); exit(0) }
            catch { fputs("Workspace test failed: \(error)\n",stderr); exit(1) }
        }
        DispatchQueue.main.asyncAfter(deadline:.now()+360){ exit(2) }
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

    func pages(_ v:NSView) -> [WKWebView] {
        if let page = v as? WKWebView {return [page]}
        return v.subviews.flatMap(pages)
    }

    func pause() async throws {try await Task.sleep(nanoseconds:180_000_000)}
    func check(_ ok:Bool,_ note:String) throws {
        if !ok { throw NSError(domain:"Outpace",code:1,userInfo:[NSLocalizedDescriptionKey:note]) }
        print(note)
    }
    func capture(_ page:WKWebView,_ name:String) async throws {
        try await pause()
        let png = try await page.takeSnapshot(configuration:nil)
        guard let data=png.tiffRepresentation,
              let image=NSBitmapImageRep(data:data)?.representation(using:.png,properties:[:]) else {throw CocoaError(.fileWriteUnknown)}
        try image.write(to:dest.appendingPathComponent(name+".png"))
    }

    func windowImage(_ name: String) async throws {
        try await pause()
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

    func undoKey(_ flags: NSEvent.ModifierFlags) async throws {
        let key = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: flags,
            timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
            context: nil, characters: "z", charactersIgnoringModifiers: "z", isARepeat: false, keyCode: 6)!
        NSApp.postEvent(key, atStart: true)
        try await pause()
    }

    func verifyReadState() throws {
        let directory = dest.appendingPathComponent("inbox-test")
        var inbox = PanelInbox()
        var feed = PanelFeed(scope: "device/main", panel: "design")
        inbox.receive(feed, root: directory)
        feed.add(.parts, "price-1", "3 screws")
        feed.add(.parts, "price-2", "8 nuts")
        feed.add(.checks, "check-1", "Fit checked")
        for _ in 0..<2 { inbox.receive(feed, root: directory) }
        try check(inbox.counts == ["parts": 2, "checks": 1], "Repeated reads do not duplicate badges")
        for key in ["console/main", "device/other"] {
            inbox.receive(PanelFeed(scope: key, panel: "design"), root: directory)
            try check(inbox.counts.isEmpty && inbox.highlights.isEmpty, "Separate read state for " + key)
        }
        inbox = PanelInbox()
        inbox.receive(feed, root: directory)
        try check(inbox.counts == ["parts": 2, "checks": 1], "Unread state survives relaunch")
        inbox.receive(PanelFeed(scope: feed.scope, panel: "parts", events: feed.events), root: directory)
        try check(inbox.highlights == ["3 screws", "8 nuts"] && inbox.counts == ["checks": 1],
                  "All updates in the opened tab are highlighted together")
        inbox = PanelInbox()
        inbox.receive(feed, root: directory)
        try check(inbox.counts == ["checks": 1] && inbox.highlights.isEmpty, "Read state survives relaunch")
    }

    private var snapshotFile: URL { AppPaths.workspace.appendingPathComponent("desktop/files.json") }

    func snapshot() throws -> FileSnapshot {
        struct Payload: Decodable { let library: FileSnapshot }
        return try JSONDecoder().decode(Payload.self, from: Data(contentsOf: snapshotFile)).library
    }

    func files(_ op: String, _ entry: String? = nil, stale: Bool = false) async throws {
        let directory = AppPaths.workspace.appendingPathComponent("desktop/commands")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let id = UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "")
        let version = try snapshot().version
        var packet: JSONObject = ["action": "library", "id": id, "created": Date().timeIntervalSince1970,
                                  "operation": op, "version": stale ? String(repeating: "f", count: 64) : version]
        if let entry { packet["entry"] = entry }
        try JSONSerialization.data(withJSONObject: packet).write(to: directory.appendingPathComponent(id + ".json"), options: .atomic)
        let url = directory.appendingPathComponent(id + ".receipt")
        for _ in 0..<50 {
            try await pause()
            if FileManager.default.fileExists(atPath: url.path) { break }
        }
        let receipt = json(url)
        try check(receipt["status"] as? String == (stale ? "rejected" : "applied"), "Files \(op) receipt \(receipt)")
        for _ in 0..<90 {
            try await pause()
            let latest = try snapshot()
            if latest.ready && (stale || latest.version != version) { return }
        }
        try check(false, "Files did not become ready")
    }

    func verifyFiles() async throws {
        guard ProcessInfo.processInfo.environment["MCCAD_OUT"] == dest.appendingPathComponent("workspace").path,
              ProcessInfo.processInfo.environment["MCCAD_STUDIO_DIR"] == dest.appendingPathComponent("studies").path
        else { throw ReviewError.invalid("Files test requires isolated storage.") }
        let original = chat.history.key
        chat.draft = "Keep the original design"
        chat.openProject(.init(project: "fixture", branch: "trial"), title: "Motor mount")
        chat.draft = "Check mounting clearance"
        try await pause()
        for _ in 0..<120 {
            if (try? snapshot().ready) == true { break }
            try await pause()
        }
        let first = try snapshot()
        try check(first.ready && first.files.count == 2, "Two independent projects")
        let inactive = LibraryEntry.design(original)
        try await files("delete", inactive, stale: true)
        try check(try snapshot().trash.isEmpty, "Rejected stale deletion")
        try await files("delete", inactive)
        try check(try snapshot().files.count == 1 && chat.draft == "Check mounting clearance", "Inactive delete keeps active draft")
        try await files("restore", inactive)
        try await files("delete", first.active)
        try check(try snapshot().files.count == 1 && snapshot().active == inactive && chat.draft == "Keep the original design",
                  "Delete selects the remaining project without creating a replacement")
        try await files("delete",inactive)
        try check(try snapshot().files.isEmpty && snapshot().active.isEmpty && chat.noSelection && chat.draft.isEmpty,
                  "Deleting the last file opens Files without a questionnaire")
        let reopened = CADChatState()
        try check(reopened.noSelection && reopened.projects.count == 2,"Reopening an empty file list creates no projects")
        try await windowImage("files-none")
        try await files("restore",inactive)
        try await files("restore", first.active)
        chat.openProject(.init(project: "fixture", branch: "trial"))
        try check(chat.draft == "Check mounting clearance", "Restored the exact project branch and draft")
        chat.newChat()
        try check(!chat.noSelection && chat.projects.count == 3, "Only explicit New creates a new draft")
        let source = AppPaths.engine.appendingPathComponent("mccad/studio/assets/enclosure.step")
        let bytes = try Data(contentsOf: source)
        workspace.request("import", file: source)
        for _ in 0..<640 {
            try await pause()
            if workspace.assemblyID != nil && !workspace.isOpening && (try? snapshot().ready) == true { break }
        }
        let before = try snapshot()
        try check(workspace.partCount == 14 && before.files.count == 4 && before.active.hasPrefix("step/"),
                  "Local STEP and the three native designs are listed")
        workspace.placementChat.draft = "Keep this STEP draft"
        try await windowImage("files-before")
        try await files("start_fresh")
        let clean = try snapshot()
        try check(clean.files.count == 1 && clean.trash.count == 4 && workspace.page == .design &&
                  chat.history.displayName == "New Design" && chat.draft.isEmpty && workspace.assemblyID == nil,
                  "Start Fresh opens a single blank design")
        try check(try Data(contentsOf: source) == bytes, "Original STEP is unchanged")
        try await windowImage("files-fresh")
    }

    func verifyRestoredFiles() async throws {
        let clean = try snapshot()
        for _ in 0..<320 {
            try await pause()
            if !workspace.initialising && (try? snapshot().ready) == true { break }
        }
        let current = try snapshot()
        try check(current.trash.count == 4 && current.files.count == 1 && current.files == clean.files &&
                  workspace.page == .design && workspace.pending == nil && workspace.recent.count == 1,
                  "Trash survives discovery and process relaunch")
        let board = workspace.recent[0].id
        try await files("restore_all")
        try check(try snapshot().files.count == 5 && snapshot().trash.isEmpty, "Restore All recovers the list")
        workspace.request("resume", id: board)
        for _ in 0..<320 {
            try await pause()
            if !workspace.isOpening && workspace.assemblyID == board && workspace.partCount == 14 { break }
        }
        let final = try snapshot()
        try check(workspace.placementChat.draft == "Keep this STEP draft" && workspace.partCount == 14 &&
                  final.trash.isEmpty && final.files.count == 5,
                  "Restored assembly, geometry and STEP chat")
        try await windowImage("files-restored")
        try await files("start_fresh")
        let saved = try snapshot()
        let directory = AppPaths.workspace.appendingPathComponent("desktop/commands")
        for approve in [false,true] {
            let id = UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "")
            let packet: JSONObject = ["action": "library", "id": id, "created": Date().timeIntervalSince1970,
                                      "operation": "empty_trash", "version": saved.version]
            try JSONSerialization.data(withJSONObject: packet).write(to: directory.appendingPathComponent(id + ".json"), options: .atomic)
            let url = directory.appendingPathComponent(id + ".receipt")
            for _ in 0..<80 {
                if workspace.removal != nil { break }
                try await pause()
            }
            guard let pending = workspace.removal else { throw ReviewError.invalid("Missing Empty Trash confirmation") }
            try check(json(url)["status"] as? String == "awaiting_confirmation" && pending.entries == saved.trash,
                      "An agent cannot silently empty Trash")
            try await Task.sleep(nanoseconds:650_000_000)
            try await windowImage("trash-confirmation")
            pending.resolve(approve)
            for _ in 0..<120 {
                try await pause()
                if !["running","awaiting_confirmation"].contains(json(url)["status"] as? String ?? "") { break }
            }
            let result = json(url)
            try check(result["status"] as? String == (approve ? "applied" : "cancelled"), "Empty Trash receipt \(result)")
            if !approve { try check(try snapshot() == saved, "Cancelled purge preserves all files") }
            try await Task.sleep(nanoseconds:700_000_000)
        }
        try await Task.sleep(nanoseconds:2_000_000_000)
        let after = try snapshot()
        try check(after.files == saved.files && after.trash.isEmpty && chat.projects.count == 1 &&
                  !FileManager.default.fileExists(atPath: dest.appendingPathComponent("studies/boards/" + board).path) &&
                  !FileManager.default.fileExists(atPath: AppPaths.workspace.appendingPathComponent("desktop/conversations/fixture/trial.json").path),
                  "Only the blank project survived, including after another discovery cycle")
        try await windowImage("trash-emptied")
        workspace.showLibraries = true
        try await Task.sleep(nanoseconds:4_000_000_000)
        try await windowImage("libraries")
        workspace.showLibraries = false
    }

    // Run only against an isolated workspace with previously materialized test revisions.
    func verifySharing(_ runs: String) async throws {
        guard ProcessInfo.processInfo.environment["MCCAD_OUT"] == dest.appendingPathComponent("workspace").path else {
            throw ReviewError.invalid("Sharing check requires isolated storage.")
        }
        try await Task.sleep(nanoseconds:1_200_000_000)
        guard let state = workspace.sketchReview else { throw ReviewError.invalid("Missing design viewer") }
        let local = try await ShareCommand.call(["action":"list"])
        try check(local["projects"] is [JSONObject], "Sharing workflow returns local project bindings")
        for (i,id) in runs.components(separatedBy:",").enumerated() {
            state.refresh(followResults:false)
            guard let item=state.options.first(where:{ $0.id == id }), let project=item.editableProject else {
                throw ReviewError.invalid("Expected a materialized native revision")
            }
            let key=CADProjectKey(project:project,branch:item.branch)
            chat.openProject(key,revision:item.revision,title:item.title)
            state.showProject(key,item:item)
            try await Task.sleep(nanoseconds:2_500_000_000)
            try check(state.active?.id == id && chat.history.revision == item.revision, "Shared CAD opens as an editable design")
            try await windowImage("design-\(i)")
            if i == 0 {
                workspace.showSharing = true
                try await Task.sleep(nanoseconds:12_500_000_000)
                try check(window.attachedSheet != nil, "Project sharing sheet opened")
                try await windowImage("sharing")
                workspace.showSharing = false
                try await Task.sleep(nanoseconds:900_000_000)
                workspace.joinShared = true
                workspace.showSharing = true
                try await Task.sleep(nanoseconds:9_000_000_000)
                try check(window.attachedSheet != nil, "Shared with me opens from Files")
                try await windowImage("inbox")
                workspace.showSharing = false
                try await Task.sleep(nanoseconds:850_000_000)
            }
        }
    }

    func verify() async throws {
        if let runs = ProcessInfo.processInfo.environment["OUTPACE_TEST_SHARE_RUNS"] {
            try await verifySharing(runs)
            return
        }
        if ProcessInfo.processInfo.environment["OUTPACE_TEST_FILES"] == "restore" {
            guard ProcessInfo.processInfo.environment["MCCAD_OUT"] == dest.appendingPathComponent("workspace").path,
                  ProcessInfo.processInfo.environment["MCCAD_STUDIO_DIR"] == dest.appendingPathComponent("studies").path
            else { throw ReviewError.invalid("Files test requires isolated storage.") }
            try await verifyRestoredFiles()
            return
        }
        if ProcessInfo.processInfo.environment["OUTPACE_TEST_FILES"] == "1" {
            try await verifyFiles()
            return
        }
        try verifyReadState()
        let root=window.contentView!
        try check(workspace.page == .design && workspace.pending == nil, "New workspace opens its design")
        let originalChat = chat.history.key
        chat.draft="Unsent test draft"
        // A KitBot button press may arrive before the viewer has finished starting MCP.
        workspace.request("kitbot")
        for _ in 0..<1450 {
            if workspace.assemblyID != nil && !workspace.isOpening {break}
            if workspace.problem != nil {break}
            try await pause()
        }
        let web = pages(root)
        try check(web.count==1,"Only the assembly viewer was loaded")
        let board=web[0]
        let status=try await board.evaluateJavaScript("""
        JSON.stringify([document.querySelector('header').offsetHeight,scene?.items.length,mode,$('failure').textContent])
        """)
        print("Assembly state",status as Any)
        try check(workspace.hasAssembly && workspace.assemblyName=="FIRST KitBot 2026","KitBot loaded in the main workspace")
        try check((status as? String)=="[0,621,\"view\",\"\"]","Single toolbar and 621 placements")
        let original=workspace.assemblyID
        try await capture(board,"assembly")
        try await windowImage("01-kitbot")
        try check(workspace.partCount == 621 && workspace.placementChat.placement?["thread"] as? String == original,
                  "STEP Chat references only the visible assembly")
        workspace.placementChat.draft = "Check the selected part"
        _ = try await board.evaluateJavaScript("""
        (()=>{const b=$('ink').getBoundingClientRect(),[x,y]=screen([15.875,-433.52]);
        for (const type of ['pointerdown','pointerup'])$('ink').dispatchEvent(new PointerEvent(type,{
        bubbles:true,pointerId:21,button:0,clientX:b.left+b.width/2+(x-500)*Math.min(b.width,b.height)/1000,
        clientY:b.top+b.height/2+(y-500)*Math.min(b.width,b.height)/1000}));return true})()
        """)
        try await pause()
        try await capture(board,"picked")
        try await windowImage("02-selected")
        try check(workspace.placementChat.placement?["target"] as? String == "1.22", "Chat receives selection")
        let selection = AppPaths.workspace.appendingPathComponent("desktop/selection.json")
        let viewport = json(selection)["viewport"] as? JSONObject
        try check(json(selection)["part"] as? String == "1.22" && viewport?["editor"] as? String == "assembly",
                  "Desktop MCP sees the same part in the visible STEP")
        if ProcessInfo.processInfo.environment["OUTPACE_LIVE_STEP_CHAT"] == "1" {
            let assistant = workspace.placementChat
            assistant.draft = "What part did I select? Give its occurrence ID and bounding box dimensions in mm."
            assistant.send(provider: .codex, model: "", viewing: nil)
            for _ in 0..<800 where assistant.running { try await pause() }
            try check(assistant.error == nil && assistant.history.messages.last?.role == "assistant"
                      && assistant.history.messages.last?.text.contains("1.22") == true,
                      assistant.error ?? "Live ChatGPT identified the selected occurrence")
            try await windowImage("02-chat")
            assistant.draft = "Check the selected part"
        }
        for tab in [WorkspacePanel.design, .parts, .history] {
            workspace.navigate(tab)
            try await windowImage("step-" + tab.id)
            try check(workspace.assemblyID == original && workspace.selectedID == "1.22" &&
                      workspace.placementChat.draft == "Check the selected part",
                      "STEP panel kept file, selection and chat: " + tab.id)
        }
        workspace.newFile += 1
        try await pause()
        try check(workspace.page == .design && chat.history.key != originalChat && chat.draft.isEmpty
            && chat.history.displayName == "New Design" && chat.history.messages.isEmpty,
            "New opens an empty design and its own chat")
        try check(json(selection)["project"] as? String == chat.history.project &&
                  json(selection)["part"] == nil, "New clears the old MCP selection")
        try check(OutpaceWorkspace().page == .design && OutpaceWorkspace().pending == nil,
                  "New does not reopen the prior STEP on launch")
        try await windowImage("03-new")
        for panel in WorkspacePanel.allCases {
            workspace.navigate(panel)
            try await pause()
            let canvas = chat.canvasContext?(chat.history.key)
            try check(canvas?["panel"] as? String == panel.id, "Chat context follows " + panel.rawValue)
            if panel == .design || panel == .options || panel == .simulate || panel == .make { try await windowImage("native-" + panel.id) }
            try check(workspace.page == .design && chat.history.displayName == "New Design",
                      "Native panel keeps project: " + panel.id)
        }
        workspace.navigate(.files)
        chat.openProject(originalChat)
        workspace.request("resume", id: original!)
        try await pause()
        let picked = try await board.evaluateJavaScript("choice?.id||'no selection'")
        try check(picked as? String=="1.22" && workspace.assemblyID==original && chat.draft=="Unsent test draft","Selection and unsent draft survived the round trip")
        workspace.page = .drivetrain
        try await pause()
        try check(pages(root).contains(where:{$0 === board}),"Drivetrain study kept the live assembly")
        workspace.page = .assembly
        let file=AppPaths.engine.appendingPathComponent("mccad/studio/assets/enclosure.step")
        workspace.request("import",file:file)
        for _ in 0..<240 {
            if workspace.assemblyID != original && !workspace.isOpening {break}
            try await pause()
        }
        let count = try await board.evaluateJavaScript("scene?.items.length")
        try check(count as? Int==14 && workspace.assemblyName=="enclosure.step","Local STEP opened in the same canvas")
        try await capture(board,"import")
        try await windowImage("04-open")
        try check(workspace.placementChat.draft.isEmpty && workspace.selectedPart == nil &&
                  workspace.placementChat.placement?["thread"] as? String == workspace.assemblyID,
                  "Second STEP has a separate chat and no stale selection")
        try check(workspace.placementParts.count == 14, "STEP Parts lists actual instances")
        workspace.navigate(.design)
        func script(_ source: String) async throws -> Any? {
            try await withCheckedThrowingContinuation { continuation in
                board.callAsyncJavaScript(source, arguments: [:], in: nil, in: .page) {
                    continuation.resume(with: $0)
                }
            }
        }
        workspace.navigate(.electrical)
        _ = try await script("""
            cameraPreset("iso");
            await placementAction(thread,'part','1.6');
            await placementAction(thread,'wire','1.6',{sink:'1.12', label:'Signal'});
            return true
        """)
        try await pause()
        try check(workspace.inspection?.wires.first?.name == "Signal", "Wire between J1 and board saved")
        try await windowImage("wires")
        workspace.navigate(.make)
        _ = try await script("cameraPreset('front'); await placementAction(thread, 'part', '1.7');return true")
        let stockFile = AppPaths.workspace.appendingPathComponent("desktop/inventory.sqlite")
        for _ in 0..<120 where !FileManager.default.fileExists(atPath: stockFile.path) { try await pause() }
        try await pause()
        try await windowImage("lid-make")
        try check(FileManager.default.fileExists(atPath: stockFile.path), "Make lists parts from original STEP")
        let mesh = try await DesktopWorkflowCommand.run(["action":"make", "op":"stl",
            "thread":workspace.assemblyID!, "revision":0, "target":"1.7"])
        let stl = try JSONDecoder().decode(MakePane.Mesh.self, from: mesh)
        try check(stl.triangles > 0 && stl.solids == 1, "Native Make bridge exported selected lid")
        _ = try await script("cameraPreset('iso');return true")
        workspace.navigate(.options)
        _ = try await script("""
            await placementAction(thread,'part','1.7');
            await placementAction(thread,'explore',choice.id,{view:'front', range:25, gap:1});
            return true
        """)
        try await pause()
        try check(workspace.study?.options.count == 440 && workspace.study?.qualified ?? 0 > 0, "Ranked 440 lid placements")
        try await windowImage("options")
        _ = try await script("await placementAction(thread, 'candidate', '1');return true")
        try await pause()
        try check(workspace.preview, "Previewed the selected study result")
        try await windowImage("candidate")
        workspace.navigate(.simulate)
        _ = try await script("await placementAction(thread, 'sweep', draft.id);return true")
        try await pause()
        try check(workspace.sweep?.tested == 13 && workspace.sweep?.contacts.isEmpty == false, "Screened full path against 13 other parts")
        try await windowImage("motion")
        let stepChat = workspace.placementChat
        let context = stepChat.canvasContext?(stepChat.history.key)
        let visible = context?["visible"] as? JSONObject
        let viewportNow = visible?["viewport"] as? JSONObject
        let view = viewportNow?["view"] as? JSONObject
        try check(context?["panel"] as? String == "simulate" && visible?["part"] as? String == "1.7" &&
                  (view?["preview_delta_mm"] as? [Double])?.last == 22.5,
                  "STEP Chat received Simulate, the selected lid and unsaved 22.5 mm move")
        if ProcessInfo.processInfo.environment["OUTPACE_LIVE_CANVAS"] == "1" {
            stepChat.draft = "What tab is open and which part is selected? Give the preview move in mm, say if saved, and summarize the path check in 45 words or fewer."
            stepChat.send(provider: .codex, model: "", viewing: nil)
            for _ in 0..<670 where stepChat.running { try await pause() }
            print("Live canvas answer", stepChat.error ?? stepChat.history.messages.last?.text ?? "none")
            try await windowImage("canvas-answer")
        }
        try await undoKey(.control)
        for _ in 0..<30 where workspace.preview { try await pause() }
        try check(!workspace.preview, "Control-Z dismissed the candidate")
        workspace.navigate(.design)
        let move = """
          cameraPreset('top');
          const key=scene.items[0].id;
          await placementAction(thread,'part',key);
          const a=project(choice.center);
          await arrow([a,[a[0]+320,a[1]]]);return draft?.distance || 0;
        """
        window.makeFirstResponder(board)
        let distance = try await script(move)
        try await pause()
        try check(distance as? Double == 320 && workspace.preview, "Created real placement preview")
        try await windowImage("preview")
        try await undoKey(.control)
        for _ in 0..<30 where workspace.preview { try await pause() }
        try check(!workspace.preview && workspace.placementRevision == 0, "Control-Z cancels the preview")
        _ = try await script(move)
        _ = try await board.evaluateJavaScript("$('apply').click(); true")
        for _ in 0..<300 {
            if workspace.placementRevision == 1 || workspace.inspection?.failure != nil { break }
            try await pause()
        }
        try check(workspace.placementRevision == 1, workspace.inspection?.failure ?? "Verified STEP committed")
        try await pause()
        try check(workspace.unread["history"] == 1 && workspace.unread["make"] == 1, "Unread history and Make badges")
        try await windowImage("badges")
        workspace.navigate(.history)
        try await windowImage("verified")
        try check(workspace.unread["history"] == nil && workspace.unread["make"] == 1 &&
                    !workspace.visibleChanges.isEmpty, "Reading History highlights the move and clears only that badge")
        workspace.navigate(.make)
        let inventory = AppPaths.workspace.appendingPathComponent("desktop/inventory.sqlite")
        for _ in 0..<150 where !FileManager.default.fileExists(atPath: inventory.path) { try await pause() }
        try await pause()
        try await windowImage("make")
        try check(FileManager.default.fileExists(atPath: inventory.path), "Make loaded real inventory from the saved board")
        workspace.navigate(.history)
        try await pause()
        window.makeFirstResponder(board)
        try await undoKey(.command)
        for _ in 0..<55 where workspace.placementRevision == 1 { try await pause() }
        let reset = try await board.evaluateJavaScript("scene.history.length===0 && Object.keys(scene.offsets).length===0")
        try check(workspace.placementRevision == 2 && reset as? Bool == true,
                  "Command-Z restores exact original offsets and removes the applied move")
        try check(workspace.inspection?.wires.count == 1, "Wire survived verification and undo")
        try check(workspace.unread["checks"] == nil, "Undo retires obsolete move notices")
        try await windowImage("undone")
        workspace.navigate(.files)
        workspace.request("resume",id:original!)
        for _ in 0..<240 {
            if workspace.assemblyID==original && !workspace.isOpening {break}
            try await pause()
        }
        try check(workspace.assemblyID==original && workspace.recent.contains(where:{$0.id==original}),"Recent assembly resumed with original identity")
        try check(window.isVisible && board.window===window && NSApp.windows.filter({$0.isVisible && $0.styleMask.contains(.titled)}).count==1,"One visible application window")
        // Recreate the viewer the way a fresh app launch would. The earlier KitBot
        // should be preferred even though the enclosure was imported more recently.
        try check(workspace.placementChat.draft == "Check the selected part", "Recovered first STEP chat draft")
        let restored = OutpaceWorkspace()
        try check(restored.pending?["id"] == original, "Launch targets the exact last file")
        window.contentView = NSHostingView(rootView: ReviewWindow(chat: chat, workspace: restored))
        for _ in 0..<240 {
            if restored.assemblyID==original && !restored.isOpening {break}
            try await pause()
        }
        try check(restored.assemblyID==original && !restored.initialising,"Last active assembly reopened on startup")
        try check(restored.placementChat.history.messages.count == workspace.placementChat.history.messages.count,
                  "Recovered conversation on restart")
        try await windowImage("05-restored")
    }
}
