import AppKit
import Combine
import Foundation
import SQLite3

struct WorkflowFile: Decodable, Identifiable {
    let id: String
    let filename: String
    let bytes: Int
    let media_type: String
    let text: String?
    let truncated: Bool
    let `extension`: String

    var localFile: URL {
        AppPaths.workspace.appendingPathComponent("workflow-files")
            .appendingPathComponent(id + `extension`)
    }

    var description: String {
        if media_type.hasPrefix("image/") { return "Picture" }
        if text?.isEmpty != false { return "No text found. Add a picture of a scanned page." }
        if truncated { return "Text extracted · only the first 8,000 characters are supplied" }
        return "Text extracted"
    }
}

struct WorkflowRequirement: Decodable {
    let statement: String
    let acceptance: String
    let source: String
}

struct WorkflowManufacture: Decodable {
    let part: String
    let material: String
    let process: String
    let operations: [String]
    let inspection: String
}

struct WorkflowFailure: Decodable {
    let mode: String
    let effect: String
    let mitigation: String
    let validation: String
    let consequence: String
}

struct WorkflowConcept: Decodable, Identifiable {
    let id: String
    let name: String
    let approach: String
    let load_path: String
    let benefits: [String]
    let tradeoffs: [String]
    let manufacturing: [WorkflowManufacture]
    let failures: [WorkflowFailure]
    let release_blockers: [String]
}

struct WorkflowReviewData: Decodable {
    let summary: String
    let requirements: [WorkflowRequirement]
    let concepts: [WorkflowConcept]
    let questions: [String]
}

struct WorkflowCAD: Decodable {
    let run: String
    let revision: String
    let solids: Int?
    let interference_count: Int?
    let brief_checks: CADChatOption.BriefReview?
    let review_version: Int?
}

struct WorkflowActivityRow: Decodable, Identifiable {
    let id: String
    let text: String
    let kind: String
    let section: String?
    let run: String?

    var destination: WorkflowTab? { section.flatMap(WorkflowTab.init(panel:)) }
}

struct WorkflowDocument: Decodable {
    var version = 0
    var brief_version = 0
    var notes = ""
    var attachments: [WorkflowFile] = []
    var review: WorkflowReviewData?
    var review_brief_version: Int?
    var review_version: Int?
    var evidence: [String: WorkflowCAD] = [:]
    var decision: CADDesignQuestion?
    var activity: [WorkflowActivityRow]?

    var reviewNeedsUpdate: Bool { review != nil && review_brief_version != brief_version }
}

@MainActor
final class WorkflowState: ObservableObject {
    @Published private(set) var document = WorkflowDocument()
    @Published private(set) var busy = false
    @Published var notes = ""
    @Published var error: String?

    private var key: CADProjectKey?
    private var drafts: [CADProjectKey: String] = [:]
    private var lastData: Data?
    private var expectedNotesVersion = 0
    private var draftVersions: [CADProjectKey: Int] = [:]

    var unsaved: Bool { notes != document.notes }
    var canAnalyze: Bool {
        !busy && !unsaved && (!document.notes.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !document.attachments.isEmpty)
    }

    func open(_ project: CADProjectKey) {
        if key == project { refresh(); return }
        if let key {
            drafts[key] = unsaved ? notes : nil
            draftVersions[key] = unsaved ? expectedNotesVersion : nil
        }
        key = project
        lastData = nil
        document = WorkflowDocument()
        notes = drafts[project] ?? ""
        expectedNotesVersion = draftVersions[project] ?? 0
        error = nil
        refresh(restoreDraft: true)
    }

    func refresh(restoreDraft: Bool = false) {
        guard let key, let data = Self.read(key), data != lastData,
              let update = try? JSONDecoder().decode(WorkflowDocument.self, from: data) else { return }
        let keepNotes = restoreDraft ? drafts[key] != nil : unsaved
        if !keepNotes || (!restoreDraft && document.notes == update.notes) {
            expectedNotesVersion = update.version
        }
        lastData = data
        document = update
        if !keepNotes { notes = update.notes }
    }

    func save() {
        guard notes.count <= 16_000, unsaved else { return }
        run(action: "notes", values: ["notes": notes, "expected_version": expectedNotesVersion])
    }

    func reloadNotes() {
        notes = document.notes
        expectedNotesVersion = document.version
        error = nil
    }

    func attach(_ url: URL, temporary: Bool = false) {
        run(action: "attach", values: ["filename": url.lastPathComponent], url: url, temporary: temporary)
    }

    func detach(_ file: WorkflowFile) {
        run(action: "remove", values: ["id": file.id])
    }

    func pastePicture() {
        guard !busy else { return }
        let pasteboard = NSPasteboard.general
        guard let data = pasteboard.data(forType: .png) ?? pasteboard.data(forType: .tiff),
              let image = NSBitmapImageRep(data: data),
              let png = image.representation(using: .png, properties: [:]) else {
            error = "Copy a picture before choosing Paste Picture."
            return
        }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let file = folder.appendingPathComponent("Pasted Picture.png")
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try png.write(to: file, options: .atomic)
            attach(file, temporary: true)
        } catch { self.error = error.localizedDescription }
    }

    private func run(action: String, values: JSONObject, url: URL? = nil, temporary: Bool = false) {
        guard !busy, let key, let executable = Bundle.main.executableURL else { return }
        guard let request = try? JSONSerialization.data(withJSONObject: values.merging(
            ["action": action, "project": key.project, "branch": key.branch], uniquingKeysWith: { _, value in value }
        )) else { return }
        busy = true
        error = nil
        let savedNotes = action == "notes" ? notes : nil
        Task {
            do {
                let data = try await Task.detached {
                    let accessed = url?.startAccessingSecurityScopedResource() ?? false
                    defer {
                        if accessed { url?.stopAccessingSecurityScopedResource() }
                        if temporary, let url { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
                    }
                    let child = Process()
                    let input = Pipe()
                    let output = Pipe()
                    child.executableURL = executable
                    child.arguments = ["--workflow"] + (url.map { [$0.path] } ?? [])
                    child.standardInput = input
                    child.standardOutput = output
                    child.standardError = FileHandle.nullDevice
                    try child.run()
                    try input.fileHandleForWriting.write(contentsOf: request)
                    try input.fileHandleForWriting.close()
                    let data = output.fileHandleForReading.readDataToEndOfFile()
                    child.waitUntilExit()
                    if let failure = (try? JSONSerialization.jsonObject(with: data) as? JSONObject)?["error"] as? String {
                        throw ReviewError.invalid(failure)
                    }
                    guard child.terminationStatus == 0 else {
                        throw ReviewError.invalid("The project workflow command failed.")
                    }
                    return data
                }.value
                let update = try JSONDecoder().decode(WorkflowDocument.self, from: data)
                if self.key == key {
                    let editedDuringSave = savedNotes != nil && notes != savedNotes
                    let keepNotes = editedDuringSave || (savedNotes == nil && unsaved)
                    if !keepNotes || savedNotes != nil || document.notes == update.notes {
                        expectedNotesVersion = update.version
                    }
                    document = update
                    if !keepNotes { notes = update.notes }
                    drafts[key] = nil
                    draftVersions[key] = nil
                } else if drafts[key] == savedNotes && savedNotes != nil {
                    drafts[key] = nil
                    draftVersions[key] = nil
                }
            } catch {
                if self.key == key { self.error = error.localizedDescription }
            }
            busy = false
        }
    }

    private static func read(_ key: CADProjectKey) -> Data? {
        let file = AppPaths.workspace.appendingPathComponent("workflows.sqlite")
        guard FileManager.default.fileExists(atPath: file.path) else { return nil }
        var db: OpaquePointer?
        let code = sqlite3_open_v2(file.path, &db, SQLITE_OPEN_READONLY, nil)
        defer { sqlite3_close(db) }
        guard code == SQLITE_OK else { return nil }
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(db, "SELECT body FROM workflow WHERE project=? AND branch=?",
                                 -1, &statement, nil) == SQLITE_OK else { return nil }
        defer { sqlite3_finalize(statement) }
        let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
        sqlite3_bind_text(statement, 1, key.project, -1, transient)
        sqlite3_bind_text(statement, 2, key.branch, -1, transient)
        guard sqlite3_step(statement) == SQLITE_ROW, let pointer = sqlite3_column_text(statement, 0) else { return nil }
        return Data(bytes: pointer, count: Int(sqlite3_column_bytes(statement, 0)))
    }
}
