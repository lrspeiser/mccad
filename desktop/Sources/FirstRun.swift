import AppKit
import Foundation
import SwiftUI

enum ChatDestination: String, CaseIterable {
    case codex, claude, gemini
    var client: AgentConnection { AgentConnection(rawValue:rawValue)! }
    var title: String { self == .codex ? "ChatGPT" : self == .claude ? "Claude" : "Gemini" }
    var detail: String { self == .gemini ? "Antigravity CLI" : client.name }
    var symbol: String {
        switch self {
        case .codex: "bubble.left.and.text.bubble.right"
        case .claude: "chevron.left.forwardslash.chevron.right"
        case .gemini: "sparkles"
        }
    }
    var signInTitle: String {
        switch self {
        case .codex: return "Sign in with ChatGPT"
        case .claude: return "Sign in with Claude"
        case .gemini: return "Sign in with Google"
        }
    }
    var accountHint: String {
        switch self {
        case .codex: return "Choose a ChatGPT workspace with Codex access in your browser."
        case .claude: return "Choose your Claude plan with Claude Code access in the browser."
        case .gemini: return "Choose your Google account and an eligible Antigravity plan."
        }
    }
    var billingHint: String {
        switch self {
        case .codex: return "Outpace chat requires ChatGPT sign-in. For API billing, use an external client with the Outpace connection below."
        case .claude: return "For metered billing, sign in to Claude Console through Claude Code, then return and refresh. Usage is billed to that account."
        case .gemini: return "For metered billing, configure Antigravity with a Google Cloud project. A Gemini API key alone does not sign you in. For key-only use, follow Google’s CLI instructions and connect externally below."
        }
    }
    var billingURL: URL {
        switch self {
        case .codex: return URL(string:"https://developers.openai.com/codex/auth/")!
        case .claude: return URL(string:"https://code.claude.com/docs/en/authentication")!
        case .gemini: return URL(string:"https://antigravity.google/docs/install/?tab=cli")!
        }
    }
    static var providerKey: String {
        // Keep isolated workspaces from changing the main app’s chat setting.
        if ProcessInfo.processInfo.environment["MCCAD_OUT"] != nil {
            return "cadChatProvider." + AppPaths.workspace.path
        }
        return "cadChatProvider"
    }
    var program: String { self == .gemini ? "agy" : rawValue }
    var binaryKey: String { Self.providerKey + ".executable." + program }
    static func clientEnvironment() -> [String:String] {
        var env = ProcessInfo.processInfo.environment
        for choice in allCases {
            if let path = UserDefaults.standard.string(forKey:choice.binaryKey),
               URL(fileURLWithPath:path).lastPathComponent == choice.program,
               FileManager.default.isExecutableFile(atPath:path) {
                env["OUTPACE_CLI_" + choice.rawValue.uppercased()] = path
            }
        }
        return env
    }
    static var record: URL { AppPaths.workspace.appendingPathComponent("desktop/agent-choice.json") }
    static var saved: Self? {
        guard let value = json(record)["client"] as? String else { return nil }
        return value == "native" ? .codex : Self(rawValue: value)
    }
    static var returning: Bool {
        // Never strand existing work behind setup after an upgrade. MCP startup alone
        // creates a directory, so directory existence is not a first-launch marker.
        if saved != nil { return true }
        let folder = AppPaths.workspace.appendingPathComponent("desktop")
        return ["files.json", "chat-history.json", "no-selection", "file-trash.json"].contains {
            FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path)
        }
    }
}

@MainActor final class FirstRunConnection: ObservableObject {
    @Published private(set) var destination = ChatDestination.codex
    @Published private(set) var code = ""
    @Published private(set) var checking = false
    @Published private(set) var error: String?
    @Published var copied = ""
    @Published private(set) var state = "detecting"
    @Published private(set) var job: String?
    @Published private(set) var linked = false
    private var process: Process?
    private var generation = UUID()
    var busy: Bool { checking || job != nil }
    var installed: Bool { ["ready", "signedOut", "api", "unknown"].contains(state) }
    var canCheck: Bool { state == "ready" || state == "unknown" }
    var ready: Bool { state == "ready" }

    func stopJob() {
        generation = UUID()
        if process?.isRunning == true { process?.terminate() }
        process = nil
        job = nil
    }

    func run(_ action: String) {
        guard !busy, let binary = Bundle.main.executableURL else { return }
        let token = UUID()
        generation = token
        job = action
        error = nil
        copied = ""
        let child = Process()
        child.executableURL = binary
        child.arguments = ["--provider-setup",action,destination.rawValue]
        child.environment = ChatDestination.clientEnvironment()
        child.standardInput = FileHandle.nullDevice
        child.standardError = FileHandle.nullDevice
        let pipe = Pipe()
        // Provider login opens its own browser and may print a one-time link.
        // Do not capture, persist or forward any of that output.
        if action == "login" { child.standardOutput = FileHandle.nullDevice }
        else { child.standardOutput = pipe }
        process = child
        child.terminationHandler = { [weak self] child in
            let ok = child.terminationStatus == 0
            var next = "failed"
            if action != "login", ok, let bytes = try? pipe.fileHandleForReading.readToEnd(),
               let obj = try? JSONSerialization.jsonObject(with:bytes) as? JSONObject {
                next = obj["state"] as? String ?? "failed"
            }
            let result = next
            Task { @MainActor in
                guard let self, self.generation == token else { return }
                self.process = nil
                self.job = nil
                if action == "login" {
                    if ok { self.run("status") }
                    else { self.error = "Sign-in did not finish. Try again or sign in with the provider and refresh." }
                } else {
                    self.state = result
                    if result == "failed" {
                        self.error = "Couldn’t verify the client. Retry, or get the official app and select its executable."
                    }
                }
            }
        }
        do { try child.run() }
        catch {
            process = nil
            job = nil
            state = "failed"
            self.error = "Couldn’t start setup. Please retry."
        }
    }

    private var expiry = Date.distantPast
    private var directory: URL { ChatDestination.record.deletingLastPathComponent() }
    private var request: URL { directory.appendingPathComponent("connection-request.json") }
    private func receipt(_ id: String) -> URL { directory.appendingPathComponent("connection-" + id + ".json") }

    func select(_ value: ChatDestination) {
        cancel()
        destination = value
        linked = false
        state = "detecting"
        copied = ""
        error = nil
        prepare()
        run("status")
    }

    func cancel() {
        stopJob()
        checking = false
        guard !code.isEmpty else { return }
        if json(request)["code"] as? String == code { try? FileManager.default.removeItem(at: request) }
        try? FileManager.default.removeItem(at: receipt(code))
        code = ""
    }

    private func prepare(local: Bool = false) {
        cancel()
        error = nil
        let id = String(UUID().uuidString.lowercased().replacingOccurrences(of:"-",with:"").prefix(12))
        expiry = Date().addingTimeInterval(1800)
        do {
            try AppPaths.ensureWorkspace()
            let payload: JSONObject = ["code":id,"client":destination.rawValue,"local":local,"expires":expiry.timeIntervalSince1970]
            try JSONSerialization.data(withJSONObject: payload).write(to: request, options: .atomic)
            code = id
        } catch {
            self.error = "Could not save setup. Check that Outpace can write to its workspace."
        }
    }

    func locate() {
        let panel = NSOpenPanel()
        panel.title = "Choose the " + destination.program + " executable you installed"
        panel.prompt = "Use " + destination.program
        panel.showsHiddenFiles = true
        panel.resolvesAliases = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard url.lastPathComponent == destination.program,
              FileManager.default.isExecutableFile(atPath:url.path) else {
            error = "Select the executable named " + destination.program + "."
            return
        }
        UserDefaults.standard.set(url.path,forKey:destination.binaryKey)
        run("status")
    }

    func checkNative() async {
        guard !busy, canCheck else { return }
        prepare(local:true)
        guard !code.isEmpty else { return }
        let id = code
        checking = true
        do {
            try await GoalMCP().checkSignIn(id)
        } catch {
            guard id == code else { return }
            prepare()
            let message = error.localizedDescription.replacingOccurrences(
                of: "Error executing tool outpace_connect: ", with: ""
            )
            self.error = destination == .codex && message.hasPrefix("Sign into")
                ? "You’re signed out. Sign in with ChatGPT in Codex, then check again."
                : message
        }
    }

    func finishIfVerified() -> ChatDestination? {
        guard !code.isEmpty else { return nil }
        guard expiry > Date() else {
            if !busy { prepare() }
            return nil
        }
        let path = receipt(code)
        guard FileManager.default.fileExists(atPath: path.path) else { return nil }
        let data = json(path)
        guard data["code"] as? String == code, data["client"] as? String == destination.rawValue,
              json(request)["code"] as? String == code else { return nil }
        if json(request)["local"] as? Bool != true {
            linked = true
            prepare()
            run("status")
            return nil
        }
        do {
            try JSONEncoder().encode(["client":destination.rawValue]).write(to: ChatDestination.record, options: .atomic)
            UserDefaults.standard.set(destination.rawValue,forKey: ChatDestination.providerKey)
            cancel()
            return destination
        } catch {
            cancel()
            self.error = "Could not remember the connection. Check workspace permissions."
            return nil
        }
    }

    var testPrompt: String {
        "Call the Outpace MCP tool outpace_connect with code \"" + code + "\" on this Mac. Report the result. Do not open or modify any design."
    }

    var handoff: String {
        "Use the Outpace MCP tools for my current project. Check viewer_context and project_chat_read with include_activity=true before continuing. After working, use workflow_activity_append to record the request and a concise result with the relevant CAD handle. Keep unrelated messages private."
    }
    var setupPrompt: String {
        let client = destination.client
        return client.registration + "\nOnce the server is available, follow this step. " + testPrompt +
            " Otherwise ask me to start a new chat and paste the connection check there. For future design requests, " + handoff
    }
}

struct FirstRunScreen: View {
    let connected: (ChatDestination) -> Void
    var dismiss: (() -> Void)? = nil
    var initial: ChatDestination? = nil
    @StateObject var setup = FirstRunConnection()
    @State private var advanced = false
    private let accent = OutpacePalette.teal

    @State private var billing = false

    var body: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:15) {
                HStack {
                    Image(nsImage:NSApplication.shared.applicationIconImage)
                        .resizable().scaledToFit().frame(width:40,height:40)
                    VStack(alignment:.leading,spacing:2) {
                        Text("Connect your AI to Outpace").font(.system(size:25,weight:.semibold))
                        Text("Use your own account. No API key or Terminal needed.").foregroundStyle(.secondary)
                    }
                    Spacer()
                    if let dismiss { Button("Done",action:dismiss).keyboardShortcut(.cancelAction) }
                }
                HStack(spacing:10) {
                    ForEach(ChatDestination.allCases, id:\.self) { choice in choiceButton(choice) }
                }
                features
                VStack(alignment:.leading,spacing:12) {
                    steps
                    if let message = setup.error {
                        Text(message).foregroundStyle(.orange).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                        if setup.code.isEmpty { Button("Start a new check") { setup.select(setup.destination) } }
                    }
                    if setup.linked { Text("External app connected. Verify chat here to continue.").foregroundStyle(accent) }
                }.padding(18).frame(maxWidth:.infinity,alignment:.leading)
                    .background(.white.opacity(0.05),in:RoundedRectangle(cornerRadius:16))
                DisclosureGroup("API billing and other sign-in options",isExpanded:$billing) {
                    VStack(alignment:.leading,spacing:6) {
                        Text(setup.destination.billingHint + " Keep keys in your provider’s app.")
                        Link("Account instructions ↗",destination:setup.destination.billingURL)
                    }.padding(.vertical,6).frame(maxWidth:.infinity,alignment:.leading)
                }
                DisclosureGroup("Also work from " + setup.destination.detail,isExpanded:$advanced) {
                    external(setup.destination.client)
                    if !setup.copied.isEmpty { Text(setup.copied).foregroundStyle(accent) }
                }.disabled(setup.busy)
                Text("Provider limits and charges apply. You review CAD before applying changes.")
                    .font(.callout).foregroundStyle(.secondary)
            }.frame(width:710).padding(.vertical,24).frame(maxWidth:.infinity)
        }
        .background(RadialGradient(colors:[accent.opacity(0.065),.clear],center:.top,startRadius:0,endRadius:570))
        .background(OutpacePalette.surface)
        .onAppear { setup.select(initial ?? .codex) }
        .onDisappear { setup.cancel() }
        .onReceive(Timer.publish(every:0.55,on:.main,in:.common).autoconnect()) { _ in
            if let client = setup.finishIfVerified() { connected(client) }
        }
    }

    private var features: some View {
        let codex = setup.destination == .codex
        return VStack(alignment:.leading,spacing:4) {
            Text(codex ? "Recommended · Full Agent controls" : "Chat, project history, research, CAD, motion and Make")
                .font(.headline).foregroundStyle(accent)
            Text(codex
                 ? "Chat, research, CAD, motion and Make. Steer a running task, get quick answers with Luna or let Astra split complex work."
                 : "Follow-ups wait for the current task. Switch to ChatGPT in chat settings for live steering, Luna quick answers, parallel design or Codex memories and connections. Your project stays here.")
                .fixedSize(horizontal:false,vertical:true).foregroundStyle(.secondary)
        }
    }

    private func choiceButton(_ choice:ChatDestination) -> some View {
        let selected = choice == setup.destination
        return Button {
            advanced = false
            billing = false
            if !selected { setup.select(choice) }
        } label: {
            VStack(alignment:.leading, spacing:6) {
                HStack {
                    Image(systemName:choice.symbol).font(.system(size:20))
                    Spacer()
                    Image(systemName:selected ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(selected ? accent : .white.opacity(0.35))
                }.foregroundStyle(selected ? accent : .white).padding(.bottom,6)
                Text(choice.title).font(.headline)
                Text(choice.detail).font(.callout).foregroundStyle(.secondary)
            }.padding(15).frame(maxWidth:.infinity,alignment:.leading)
                .background(selected ? accent.opacity(0.1) : Color.white.opacity(0.03),in:RoundedRectangle(cornerRadius:13))
                .overlay(RoundedRectangle(cornerRadius:13).stroke(selected ? accent : Color.white.opacity(0.13)))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(setup.busy).accessibilityIdentifier("setup-" + choice.rawValue)
            .accessibilityValue(selected ? "Selected" : "")
    }

    private func row<Actions: View>(_ number: Int, done: Bool, _ title: String, _ text: String,
                                            @ViewBuilder actions: () -> Actions) -> some View {
        HStack(spacing:12) {
            Image(systemName:done ? "checkmark.circle.fill" : String(number)+".circle")
                .font(.title2).foregroundStyle(done ? accent : .secondary)
            VStack(alignment:.leading,spacing:4) {
                Text(title).font(.headline)
                Text(text).foregroundStyle(.secondary).font(.callout).fixedSize(horizontal:false,vertical:true)
            }
            Spacer(minLength:6)
            actions()
        }
    }

    private var steps: some View {
        let choice = setup.destination
        let login = setup.job == "login"
        let verify = choice == .codex
            ? "Check your ChatGPT sign-in. No message is sent."
            : "Send one short test using your account. No design is shared."
        return VStack(alignment:.leading,spacing:13) {
            row(1,done:setup.installed,choice.detail,
                setup.installed ? "Installed on this Mac." : setup.job == "install" ? "Downloading and verifying the official client…" :
                    setup.job == "status" ? "Looking for the client on this Mac…" : "Outpace will download and verify the official client.") {
                if setup.job == "install" || setup.job == "status" { ProgressView().controlSize(.small) }
                else if !setup.installed {
                    Button("Install " + choice.detail) { setup.run("install") }
                        .buttonStyle(.borderedProminent).accessibilityIdentifier("install-provider")
                } else {
                    Button("Refresh") { setup.run("status") }.disabled(setup.busy)
                        .accessibilityIdentifier("refresh-provider")
                }
            }
            Divider()
            row(2,done:setup.ready,setup.ready ? "Signed in" : choice.signInTitle,
                setup.ready ? "Using the account in " + choice.detail + "." :
                    login ? "Finish sign-in in your browser, then return here." :
                    setup.state == "api" ? "Codex is using API billing. Switching changes the account used by Codex on this Mac." :
                    setup.state == "unknown" ? "Couldn’t read the account. Try the connection check." : choice.accountHint) {
                if !setup.ready && !login {
                    Button(choice.signInTitle) { setup.run("login") }
                        .buttonStyle(.borderedProminent).disabled(!setup.installed || setup.busy)
                        .accessibilityIdentifier("signin-provider")
                }
            }
            Divider()
            row(3,done:false,"Verify Outpace chat",verify) {
                if setup.checking { ProgressView().controlSize(.small) }
                Button(setup.checking ? "Checking…" : "Check connection and start") {
                    advanced = false
                    Task { await setup.checkNative() }
                }.buttonStyle(.borderedProminent).controlSize(.large).tint(accent)
                    .disabled(!setup.canCheck || setup.busy).accessibilityIdentifier("check-provider")
            }
            if login || setup.job == "install" {
                Button("Cancel") { setup.stopJob(); setup.run("status") }
            } else if !setup.busy && (!setup.installed || setup.error != nil || setup.state == "unknown") {
                HStack {
                    Button("Locate " + choice.program + "…") { setup.locate() }
                    Link("Get " + choice.detail + " from the provider ↗",destination:choice.client.instructionsURL)
                }
            }
        }
    }

    private func external(_ client: AgentConnection) -> some View {
        VStack(alignment:.leading,spacing:10) {
            Text("Paste these instructions in " + setup.destination.detail + " and approve the MCP connection. If you restart that app, paste the check in a new chat. Outpace shows shared updates and results. Private conversations stay in the other app.")
                .fixedSize(horizontal:false,vertical:true)
            HStack {
                Button("Copy setup instructions") { copy(setup.setupPrompt,"Instructions copied") }
                    .accessibilityIdentifier("copy-setup")
                Button("Copy connection check") { copy(setup.testPrompt,"Check copied") }
                    .accessibilityIdentifier("copy-connection-check")
                Menu("More") {
                    Button("Copy Terminal command") { copy(client.command,"Command copied") }
                    Button("Copy JSON") { copy(AppPaths.agentConfig,"Configuration copied") }
                }.fixedSize()
            }.disabled(setup.code.isEmpty)
            if !setup.code.isEmpty {
                Label("Waiting for " + client.name + " · " + setup.code,systemImage:"clock")
                    .font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
            }
        }.padding(.top,8)
    }
    private func copy(_ text:String, _ status:String) {
        putOnClipboard(text)
        setup.copied = status
    }
}
