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
    private var expiry = Date.distantPast
    private var directory: URL { ChatDestination.record.deletingLastPathComponent() }
    private var request: URL { directory.appendingPathComponent("connection-request.json") }
    private func receipt(_ id: String) -> URL { directory.appendingPathComponent("connection-" + id + ".json") }

    func select(_ value: ChatDestination) {
        cancel()
        destination = value
        copied = ""
        error = nil
        prepare()
    }

    func cancel() {
        guard !code.isEmpty else { return }
        if json(request)["code"] as? String == code { try? FileManager.default.removeItem(at: request) }
        try? FileManager.default.removeItem(at: receipt(code))
        code = ""
        checking = false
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
        copied = "Selected " + destination.program + ". Check the connection again."
        error = nil
    }

    func checkNative() async {
        guard !checking else { return }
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
            self.error = message.hasPrefix("Sign into")
                ? "You’re signed out. Sign in with ChatGPT in Codex, then check again."
                : message
        }
    }

    func finishIfVerified() -> ChatDestination? {
        guard !code.isEmpty else { return nil }
        guard expiry > Date() else {
            cancel()
            error = "This check expired. Start a fresh connection check."
            return nil
        }
        let path = receipt(code)
        guard FileManager.default.fileExists(atPath: path.path) else { return nil }
        let data = json(path)
        guard data["code"] as? String == code, data["client"] as? String == destination.rawValue,
              json(request)["code"] as? String == code else { return nil }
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
    @StateObject private var setup = FirstRunConnection()
    @State private var advanced = false
    private let accent = OutpacePalette.teal

    var body: some View {
        VStack(spacing:18) {
            HStack(spacing:10) {
                Image(nsImage:NSApplication.shared.applicationIconImage)
                    .resizable().scaledToFit().frame(width:46,height:46)
                Text("Outpace").font(.system(size:25,weight:.semibold))
            }
            VStack(spacing:9) {
                Text("Which AI should power Outpace?").font(.system(size:33,weight:.semibold))
                Text("Chat here, or connect your other app to work on the same designs.")
                    .font(.system(size:15)).foregroundStyle(.secondary)
            }
            HStack(spacing:10) {
                ForEach(ChatDestination.allCases, id:\.self) { choice in
                    choiceButton(choice)
                }
            }
            VStack(alignment:.leading,spacing:12) {
                local(setup.destination)
                if !setup.checking {
                    DisclosureGroup("Also work from " + setup.destination.detail, isExpanded:$advanced) {
                        external(setup.destination.client)
                    }
                }
                if let message = setup.error {
                    Text(message).foregroundStyle(.orange).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                    if setup.code.isEmpty {
                        Button("Start a new check") { setup.select(setup.destination) }
                    }
                }
            }.padding(20).frame(maxWidth:.infinity,alignment:.leading)
                .background(.white.opacity(0.05),in:RoundedRectangle(cornerRadius:16))
            HStack {
                Text("Your agent can read and edit designs. Provider limits and charges apply.")
                    .font(.callout).foregroundStyle(.secondary)
                Spacer()
                if let dismiss { Button("Done",action:dismiss).keyboardShortcut(.cancelAction) }
            }
        }.frame(width:700).padding(22)
            .frame(maxWidth:.infinity,maxHeight:.infinity)
            .background(RadialGradient(colors:[accent.opacity(0.065),.clear],center:.top,startRadius:0,endRadius:570))
            .background(OutpacePalette.surface)
            .onAppear { setup.select(initial ?? .codex) }
            .onDisappear { setup.cancel() }
            .onReceive(Timer.publish(every:0.55,on:.main,in:.common).autoconnect()) { _ in
                if let client = setup.finishIfVerified() { connected(client) }
            }
    }

    private func choiceButton(_ choice:ChatDestination) -> some View {
        let selected = choice == setup.destination
        return Button {
            advanced = false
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
        }.buttonStyle(.plain).disabled(setup.checking).accessibilityIdentifier("setup-" + choice.rawValue)
            .accessibilityValue(selected ? "Selected" : "")
    }

    @ViewBuilder private func local(_ choice: ChatDestination) -> some View {
        Text("Chat in Outpace with " + choice.title).font(.title3.bold())
        Text(choice == .codex
            ? "Sign in with ChatGPT in Codex on this Mac. We’ll check the sign-in without sending a message."
            : "Sign in to " + choice.detail + " on this Mac. We’ll send a short connection test using its account. No design is shared.")
            .fixedSize(horizontal:false,vertical:true)
        HStack(spacing:14) {
            Button(setup.checking ? "Checking…" : "Check connection and start") {
                advanced = false
                Task { await setup.checkNative() }
            }.buttonStyle(.borderedProminent).controlSize(.large).tint(accent)
                .disabled(setup.checking).accessibilityIdentifier("check-provider")
            if setup.checking { ProgressView().controlSize(.small) }
            Link("Get " + choice.detail + " ↗",destination:choice.client.instructionsURL)
            if setup.error != nil {
                Button("Locate " + choice.program + "…") { setup.locate() }
            }
            if setup.error != nil && choice == .codex {
                Button("Copy login command") { copy("codex login","Login command copied") }
            }
        }
        if choice != .codex {
            Text("If you use API billing, configure it in " + choice.detail + ". Keep keys out of chat.")
                .font(.callout).foregroundStyle(.secondary)
        }
        if !setup.copied.isEmpty { Text(setup.copied).foregroundStyle(accent).font(.callout) }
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
