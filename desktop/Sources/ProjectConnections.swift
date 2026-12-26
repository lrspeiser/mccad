import AppKit
import SwiftUI

struct ConnectedSource: Decodable, Identifiable {
    let source, provider, label, revision: String
    let file: Bool
    var id: String { source }
}

enum ProjectConnections {
    struct Response: Decodable {
        let sources: [ConnectedSource]
        let connected: ConnectedSource?
    }

    static func run(_ action: String, for key: CADProjectKey, args: JSONObject = [:],
                    file: URL? = nil) async throws -> Response {
        var request = args
        request["action"] = "project_connections"
        request["scope"] = ["project":key.project, "branch":key.branch]
        request["operation"] = action
        let data = try await DesktopWorkflowCommand.run(request, file:file)
        return try JSONDecoder().decode(Response.self, from:data)
    }

    static func githubLink(_ text: String) -> String {
        guard let detector = try? NSDataDetector(types:NSTextCheckingResult.CheckingType.link.rawValue) else {return ""}
        let urls = detector.matches(in:text,range:NSRange(text.startIndex...,in:text)).compactMap(\.url)
            .filter { $0.scheme == "https" && $0.host?.lowercased() == "github.com" &&
                $0.user == nil && $0.password == nil && $0.port == nil && $0.query == nil && $0.fragment == nil }
        return urls.count == 1 ? urls[0].absoluteString : ""
    }

    static func folderType(_ text:String) -> String {
        let hosts = ChatHandoff.webHosts(text)
        if hosts.contains("drive.google.com") {return "Google Drive"}
        if hosts.contains(where:{$0 == "dropbox.com" || $0.hasSuffix(".dropbox.com")}) {return "Dropbox"}
        if hosts.contains(where:{$0 == "1drv.ms" || $0 == "onedrive.live.com" || $0.hasSuffix(".sharepoint.com")}) {return "OneDrive"}
        if hosts.contains(where:{$0.hasSuffix(".onshape.com") || $0.hasSuffix(".autodesk.com")}) {return "CAD exports"}
        return "Local folder"
    }
}

struct ConnectionSettings: View {
    @ObservedObject var chat: CADChatState
    var close: (() -> Void)? = nil
    var setup = false

    var body: some View {
        if chat.noSelection {
            VStack {
                Text("Open a project to connect files.")
                if let close { Button("Done",action:close) }
            }.padding(30)
        } else {
            ProjectSourcesView(key:chat.history.key, name:chat.history.projectName, setup:setup, close:close)
                .id(chat.history.key)
        }
    }
}

struct ProjectSourcesView: View {
    let key: CADProjectKey
    let name: String
    var setup = false
    var close: (() -> Void)? = nil
    var useInChat: (() -> Void)? = nil
    @State var url = ""
    @State var kind = "Local folder"
    @State private var account: JSONObject = [:]
    @State private var items: [ConnectedSource] = []
    @State private var busy = false
    @State private var openBrowser = false
    @State private var problem = ""
    @State private var message = ""
    @State private var selectedFile: URL?
    @State private var selectedFolder = false
    @State private var confirmation = false
    private var state: String { account["state"] as? String ?? "" }
    private var pending: Bool { state == "pending" || state == "starting" }
    private var clean: String { url.trimmingCharacters(in:.whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                VStack(alignment:.leading,spacing:3) {
                    Text(setup ? "Connect project files" : "Connections").font(.title2.bold())
                    Text(name + " · " + key.branch).lineLimit(1).foregroundStyle(OutpacePalette.teal)
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                if let close {
                    Button(setup && items.isEmpty ? "Skip for now" : "Done",action:close)
                        .disabled(busy).keyboardShortcut(.cancelAction)
                }
            }
            Text("Optional. All chats and MCP clients working on this project branch can read these files on this Mac. Your model may receive file contents. Connecting won’t publish or edit the originals.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            Divider()
            ScrollView {
                VStack(alignment:.leading,spacing:18) {
                    if !items.isEmpty {
                        ForEach(items) { item in
                            HStack {
                                Image(systemName:item.file ? "doc" : "folder")
                                VStack(alignment:.leading) {
                                    Text(item.label).font(.body.weight(.medium)).textSelection(.enabled)
                                    Text(item.provider + (item.revision.isEmpty ? " · Live on this Mac" : " · Commit " + item.revision.prefix(10)))
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button("Disconnect") { update("disconnect",["source":item.id]) }
                            }
                        }
                        Text("Disconnect stops future reads. Existing copies, chat and imported CAD stay in the project.")
                            .font(.caption).foregroundStyle(.secondary)
                        Divider()
                    }
                    github
                    Divider()
                    local
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,8)
                    .disabled(busy)
            }
            if !problem.isEmpty {Text(problem).foregroundStyle(.orange).textSelection(.enabled)}
            if !message.isEmpty {Text(message).foregroundStyle(OutpacePalette.teal)}
            if let useInChat, !items.isEmpty {
                Button("Send using project connections", action:useInChat)
                    .buttonStyle(.borderedProminent).disabled(busy)
            }
        }.padding(24).frame(width:670,height:596).background(OutpacePalette.surface)
            .preferredColorScheme(.dark).tint(OutpacePalette.teal)
            .interactiveDismissDisabled(busy)
            .onAppear { update("list") }
            .onReceive(Timer.publish(every:2,on:.main,in:.common).autoconnect()) { _ in
                if pending && !busy { signIn("account") }
            }
            .alert("Connect to this project?",isPresented:$confirmation) {
                Button("Cancel",role:.cancel) { selectedFile = nil }
                Button("Connect read-only") {
                    if let file = selectedFile {
                        update("connect",["provider":kind],file:file)
                        selectedFile=nil
                    } else {
                        update("connect",["provider":"GitHub","url":clean])
                    }
                }
            } message: {
                Text((selectedFile?.path ?? clean) + "\n\n" + (selectedFile == nil
                     ? "Outpace will pin this GitHub location at its current commit. Repository and folder links include supported files in subfolders. Paste the same link again to refresh."
                     : selectedFolder ? "This includes supported files in subfolders, including files added later." : "Only this file will be readable.")
                     + " Choose only material you can share with the model.")
            }
    }

    @ViewBuilder private var github: some View {
        VStack(alignment:.leading,spacing:8) {
            Label("GitHub",systemImage:"lock.shield").font(.headline)
            if state == "signed_in" {
                Text("Connected as @" + (account["login"] as? String ?? "") + " · Uses your Outpace GitHub account")
                    .font(.callout).foregroundStyle(.secondary)
            } else if pending {
                if let code = account["code"] as? String {
                    HStack {
                        Text(code).font(.title3.monospaced().bold()).textSelection(.enabled)
                        Button("Copy code") { putOnClipboard(code) }
                        Link("Open GitHub",destination:URL(string:"https://github.com/login/device")!)
                    }
                    Text("Enter this code on GitHub only. Keep it private.").font(.caption)
                } else {Text("Waiting for GitHub…")}
                Button("Cancel sign-in") { signIn("sign_out") }
            } else {
                Text("GitHub CLI requests account permissions including private repositories, organizations and gists. You choose the project’s files separately.").font(.callout).foregroundStyle(.secondary)
                HStack {
                    Button("Sign in with GitHub") { signIn("sign_in") }
                    Button("Use existing GitHub CLI sign-in") { signIn("sign_in",existing:true) }
                }
            }
            TextField("Paste an https://github.com repository, folder or file link",text:$url)
                .textFieldStyle(.roundedBorder).accessibilityIdentifier("source-url")
            Button("Connect GitHub location…") { selectedFile=nil;confirmation=true }
                .disabled(clean.isEmpty || state != "signed_in")
        }
    }

    private var local: some View {
        VStack(alignment:.leading,spacing:8) {
            Label("Files in Finder",systemImage:"folder").font(.headline)
            HStack {
                Picker("Location",selection:$kind) {
                    ForEach(["Local folder","Google Drive","iCloud Drive","Dropbox","OneDrive","Git checkout","CAD exports"],id:\.self) { Text($0).tag($0) }
                }.frame(width:265)
                Button("Choose file or folder…") {
                    let picker=NSOpenPanel()
                    picker.canChooseFiles=true
                    picker.canChooseDirectories=true
                    picker.allowsMultipleSelection=false
                    picker.prompt="Review access"
                    if picker.runModal() == .OK, let file=picker.url {
                        selectedFile=file
                        selectedFolder=(try? file.resourceValues(forKeys:[.isDirectoryKey]).isDirectory) == true
                        confirmation=true
                    }
                }
            }
            Text(kind == "CAD exports" ? "Export STEP, IGES or BREP from your CAD app into a dedicated folder. Connect that folder to pick up future exports." :
                 kind == "Git checkout" ? "Choose a local GitHub, GitLab or Bitbucket checkout. Pull updates in your Git client." :
                 kind == "Local folder" ? "Choose a design folder or an individual file. Avoid folders containing credentials." :
                 "Choose a downloaded folder from " + kind + " in Finder. Online-only documents need a local export first.")
                .fixedSize(horizontal:false,vertical:true).foregroundStyle(.secondary).font(.callout)
            Text("STEP, IGES, BREP, KiCad, PDFs, Word, CSV, Markdown and text · 32 MiB per file")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func applyAccount(_ data:JSONObject) {
        account=data
        if pending && openBrowser && data["code"] != nil {
            openBrowser=false
            NSWorkspace.shared.open(URL(string:"https://github.com/login/device")!)
        }
        if let reason = data["message"] as? String { problem=reason }
    }

    private func signIn(_ action:String,existing:Bool=false) {
        guard !busy else {return}
        busy=true;problem="";message=""
        if action=="sign_in" { openBrowser = !existing }
        Task {
            defer { busy=false }
            do { applyAccount(try await ShareCommand.grotto(["action":action,"confirm":true,"use_existing":existing])) }
            catch { problem=error.localizedDescription }
        }
    }

    private func update(_ action:String,_ args:JSONObject=[:],file:URL?=nil) {
        guard !busy else {return}
        busy=true;problem="";message=""
        Task {
            defer { busy=false }
            do {
                let result = try await ProjectConnections.run(action,for:key,args:args,file:file)
                items=result.sources
                if action == "list" { applyAccount(try await ShareCommand.grotto(["action":"account"])) }
                if action == "disconnect" {message="Disconnected from this project."}
                if result.connected != nil {message="Connected. Ask in chat to review the files or import CAD."}
            } catch { problem=error.localizedDescription }
        }
    }
}
