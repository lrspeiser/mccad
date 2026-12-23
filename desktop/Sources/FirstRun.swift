import AppKit
import Foundation
import SwiftUI

enum ChatDestination: String, CaseIterable {
    case native, codex, claude, gemini
    var client: AgentConnection? { AgentConnection(rawValue: rawValue) }
    var title: String { client?.name ?? "Outpace" }
    var detail: String {
        switch self {
        case .native: "ChatGPT via Codex"
        case .codex: "ChatGPT or API"
        case .claude: "Anthropic"
        case .gemini: "Antigravity"
        }
    }
    var symbol: String {
        switch self {
        case .native: "bubble.left.and.text.bubble.right"
        case .codex: "terminal"
        case .claude: "chevron.left.forwardslash.chevron.right"
        case .gemini: "sparkles"
        }
    }
    static var record: URL { AppPaths.workspace.appendingPathComponent("desktop/agent-choice.json") }
    static var saved: Self? {
        guard let value = json(record)["client"] as? String else { return nil }
        return Self(rawValue: value)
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
    @Published private(set) var destination = ChatDestination.native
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
        if value != .native { prepare() }
    }

    func cancel() {
        guard !code.isEmpty else { return }
        if json(request)["code"] as? String == code { try? FileManager.default.removeItem(at: request) }
        try? FileManager.default.removeItem(at: receipt(code))
        code = ""
        checking = false
    }

    private func prepare() {
        cancel()
        error = nil
        let id = String(UUID().uuidString.lowercased().replacingOccurrences(of:"-",with:"").prefix(12))
        expiry = Date().addingTimeInterval(1800)
        do {
            try AppPaths.ensureWorkspace()
            let payload: JSONObject = ["code":id,"client":destination.rawValue,"expires":expiry.timeIntervalSince1970]
            try JSONSerialization.data(withJSONObject: payload).write(to: request, options: .atomic)
            code = id
        } catch {
            self.error = "Could not save setup. Check that Outpace can write to its workspace."
        }
    }

    func checkNative() async {
        guard destination == .native, !checking else { return }
        prepare()
        guard !code.isEmpty else { return }
        let id = code
        checking = true
        do {
            try await GoalMCP().checkSignIn(id)
        } catch {
            guard id == code else { return }
            cancel()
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

    var setupPrompt: String {
        guard let client = destination.client else { return "" }
        return client.registration + "\nOnce the server is available, follow this step. " + testPrompt +
            " Otherwise ask me to start a new chat and paste the connection check there."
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
        VStack(spacing:24) {
            HStack(spacing:10) {
                Image(nsImage:NSApplication.shared.applicationIconImage)
                    .resizable().scaledToFit().frame(width:46,height:46)
                Text("Outpace").font(.system(size:25,weight:.semibold))
            }
            VStack(spacing:9) {
                Text("Where do you want to chat?").font(.system(size:33,weight:.semibold))
                Text("Connect your own account. Outpace will show your designs here.")
                    .font(.system(size:15)).foregroundStyle(.secondary)
            }
            HStack(spacing:10) {
                ForEach(ChatDestination.allCases, id:\.self) { choice in
                    choiceButton(choice)
                }
            }
            VStack(alignment:.leading,spacing:12) {
                if let client = setup.destination.client {
                    external(client)
                } else {
                    native
                }
                if let message = setup.error {
                    Text(message).foregroundStyle(.orange).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                    if let _ = setup.destination.client {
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
        }.frame(width:700).padding(32)
            .frame(maxWidth:.infinity,maxHeight:.infinity)
            .background(RadialGradient(colors:[accent.opacity(0.065),.clear],center:.top,startRadius:0,endRadius:570))
            .background(OutpacePalette.surface)
            .onAppear { if let initial { setup.select(initial) } }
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
        }.buttonStyle(.plain).accessibilityIdentifier("setup-" + choice.rawValue)
            .accessibilityValue(selected ? "Selected" : "")
    }

    private var native: some View {
        Group {
            Text("Use chat inside Outpace").font(.title3.bold())
            Text("Open Codex and sign in with ChatGPT. If you’re already signed in, just check the connection.")
                .fixedSize(horizontal:false,vertical:true)
            HStack(spacing:14) {
                Button(setup.checking ? "Checking…" : "Check connection and start") {
                    Task { await setup.checkNative() }
                }.buttonStyle(.borderedProminent).controlSize(.large).tint(accent)
                    .disabled(setup.checking).accessibilityIdentifier("check-codex")
                if setup.checking { ProgressView().controlSize(.small) }
                Link("Get Codex ↗",destination:AgentConnection.codex.instructionsURL)
                if setup.error != nil {
                    Button("Copy login command") { copy("codex login","Login command copied") }
                }
            }
            Text(setup.copied.isEmpty ? "Using an API key? Select Codex above to chat from your own client." : setup.copied)
                .font(.callout).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private func external(_ client: AgentConnection) -> some View {
        HStack {
            Text("Chat in " + client.name).font(.title3.bold())
            Spacer()
            Link("Get " + (client == .gemini ? "Antigravity CLI" : client.name) + " ↗",destination:client.instructionsURL)
        }
        Text("Sign in there, paste the setup instructions and approve the connection. If asked to restart, paste the connection check in a new chat.")
            .fixedSize(horizontal:false,vertical:true)
        HStack {
            Button("Copy setup instructions") { copy(setup.setupPrompt,"Instructions copied") }
                .buttonStyle(.borderedProminent).controlSize(.large).tint(accent)
                .accessibilityIdentifier("copy-setup")
            Button("Copy connection check") { copy(setup.testPrompt,"Check copied") }
                .controlSize(.large).accessibilityIdentifier("copy-connection-check")
            Spacer()
            Text(setup.copied).font(.caption).foregroundStyle(.secondary)
        }.disabled(setup.code.isEmpty)
        if !setup.code.isEmpty {
            Label("Waiting for " + client.name + " · " + setup.code,systemImage:"clock")
                .font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
        }
        DisclosureGroup("Connect using Terminal",isExpanded:$advanced) {
            HStack {
                Text(client.command).font(.system(.caption,design:.monospaced)).textSelection(.enabled)
                Spacer()
                Button("Copy command") { copy(client.command,"Command copied") }
                Button("Copy JSON") { copy(AppPaths.agentConfig,"Configuration copied") }
            }.padding(.top,6)
        }
    }
    private func copy(_ text:String, _ status:String) {
        putOnClipboard(text)
        setup.copied = status
    }
}
