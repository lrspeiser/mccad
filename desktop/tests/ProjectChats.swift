import Foundation

@main
enum ProjectChatsCheck {
    static func main() throws {
        let workspace = FileManager.default.temporaryDirectory
            .appendingPathComponent("mccad-project-chats-" + UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: workspace) }
        let desktop = workspace.appendingPathComponent("desktop", isDirectory: true)
        try FileManager.default.createDirectory(at: desktop, withIntermediateDirectories: true)
        let question = CADDesignQuestion(prompt: "How wide?", suggestion: "80 mm", alternatives: ["60 mm"])
        let legacy = CADChatHistory(
            project: "wallplate", title: "Wallplate", isDraft: true,
            messages: [CADChatMessage(role: "user", text: "Design a wallplate")],
            questions: [question], brief: "Match the existing wall box."
        )
        try JSONEncoder().encode(legacy).write(to: desktop.appendingPathComponent("chat-history.json"))
        let library = CADChatLibrary(workspace: workspace)
        let chat = CADChatState(workspace: workspace)
        precondition(chat.projects.map(\.id) == [legacy.key])
        precondition(library.history(legacy.key)?.messages.first?.text == "Design a wallplate")
        chat.draft = "A pending answer"

        chat.newChat()
        let new = chat.history.key
        precondition(new != legacy.key && chat.history.displayName == "New Design")
        precondition(chat.history.messages.isEmpty && chat.draft.isEmpty)
        precondition(Set(chat.projects.map(\.id)) == [new, legacy.key])
        chat.updateBrief("A different part.")
        chat.draft = "An unsent second request"

        chat.openProject(legacy.key)
        precondition(chat.history.brief == "Match the existing wall box.")
        precondition(chat.history.questions?.first?.prompt == "How wide?")
        precondition(chat.draft == "A pending answer")

        chat.openProject(new)
        precondition(chat.history.brief == "A different part.")
        precondition(chat.history.messages.isEmpty)
        precondition(chat.draft == "An unsent second request")

        let branch = CADProjectKey(project: legacy.project, branch: "alternate")
        chat.openProject(branch, revision: String(repeating: "a", count: 64), title: "Alternative wallplate")
        precondition(chat.history.messages.isEmpty)
        chat.updateBrief("An independent branch.")

        let reopened = CADChatState(workspace: workspace)
        precondition(reopened.history.key == branch)
        precondition(reopened.history.brief == "An independent branch.")
        precondition(Set(reopened.projects.map(\.id)) == [new, legacy.key, branch])
        reopened.openProject(legacy.key)
        precondition(reopened.history.messages.first?.text == "Design a wallplate")
        precondition(reopened.history.brief == "Match the existing wall box.")
        precondition(reopened.draft == "A pending answer")
        print("Project chats: legacy migration, separate drafts and branches, switch, and relaunch passed.")
    }
}
