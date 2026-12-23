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

    var registration: String {
        """
        Connect this Mac’s installed Outpace app to \(name) as a local stdio MCP server for my user account. Check the existing outpace and mccad entries first. Reuse a matching connection. If there is a conflict, stop and show me. Otherwise show me this command and run it with my approval. Preserve other settings, sign-in and tool approvals.
        \(command)
        """
    }


}
