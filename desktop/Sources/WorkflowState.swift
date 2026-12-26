import AppKit
import Combine
import Foundation
import SQLite3
import CryptoKit

struct WorkflowFile: Decodable, Identifiable {
    let id: String
    let filename: String
    let bytes: Int
    let media_type: String
    let text: String?
    let truncated: Bool
    let pages: Int?
    let no_text_pages: [Int]?
    let blank_pages: [Int]?
    let ocr_pages: [Int]?
    let `extension`: String

    var localFile: URL {
        AppPaths.workspace.appendingPathComponent("workflow-files")
            .appendingPathComponent(id + `extension`)
    }

    var description: String {
        if media_type.hasPrefix("image/") { return "Picture" }
        if text?.isEmpty != false { return "No text found. Add a picture of a scanned page." }
        if let pages {
            let missing = (no_text_pages ?? []).filter { !(blank_pages ?? []).contains($0) }
            let ocr = ocr_pages?.count ?? 0
            let blanks = blank_pages?.count ?? 0
            return "\(pages - missing.count - blanks) of \(pages) pages searchable in Chat"
                + (ocr > 0 ? " · OCR on \(ocr) pages, verify measurements" : "")
                + (blanks > 0 ? " · \(blanks) blank" : "")
                + (missing.isEmpty ? "" : " · No text on pages " + missing.prefix(10).map { String($0) }.joined(separator: ", ") + (missing.count > 10 ? "…" : ""))
        }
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
    struct Diagram: Decodable {
        let constraint, action, test, principle: String
        var view: UseScene? = nil
    }
    var diagram: Diagram? = nil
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
    var client: String? = nil
    let id: String
    let text: String
    let kind: String
    let section: String?
    let run: String?
    var recorded_at: Double? = nil

    var panel: String? = nil
    var work: WorkResult? = nil
    var revision: String? = nil
    var origin: String? = nil
    var layout: PlateLayout? = nil
    var manufacturing: ManufacturingReceipt? = nil
    var topic: WorkspacePanel {
        if let panel { return .topic(panel) }
        return WorkspacePanel.threads.first { $0.workflow != nil && $0.workflow == destination } ?? .design
    }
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

enum DesktopWorkflowCommand {
    static func run(_ request: JSONObject, file: URL? = nil, temporary: Bool = false) async throws -> Data {
        guard let executable = Bundle.main.executableURL else {
            throw ReviewError.invalid("The Outpace workflow is unavailable.")
        }
        let payload = try JSONSerialization.data(withJSONObject: request)
        return try await Task.detached {
            let accessed = file?.startAccessingSecurityScopedResource() ?? false
            defer {
                if accessed { file?.stopAccessingSecurityScopedResource() }
                if temporary, let file {
                    try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
                }
            }
            let child = Process()
            let input = Pipe()
            let output = Pipe()
            child.executableURL = executable
            if ["drawing_step","empty_trash"].contains(request["action"] as? String ?? "") {
                var env = ProcessInfo.processInfo.environment
                env["MCCAD_STUDIO_DIR"] = await DesignStudio.Bridge.storageLocation.path
                child.environment = env
            }
            child.arguments = ["--workflow"] + (file.map { [$0.path] } ?? [])
            child.standardInput = input
            child.standardOutput = output
            child.standardError = FileHandle.nullDevice
            try child.run()
            try input.fileHandleForWriting.write(contentsOf: payload)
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
    }
}

@MainActor
final class WorkflowState: ObservableObject {
    @Published private(set) var document = WorkflowDocument()
    @Published private(set) var busy = false
    @Published private(set) var uploadProgress: Double?
    private var uploadTask:Task<Void,Never>?
    func cancelReference() { uploadTask?.cancel() }
    @Published var pictureDraft: PictureDraft?
    @Published var error: String?

    private(set) var key: CADProjectKey?
    private var lastData: Data?
    @Published private(set) var externalResults: [WorkflowActivityRow] = []
    private var resultStamp: Date?
    private func refreshResults(_ key: CADProjectKey) {
        let hash = SHA256.hash(data:Data((key.project + "/" + key.branch).utf8))
            .map { String(format:"%02x",$0) }.joined()
        let folder = AppPaths.workspace.appendingPathComponent("desktop/panel-activity/" + hash + ".results")
        let stamp = try? folder.resourceValues(forKeys:[.contentModificationDateKey]).contentModificationDate
        guard stamp != resultStamp else { return }
        let files = (try? FileManager.default.contentsOfDirectory(at:folder,includingPropertiesForKeys:nil)) ?? []
        let known = Dictionary(externalResults.map { ($0.id,$0) },uniquingKeysWith:{ first,_ in first })
        externalResults = files.compactMap { file -> WorkflowActivityRow? in
            guard file.pathExtension == "json" else { return nil }
            let id = "mcp-" + file.deletingPathExtension().lastPathComponent
            if let existing = known[id] { return existing }
            guard let data = try? Data(contentsOf:file), data.count < 512_000,
                  let event = try? JSONDecoder().decode(WorkflowActivityRow.self,from:data),
                  event.id == id, event.kind == "update",event.work != nil else { return nil }
            return event
        }.sorted { ($0.recorded_at ?? 0) < ($1.recorded_at ?? 0) }
        resultStamp = stamp
    }

    func open(_ project: CADProjectKey) {
        if key != project {
            key = project
            lastData = nil
            resultStamp = nil
            externalResults = []
            document = WorkflowDocument()
            pictureDraft = nil
            error = nil
        }
        refresh()
    }

    func refresh() {
        guard let key else { return }
        refreshResults(key)
        guard let data = Self.read(key), data != lastData,
              let update = try? JSONDecoder().decode(WorkflowDocument.self, from: data)
        else { return }
        lastData = data
        document = update
    }

    func attach(_ url: URL, temporary: Bool = false) {
        guard !busy, let key else { return }
        busy = true
        error = nil
        uploadTask = Task {
            defer { busy = false; uploadProgress = nil; uploadTask = nil }
            do {
                let accessed = url.startAccessingSecurityScopedResource()
                defer { if accessed { url.stopAccessingSecurityScopedResource() } }
                if !temporary, let size = try url.resourceValues(forKeys:[.fileSizeKey]).fileSize, size > 8*1024*1024 {
                    guard size <= DocumentOCR.maxReferenceBytes else { throw ReviewError.invalid("Choose a reference up to 64 MiB.") }
                    uploadProgress = 0
                    let bytes = try await Task.detached { try Data(contentsOf:url) }.value
                    try Task.checkCancellation()
                    _ = try await GoalMCP().attachReference(project:key.project,branch:key.branch,name:url.lastPathComponent,bytes:bytes) { [weak self] progress in
                        Task { @MainActor [weak self] in if self?.busy == true { self?.uploadProgress = progress } }
                    }
                } else {
                    _ = try await DesktopWorkflowCommand.run(
                        ["action": "attach", "project": key.project, "branch": key.branch,
                         "filename": url.lastPathComponent],
                        file: url, temporary: temporary
                    )
                }
                if self.key == key { refresh() }
            } catch is CancellationError {
                if self.key == key { self.error = "Upload paused. Choose the same file to resume." }
            } catch {
                if self.key == key { self.error = error.localizedDescription }
            }
        }
    }

    func pastePicture() {
        guard !busy else { return }
        let pasteboard = NSPasteboard.general
        guard let data = pasteboard.data(forType: .png) ?? pasteboard.data(forType: .tiff),
              let image = NSBitmapImageRep(data: data),
              let png = image.representation(using: .png, properties: [:]) else {
            error = "Copy a picture before choosing Paste picture."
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

    nonisolated static func currentDocument(_ key: CADProjectKey) -> WorkflowDocument? {
        guard let data=read(key) else { return nil }
        return try? JSONDecoder().decode(WorkflowDocument.self, from:data)
    }

    nonisolated static func briefVersion(_ key: CADProjectKey) -> Int? {
        guard let data = read(key) else { return nil }
        return (try? JSONDecoder().decode(WorkflowDocument.self, from:data))?.brief_version
    }

    private nonisolated static func read(_ key: CADProjectKey) -> Data? {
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
