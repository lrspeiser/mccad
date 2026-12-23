import Foundation
import SwiftUI

// Commands are displayed and copied only. Keep sign-in and approvals in the client.
enum AgentConnection: String, CaseIterable {
    case codex, claude, gemini

    var name: String {
        switch self {
        case .codex: "Codex"
        case .claude: "Claude Code"
        case .gemini: "Gemini"
        }
    }

    var signIn: String {
        switch self {
        case .codex: "Open Codex and sign in with ChatGPT. Outpace’s own chat already uses local Codex. Connect below to work from Codex too."
        case .claude: "Open Claude Code and sign in with your Claude account. Use Claude Code for the conversation and Outpace to inspect the design."
        case .gemini: "Sign in to Google Antigravity CLI (agy) with your Google account. Select a Gemini model there and inspect the design in Outpace."
        }
    }

    var instructionsURL: URL {
        switch self {
        case .codex: URL(string: "https://developers.openai.com/codex/cli/")!
        case .claude: URL(string: "https://code.claude.com/docs/en/quickstart")!
        case .gemini: URL(string: "https://antigravity.google/cli")!
        }
    }

    var command: String {
        let prefix: String
        switch self {
        case .codex: prefix = "codex mcp add outpace --"
        case .claude: prefix = "claude mcp add --scope user outpace --"
        case .gemini: prefix = "agy mcp add outpace --"
        }
        func quote(_ value: String) -> String {
            "'" + value.replacingOccurrences(of: "'", with: "'\\''") + "'"
        }
        var parts = [prefix]
        if let path = ProcessInfo.processInfo.environment["MCCAD_OUT"], !path.isEmpty {
            parts += ["/usr/bin/env", quote("MCCAD_OUT=" + AppPaths.workspace.path)]
        }
        parts += [quote(Bundle.main.executableURL!.path), "--mcp"]
        return parts.joined(separator: " ")
    }

    static let check = "Use only the Outpace MCP tool viewer_context with an empty request. Tell me whether the viewer is open. Don’t change anything."

    var prompt: String {
        """
        Connect this Mac’s installed Outpace app to \(name) as a local stdio MCP server for my user account. Check the existing outpace and mccad entries first. Reuse a matching connection. If there is a conflict, stop and show me. Otherwise show me this command and run it with my approval. Preserve other settings, sign-in and tool approvals.
        \(command)
        After connecting, tell me if I need to start a fresh chat. \(Self.check)
        """
    }
}

struct AgentConnectionSheet: View {
    @Environment(\.dismiss) private var dismiss
    @State private var client = AgentConnection.codex
    @State private var copied = ""
    @State private var advanced = false

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            Text("Connect your agent").font(.title2.weight(.semibold))
            Picker("Client", selection: $client) {
                ForEach(AgentConnection.allCases, id: \.self) { Text($0.name).tag($0) }
            }.pickerStyle(.segmented).labelsHidden().onChange(of: client) { _,_ in copied = "" }
            Text(client.signIn).fixedSize(horizontal: false, vertical: true)
            Link("Get \(client == .gemini ? "Antigravity CLI" : client.name) ↗", destination: client.instructionsURL)
            Text("Copy the instructions into your agent, or run this command once in Terminal. Check for an existing Outpace connection first.")
                .fixedSize(horizontal: false, vertical: true)
            Text(client.command).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
                .padding(11).background(.quaternary, in: RoundedRectangle(cornerRadius: 8))
            HStack {
                copy("Copy setup instructions", client.prompt).buttonStyle(.borderedProminent).tint(OutpacePalette.teal)
                copy("Copy command", client.command)
            }
            Divider()
            Text("Start a new chat in \(client.name) and check the connection").font(.headline)
            Text(AgentConnection.check).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            copy("Copy test prompt", AgentConnection.check)
            Text("Your agent can read and edit this Mac’s Outpace projects. Review tool requests. Your provider’s plan, limits and charges apply.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup("Other MCP clients", isExpanded: $advanced) {
                HStack {
                    Text("For clients that accept mcpServers JSON.").font(.callout)
                    Spacer()
                    copy("Copy configuration", AppPaths.agentConfig)
                }.padding(.top, 5)
            }
            HStack {
                if !copied.isEmpty { Text(copied).font(.caption).foregroundStyle(.secondary) }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
        }.padding(24).frame(width: 552)
    }

    private func copy(_ label: String, _ value: String) -> some View {
        Button(label) {
            putOnClipboard(value)
            copied = String(label.dropFirst(5)).capitalized + " copied"
        }
    }
}
