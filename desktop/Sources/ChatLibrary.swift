import Foundation

struct CADProjectKey: Hashable {
    let project: String
    let branch: String

    init(project: String, branch: String = "main") {
        self.project = project
        self.branch = branch
    }
}

struct CADChatProject: Identifiable, Equatable {
    let id: CADProjectKey
    let title: String
    let revision: String?
    let link: DesignLink?
    let threads: ProjectThreads

    init(_ history: CADChatHistory) {
        id = history.key
        title = history.projectName
        threads = ProjectThreads(history)
        revision = history.revision
        link = history.designLink
    }
}

struct CADChatLibrary {
    private let directory: URL

    init(workspace: URL) {
        directory = workspace.appendingPathComponent("desktop", isDirectory: true)
    }

    private var activeFile: URL { directory.appendingPathComponent("chat-history.json") }
    private var conversations: URL { directory.appendingPathComponent("conversations", isDirectory: true) }

    var active: CADChatHistory? { load(activeFile) }

    func history(_ key: CADProjectKey) -> CADChatHistory? {
        guard let file = file(for: key), let saved = load(file), saved.key == key else { return nil }
        return saved
    }

    var projects: [CADChatProject] {
        let fm = FileManager.default
        let folders = (try? fm.contentsOfDirectory(at: conversations, includingPropertiesForKeys: nil,
                                                  options: .skipsHiddenFiles)) ?? []
        return folders.flatMap { folder -> [CADChatProject] in
            let files = (try? fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil,
                                                     options: .skipsHiddenFiles)) ?? []
            return files.compactMap { url in
                guard url.pathExtension == "json" else { return nil }
                let key = CADProjectKey(project: folder.lastPathComponent,
                                        branch: url.deletingPathExtension().lastPathComponent)
                return history(key).map(CADChatProject.init)
            }
        }
    }

    func save(_ history: CADChatHistory, activate: Bool = true) throws {
        guard let file = file(for: history.key) else { throw CocoaError(.fileWriteInvalidFileName) }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(),
                                                withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        let bytes = try JSONEncoder().encode(history)
        try bytes.write(to: file, options: .atomic)
        // Preserve the active snapshot so older McCAD versions can still open this conversation.
        if activate { try bytes.write(to: activeFile, options: .atomic) }
    }

    private func file(for key: CADProjectKey) -> URL? {
        guard [key.project, key.branch].allSatisfy({
            $0.range(of: "^[a-z][a-z0-9_-]{0,47}$", options: .regularExpression) != nil
        }) else { return nil }
        return conversations.appendingPathComponent(key.project, isDirectory: true)
            .appendingPathComponent(key.branch + ".json")
    }

    private func load(_ file: URL) -> CADChatHistory? {
        guard let data = try? Data(contentsOf: file) else { return nil }
        return try? JSONDecoder().decode(CADChatHistory.self, from: data)
    }
}
