import AppKit
import SwiftUI
import WebKit

// Window routing only. Each editor retains its own draft while another is visible.
enum OutpacePage: String, Hashable {
    case design, assembly, drivetrain, trials
}

struct AssemblyLink: Identifiable {
    let id: String
    let title: String
}

class StudioWorkspace: ObservableObject {
    @Published var page: OutpacePage {
        didSet {
            if page == .design { rememberFile(nil) }
            if page == .assembly, openingTitle == nil, let assemblyID { rememberFile(assemblyID) }
            if page == .drivetrain { hasDrivetrain = true }
            if page == .trials { hasTrials = true }
        }
    }
    @Published var hasDrivetrain = false
    @Published var hasTrials = false
    @Published var assemblyName = "Assembly"
    @Published var recent: [AssemblyLink] = []
    @Published var assemblyID: String?
    @Published var initialising = true
    @Published var busy = false
    @Published var preview = false
    weak var placementView: WKWebView?

    func undoPlacement() -> Bool {
        guard page == .assembly, openingTitle == nil, let assemblyID, let placementView else { return false }
        placementView.callAsyncJavaScript("return window.undoPlacement(board)",
            arguments: ["board": assemblyID], in: nil, in: .page) { [weak self] result in
            guard let self, self.assemblyID == assemblyID, self.page == .assembly else { return }
            if case .failure(let failure) = result { self.problem = failure.localizedDescription }
        }
        return true
    }
    @Published var pending: [String:String]?
    @Published var openFile = 0
    @Published var newFile = 0
    @Published var openingTitle: String?
    @Published var placementRevision = 0
    @Published var partCount = 0
    @Published var selectedPart: String?
    @Published var selectedID: String?
    // Standalone gesture tests only load this WebKit bridge. The native app supplies chat.
    var chatRunning: Bool { false }
    func receiveSidebar(_ packet: [String: Any]) {}
    func openConversation(_ thread: String, title: String) {}
    func selectionChanged(_ thread: String, reference: [String: Any]) {}
    private var lastFile: URL { AppPaths.workspace.appendingPathComponent("desktop/active-placement") }

    func rememberFile(_ thread: String?) {
        do {
            try FileManager.default.createDirectory(at: lastFile.deletingLastPathComponent(),
                                                    withIntermediateDirectories: true)
            try Data((thread ?? "").utf8).write(to: lastFile, options: .atomic)
        } catch { problem = "Could not remember the active file. " + error.localizedDescription }
    }

    func finishOpening(_ id: String, _ title: String) {
        assemblyName = title
        assemblyID = id
        openConversation(id, title: title)
        selectedPart = nil
        selectedID = nil
        openingTitle = nil
        if page == .assembly { rememberFile(id) }
    }

    func failedOpening(_ error: String) {
        openingTitle = nil
        if assemblyID == nil, page == .assembly { page = .design }
        problem = error
    }
    @Published var problem: String?
    @Published var storageRevision = 0
    var hasAssembly: Bool { assemblyID != nil }
    var isOpening: Bool { (!initialising && busy) || pending != nil || openingTitle != nil }

    init() {
        page = .design
        let saved = try? String(contentsOf: lastFile, encoding: .utf8)
        // An empty marker means the user deliberately selected a native design.
        // The prior Studio preview used its own defaults domain but the same CAD storage.
        if let id = saved ?? Self.legacyPlacement(), !id.isEmpty {
            openingTitle = "Saved STEP"
            pending = ["op": "resume", "id": id]
            page = .assembly
        }
    }

    static func legacyPlacement() -> String? {
        let environment = ProcessInfo.processInfo.environment
        guard environment["MCCAD_OUT"] == nil, environment["MCCAD_STUDIO_DIR"] == nil else { return nil }
        let defaults = UserDefaults.standard
        let prior = defaults.persistentDomain(forName: "com.mccad.studio-preview")
        let root = DesignStudio.Bridge.storageLocation
        let priorRoot = (prior?["StudioStorage"] as? String).map {
            URL(fileURLWithPath: $0, isDirectory: true).standardizedFileURL
        } ?? AppPaths.workspace.appendingPathComponent("studio", isDirectory: true)
        let candidates = [defaults.string(forKey: "OutpaceAssemblyID"),
                          priorRoot.path == root.path ? prior?["OutpaceAssemblyID"] as? String : nil]
        return candidates.compactMap { $0 }.first { id in
            id.range(of: "^[a-zA-Z0-9_-]{1,64}$", options: .regularExpression) != nil &&
                FileManager.default.fileExists(atPath: root.appendingPathComponent("boards/\(id)/state.json").path)
        }
    }

    func confirmReplacement() -> Bool {
        guard preview else { return true }
        let alert = NSAlert()
        alert.messageText = "Discard this move preview?"
        alert.informativeText = "Opening a different STEP replaces the current preview. You can still open a design file without discarding it."
        alert.addButton(withTitle:"Keep preview")
        alert.addButton(withTitle:"Discard preview")
        return alert.runModal() == .alertSecondButtonReturn
    }

    func request(_ op: String, id: String = "", file: URL? = nil, title: String? = nil) {
        if op == "resume", assemblyID == id, openingTitle == nil { page = .assembly; return }
        guard !chatRunning else {
            problem = "Stop the current STEP chat or wait for it to finish before opening another STEP."
            return
        }
        if initialising && pending?["op"] == "resume" && assemblyID == nil {
            pending = nil
            openingTitle = nil
        }
        guard !isOpening else {
            problem = "An assembly is still opening. Try again when it finishes."
            return
        }
        guard confirmReplacement() else { return }
        var message = ["op":op, "id":id]
        if let file {
            do {
                let start = file.startAccessingSecurityScopedResource()
                defer { if start { file.stopAccessingSecurityScopedResource() } }
                let key = try DesignStudio.Bridge.storeSTEP(file, in:DesignStudio.Bridge.storageLocation)
                message["source"] = key
                message["title"] = String((title ?? file.lastPathComponent).prefix(300))
            } catch { problem = error.localizedDescription; return }
        }
        openingTitle = message["title"] ?? recent.first(where: { $0.id == id })?.title
            ?? (op == "sample" ? "Sample enclosure" : "FIRST KitBot 2026")
        pending = message
        page = .assembly
    }

    func openKitBot() {
        if assemblyName=="FIRST KitBot 2026", hasAssembly, !isOpening {page = .assembly;return}
        if initialising {request("latestKitBot");return}
        if let board = recent.first(where: { $0.title == "FIRST KitBot 2026" }) {
            request("resume", id:board.id)
        } else {
            request("kitbot")
        }
    }
}

struct DesignStudio: NSViewRepresentable {
    let measures: DisplayUnits
    @ObservedObject var workspace: StudioWorkspace
    var assembly = false
    final class Bridge: NSObject, WKScriptMessageHandler {
        var lastUnits: DisplayUnits?
        weak var workspace: StudioWorkspace?
        var assembly = false
        var ready = false
        private var delivering = false


        static func storeSTEP(_ file:URL, in root:URL) throws -> String {
            guard ["step","stp"].contains(file.pathExtension.lowercased()) else {
                throw CocoaError(.fileReadUnsupportedScheme)
            }
            let key=UUID().uuidString.replacingOccurrences(of:"-",with:"").lowercased()
            let directory=root.appendingPathComponent("imports")
            try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:true)
            try FileManager.default.copyItem(at:file.resolvingSymlinksInPath(),to:directory.appendingPathComponent(key+".step"))
            return key
        }

        func deliver(){
            guard ready, assembly, !delivering, let workspace, let page,
                  let request = workspace.pending,
                  let json = try? JSONSerialization.data(withJSONObject:request) else {return}
            delivering = true
            page.evaluateJavaScript("window.openOutpaceAssembly("+String(decoding:json,as:UTF8.self)+")") { [weak self] _,error in
                self?.delivering = false
                if workspace.pending == request { workspace.pending = nil }
                if let error { workspace.failedOpening(error.localizedDescription) }
            }
        }

        func host(_ message:[String:Any]){
            guard let workspace,assembly else{return}
            if let failure = message["openError"] as? String { workspace.failedOpening(failure) }
            if let rows=message["boards"] as? [[String]] {
                workspace.recent = rows.compactMap { row -> AssemblyLink? in
                    guard row.count==2 else {return nil}
                    return AssemblyLink(id:row[0],title:row[1])
                }
            }
            if let title=message["title"] as? String, let id=message["thread"] as? String {
                workspace.finishOpening(id, title)
            }
            if let id = message["thread"] as? String, id == workspace.assemblyID {
                workspace.receiveSidebar(message)
            }
            if let id = message["thread"] as? String, id == workspace.assemblyID,
               let revision = message["revision"] as? Int, let sha = message["sha"] as? String,
               let count = message["count"] as? Int {
                workspace.partCount = count
                workspace.placementRevision = revision
                workspace.selectedPart = message["partName"] as? String
                var reference: [String: Any] = ["thread": id, "revision": revision, "sha": sha]
                reference["target"] = message["target"] as? String
                workspace.selectionChanged(id, reference: reference)
                workspace.selectedID = reference["target"] as? String
            }
            if let busy=message["busy"] as? Bool {workspace.busy=busy}
            if let preview=message["preview"] as? Bool {workspace.preview=preview}
            if message["ready"] as? Bool == true {
                ready=true
                workspace.initialising = false
                if workspace.pending?["op"] == "latestKitBot" {
                    workspace.pending = nil
                    workspace.openingTitle = nil
                    workspace.openKitBot()
                } else if let request = workspace.pending, request["op"] == "resume",
                          !workspace.recent.contains(where: { $0.id == request["id"] }) {
                    workspace.pending = nil
                    workspace.failedOpening("The saved STEP is unavailable. Open it again from Projects.")
                }
                deliver()
            }
        }
        weak var page: WKWebView?
        var executableURL = Bundle.main.executableURL
        private let feedQueue=DispatchQueue(label:"studio.history")
        private var feed: Process?
        private var input: FileHandle?
        private var output: FileHandle?
        private var baseURL: URL?
        private var reading=false

        // Keep a local MCP session ready for interactive chat, previews and history.
        private func closeFeed() {
            try? input?.close()
            try? output?.close()
            feed=nil; input=nil; output=nil
        }
        func shutdown() { feedQueue.async { self.closeFeed() } }
        private func feedMessage(_ id:String, thread:String, request:[String:Any]?=nil) {
            if request==nil && reading { reply(id,["busy":true]);return }
            var packet:[String:Any]=["thread":thread]
            if let request=request { packet["request"]=request }
            guard let json=try? JSONSerialization.data(withJSONObject:packet) else {
                reply(id,["error":"Invalid Studio request."]);return
            }
            if request==nil { reading=true }
            let isRead=request==nil
            let base=storage, exe=executableURL
            feedQueue.async {
                var response:[String:Any]=["error":"Lost the studio history connection. Reopen this chat."]
                do {
                    if self.baseURL != base || self.feed?.isRunning != true {
                        self.closeFeed()
                        let process=Process(),stdin=Pipe(),stdout=Pipe()
                        process.executableURL=exe
                        process.arguments=["--studio-client",thread,"feed"]
                        var env=ProcessInfo.processInfo.environment
                        env["MCCAD_STUDIO_DIR"]=base.path
                        process.environment=env
                        process.standardInput=stdin;process.standardOutput=stdout
                        process.standardError=FileHandle.nullDevice
                        try process.run()
                        self.input=stdin.fileHandleForWriting
                        self.output=stdout.fileHandleForReading
                        self.feed=process
                        self.baseURL=base
                    }
                    try self.input?.write(contentsOf:json+Data([10]))
                    var bytes=Data()
                    while let next=self.output?.availableData, !next.isEmpty {
                        bytes.append(next)
                        if bytes.last==10 { break }
                    }
                    if let result=try JSONSerialization.jsonObject(with:bytes) as? [String:Any] {response=result}
                } catch { self.closeFeed() }
                let result=response
                DispatchQueue.main.async {
                    if isRead { self.reading=false }
                    self.reply(id,result)
                }
            }
        }
        var storage: URL { Self.storageLocation }
        static var storageLocation: URL {
            if let path = ProcessInfo.processInfo.environment["MCCAD_STUDIO_DIR"] ?? UserDefaults.standard.string(forKey:"StudioStorage") {
                return URL(fileURLWithPath:path,isDirectory:true).standardizedFileURL
            }
            return AppPaths.workspace.appendingPathComponent("studio")
        }
        func reply(_ id:String, _ result:Any) {
            guard let bytes = try? JSONSerialization.data(withJSONObject:[id,result]) else { return }
            page?.evaluateJavaScript("receive(..."+String(decoding:bytes,as:UTF8.self)+")")
        }
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame, let m = message.body as? [String:Any],
                  let id=m["id"] as? String, let thread=m["thread"] as? String,
                  thread.range(of:"^[A-Za-z0-9_-]{1,64}$",options:.regularExpression) != nil,
                  let action=m["action"] as? String else { return }
            if action=="workspace" { host(m);return }
            if action=="storage" {
                if let workspace, workspace.isOpening || !workspace.confirmReplacement() { reply(id,[:]);return }
                let panel = NSOpenPanel()
                panel.title="Choose a Design Studio folder for CAD, chats and exports"
                panel.canCreateDirectories=true
                panel.canChooseDirectories=true
                panel.canChooseFiles=false
                if panel.runModal() == .OK, let folder=panel.url {
                    UserDefaults.standard.set(folder.path,forKey:"StudioStorage")
                    if let w=workspace {
                        w.assemblyID=nil;w.assemblyName="Assembly";w.recent=[];w.preview=false
                        w.rememberFile(nil); w.page = .design
                        w.initialising=true;w.storageRevision += 1
                    }
                    reply(id,["changed":true])
                } else { reply(id,["changed":false]) }
                return
            }
            if action=="recording" || action=="first5" || action=="moveDemo" {
                let path=AppPaths.engine.appendingPathComponent(action=="moveDemo" ? "mccad/studio/move-recorded.html" : action=="first5" ? "mccad/studio/first5-recorded.html" : "mccad/studio/recorded.html")
                if FileManager.default.fileExists(atPath:path.path) { NSWorkspace.shared.open(path) }
                reply(id,[:]);return
            }
            if action=="files" {
                let folder=storage.appendingPathComponent("chats").appendingPathComponent(thread)
                if let name=m["revisionFolder"] as? String,
                   name.range(of:"^r[0-9]+-[0-9a-f]{8}$",options:.regularExpression) != nil {
                    let file=folder.appendingPathComponent(name).appendingPathComponent("drivebase.step")
                    if FileManager.default.fileExists(atPath:file.path) {
                        NSWorkspace.shared.activateFileViewerSelecting([file])
                    } else { reply(id,["error":"The STEP file is no longer in this revision folder."]);return }
                } else { NSWorkspace.shared.open(folder) }
                reply(id,[:]);return
            }
            if action=="arrowDemo" {
                let path=AppPaths.engine.appendingPathComponent("mccad/studio/arrow-recorded.html")
                if FileManager.default.fileExists(atPath:path.path) { NSWorkspace.shared.open(path) }
                reply(id,[:]);return
            }
            if action=="assemblyFile" {
                guard let job=m["job"] as? String,
                      job.range(of:"^[a-f0-9]{32}$", options:.regularExpression) != nil else {reply(id,["error":"Unknown export"]);return}
                let file=storage.appendingPathComponent("boards/"+thread+"/"+job+"/assembly.step")
                if FileManager.default.fileExists(atPath:file.path){
                    NSWorkspace.shared.activateFileViewerSelecting([file]);reply(id,[:])
                }else{reply(id,["error":"STEP is unavailable"])}
                return
            }
            if action=="assembly",var body=m["board"] as? [String:Any] {
                if body["op"] as? String == "browse" {
                    let picker=NSOpenPanel()
                    picker.title="Open a self-contained STEP assembly"
                    picker.allowsMultipleSelection=false
                    guard picker.runModal()==NSApplication.ModalResponse.OK,let file=picker.url else {
                        reply(id,["cancelled":true]);return
                    }
                    guard ["step","stp"].contains(file.pathExtension.lowercased()) else {
                        reply(id,["error":"Choose a .step or .stp file"]);return
                    }
                    do {
                        let key=try Self.storeSTEP(file,in:storage)
                        body=["op":"open","source":key,"title":String(file.lastPathComponent.prefix(300))]
                    } catch {reply(id,["error":error.localizedDescription]);return}
                }
                feedMessage(id,thread:thread,request:["text":"/assembly","provider":"gpt","board":body])
                return
            }
            if action=="history" { feedMessage(id,thread:thread);return }
            if ["gpt","gemini","claude"].contains(action), let text=m["text"] as? String,
               !text.trimmingCharacters(in:.whitespacesAndNewlines).hasPrefix("/") {
                let request:[String:Any]=["text":text,"queue":m["queue"] as? Bool ?? false,
                    "ink":m["ink"] as? [Any] ?? [],"provider":action,"background":true]
                feedMessage(id,thread:thread,request:request)
                return
            }
            guard ["cancel","unqueue","retry","restore","gpt","gemini","claude"].contains(action) else { return }
            let task=Process(), pipe=Pipe(), stdin=Pipe()
            task.executableURL=executableURL
            var args=["--studio-client",thread,action]
            if ["restore","retry"].contains(action), let index=m["revision"] as? Int { args += ["--restore",String(index)] }
            let data=(try? JSONSerialization.data(withJSONObject:["text":m["text"] as? String ?? "",
                "queue":m["queue"] as? Bool ?? false,"ink":m["ink"] as? [Any] ?? []])) ?? Data()
            if ["gpt","gemini","claude"].contains(action) { args.append("--packet") }
            let base=storage
            var environment=ProcessInfo.processInfo.environment
            environment["MCCAD_STUDIO_DIR"]=base.path
            task.environment=environment
            task.arguments=args
            task.standardInput=stdin;task.standardOutput=pipe;task.standardError=FileHandle.nullDevice
            do {
                try task.run()
                DispatchQueue.global().async {
                    try? stdin.fileHandleForWriting.write(contentsOf:data)
                    try? stdin.fileHandleForWriting.close()
                    let bytes=pipe.fileHandleForReading.readDataToEndOfFile()
                    task.waitUntilExit()
                    let raw=(try? JSONSerialization.jsonObject(with:bytes)) as? [String:Any]
                    DispatchQueue.main.async {
                        let result=raw ?? ["error":"No MCP response. Reopen the conversation to check its status."]
                        if let file=result["report"] as? String {
                            let url=URL(fileURLWithPath:file).standardizedFileURL
                            if url.path.hasPrefix(base.appendingPathComponent("reports").path+"/") && url.lastPathComponent=="index.html" { NSWorkspace.shared.open(url) }
                        }
                        self.reply(id,result)
                    }
                }
            } catch { reply(id,["error":error.localizedDescription]) }
        }
    }
    func makeCoordinator()->Bridge { Bridge() }
    func makeNSView(context:Context)->WKWebView {
        let config=WKWebViewConfiguration()
        config.userContentController.addUserScript(measures.bootstrap)
        context.coordinator.lastUnits = measures
        config.userContentController.add(context.coordinator,name:"studio")
        context.coordinator.workspace=workspace
        context.coordinator.assembly=assembly
        config.userContentController.addUserScript(WKUserScript(source:"window.outpaceHost=true;",injectionTime:.atDocumentStart,forMainFrameOnly:true))
        let page=WKWebView(frame:.zero,configuration:config)
        context.coordinator.page=page
        if assembly { workspace.placementView = page }
        let file=AppPaths.engine.appendingPathComponent(assembly ? "mccad/studio/assembly.html" : "mccad/studio/studio.html")
        page.loadFileURL(file,allowingReadAccessTo:AppPaths.engine.appendingPathComponent("mccad"))
        return page
    }
    func updateNSView(_ view: WKWebView, context: Context) {
        if context.coordinator.lastUnits != measures {
            context.coordinator.lastUnits = measures
            measures.apply(to: view)
        }
        context.coordinator.deliver()
    }
    static func dismantleNSView(_ view:WKWebView,coordinator:Bridge) {
        coordinator.shutdown()
        view.configuration.userContentController.removeScriptMessageHandler(forName:"studio")
    }
}
