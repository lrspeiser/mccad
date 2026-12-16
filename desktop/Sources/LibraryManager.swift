import SwiftUI

struct LibraryManager: View {
    private struct Pack: Decodable, Identifiable {
        let id, name: String
        let download_bytes, installed_bytes: Int64
        let cached: Bool
    }
    private struct Response: Decodable { let components: [Pack] }
    @Environment(\.dismiss) private var dismiss
    @State private var items: [Pack]?
    @State private var installing: String?
    @State private var error: String?

    static var status: String? {
        let fm = FileManager.default
        let folder = ProcessInfo.processInfo.environment["OUTPACE_COMPONENT_CACHE"].map { URL(fileURLWithPath: $0) }
            ?? fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/McCAD/Components")
        let entries = (try? fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        struct Progress: Decodable { let label: String; let size: Int; let started: Double }
        for item in entries where item.lastPathComponent.hasPrefix(".install-") {
            guard let data = try? Data(contentsOf: item.appendingPathComponent("progress.json")),
                  let progress = try? JSONDecoder().decode(Progress.self, from: data),
                  Date().timeIntervalSince1970 - progress.started < 900 else { continue }
            let archive = item.appendingPathComponent("download.zip")
            let bytes = (try? archive.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            if bytes >= progress.size { return "Verifying " + progress.label }
            return "Downloading \(progress.label) · \(100 * bytes / max(1, progress.size))%"
        }
        return nil
    }

    private func load(_ key: String? = nil) async {
        installing = key
        error = nil
        defer { installing = nil }
        var input: JSONObject = ["action": "libraries"]
        if let key { input["install"] = key }
        do {
            let data = try await DesktopWorkflowCommand.run(input)
            items = try JSONDecoder().decode(Response.self, from: data).components
        } catch { self.error = error.localizedDescription }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Engineering libraries").font(.title2.bold())
            Text("Outpace downloads each library from GitHub the first time you need it. Download ahead of time to work offline. Libraries are shared across projects.")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if let items {
                if items.isEmpty { Text("This build uses its existing local environment.") }
                ForEach(items) { item in
                    Divider()
                    HStack {
                        VStack(alignment: .leading) {
                            Text(item.name).font(.headline)
                            Text(ByteCountFormatter.string(fromByteCount: item.download_bytes, countStyle: .file)
                                + " download · " + ByteCountFormatter.string(fromByteCount: item.installed_bytes, countStyle: .file)
                                + " on disk").font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if installing == item.id {
                            TimelineView(.periodic(from: .now, by: 1)) { _ in
                                Text(Self.status ?? "Checking…").font(.caption)
                            }
                            ProgressView().controlSize(.small)
                        } else if item.cached {
                            Label("On this Mac", systemImage: "checkmark.circle.fill").foregroundStyle(.teal)
                        } else {
                            Button("Download") { Task { await load(item.id) } }.disabled(installing != nil)
                        }
                    }
                }
            } else if error == nil { ProgressView().controlSize(.small) }
            if let error { Text(error).foregroundStyle(.red).textSelection(.enabled) }
            HStack {
                if error != nil { Button("Refresh") { Task { await load() } } }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
        }.padding(24).frame(width: 520).task { await load() }
    }
}

struct EmptyTrashConfirmation: View {
    let removal: TrashRemoval
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Permanently empty Outpace Trash?", systemImage: "trash.fill").font(.title2.bold())
            Text("This removes local CAD, project tabs, chats, history and unshared attachments for these \(removal.entries.count) entries. This cannot be undone.")
                .fixedSize(horizontal: false, vertical: true)
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(removal.entries) { item in
                        HStack {
                            Text(item.title).lineLimit(1)
                            Spacer()
                            Text(item.detail).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }.frame(height: min(180, CGFloat(removal.entries.count) * 27))
            Text("Original files outside Outpace, shared sources, libraries and settings stay on this Mac.")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Spacer()
                Button("Cancel") { removal.resolve(false) }.keyboardShortcut(.cancelAction)
                Button("Empty Trash", role: .destructive) { removal.resolve(true) }
                    .buttonStyle(.borderedProminent).tint(.red)
            }
        }.padding(24).frame(width: 490).interactiveDismissDisabled()
    }
}
