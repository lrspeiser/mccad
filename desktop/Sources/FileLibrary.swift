import CryptoKit
import Foundation

// Moving to Trash edits only the index. The purge checks ownership because one STEP import, revision or
// attachment may be used by several projects. Include the STEP storage location
// in the identity so changing Studio folders can't hide an unrelated board.
struct LibraryEntry: Identifiable, Codable, Equatable {
    enum Kind: String, Codable { case design, step, review }
    let id: String
    let kind: Kind
    let title: String
    let detail: String

    static func design(_ key: CADProjectKey) -> String { "design/\(key.project)/\(key.branch)" }
    static func board(_ key: CADProjectKey) -> String { "step/" + key.project }
    static func review(_ run: String) -> String { "review/" + run }
}

struct FileTrash: Codable, Equatable {
    private(set) var entries: [LibraryEntry] = []
    // A standalone review normally only appears while open. Keep a restored
    // review accessible after leaving the Trash panel.
    private(set) var restoredReviews: [String] = []
    static var file: URL { AppPaths.workspace.appendingPathComponent("desktop/file-trash.json") }
    static func read() throws -> Self {
        guard FileManager.default.fileExists(atPath: file.path) else { return Self() }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: file))
    }

    func applying(_ operation: String, selection: [LibraryEntry]) throws -> Self {
        guard !selection.isEmpty else { throw ReviewError.invalid("There are no matching files.") }
        // Reject stale windows and leave unreadable metadata untouched.
        guard try Self.read() == self else { throw ReviewError.invalid("Files changed. Reopen Outpace to refresh Trash.") }
        let ids = Set(selection.map(\.id))
        var copy = self
        switch operation {
        case "delete", "start_fresh":
            copy.entries.removeAll { ids.contains($0.id) }
            copy.entries.insert(contentsOf: selection, at: 0)
            copy.restoredReviews.removeAll { ids.contains($0) }
        case "restore", "restore_all":
            copy.entries.removeAll { ids.contains($0.id) }
            copy.restoredReviews += selection.filter { $0.kind == .review }.map(\.id)
        default: throw ReviewError.invalid("Unknown Files operation.")
        }
        try AppPaths.ensureWorkspace()
        try JSONEncoder().encode(copy).write(to: Self.file, options: .atomic)
        return copy
    }
}

struct FileSnapshot: Codable, Equatable {
    let files: [LibraryEntry]
    let trash: [LibraryEntry]
    let active: String
    let ready: Bool

    var version: String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        let bytes = (try? encoder.encode(self)) ?? Data()
        return SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
    }

    func publish() throws {
        try AppPaths.ensureWorkspace()
        let file = AppPaths.workspace.appendingPathComponent("desktop/files.json")
        struct Snapshot: Encodable {
            let version: String
            let library: FileSnapshot
        }
        try JSONEncoder().encode(Snapshot(version: version, library: self)).write(to: file, options: .atomic)
    }
}

struct TrashRemoval: Identifiable {
    let id = UUID()
    let entries: [LibraryEntry]
    let resolve: (Bool) -> Void

    static func receipt(_ command: String?, status: String, error: String? = nil) throws {
        guard let command else { return }
        var body: JSONObject = ["action": "library", "id": command, "status": status]
        if let error { body["error"] = error }
        let url = AppPaths.workspace.appendingPathComponent("desktop/commands/" + command + ".receipt")
        try JSONSerialization.data(withJSONObject: body).write(to: url, options: .atomic)
    }
}
