import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// A separate, user-selected solid. No access to Apply, project history, or reference geometry.
struct OpeningReview: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    struct Review: Decodable {
        let before: GoalReview
        let alternative: Alternative?
    }

    struct Alternative: Decodable {
        struct Measure: Decodable, Identifiable {
            let id: String
            let depth_mm, center_material_mm: Double
        }
        let measurements: [Measure]
        let valid: Bool
    }

    let current: ReviewItem?
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var directory: URL?
    @State private var review: Review?
    @State private var selected: Set<String> = []
    @State private var target = 1.0
    @State private var busy = false
    @State private var error = ""
    @State private var result: URL?

    static func run(_ folder: URL, _ destination: URL, ids: [String], wall: Double) async throws -> Review {
        guard let executable = Bundle.main.executableURL else { throw ReviewError.invalid("Missing Outpace engine.") }
        return try await Task.detached {
            let child = Process()
            child.executableURL = executable
            child.arguments = ["--goal-preview", folder.appendingPathComponent("source.step").path, destination.path] +
                (ids.isEmpty ? [] : ["--message", "Keep the selected openings isolated from the larger bore. Preserve the entrances.", "--wall", String(wall), "--isolate"] + ids)
            child.standardOutput = FileHandle.nullDevice
            child.standardError = FileHandle.nullDevice
            try child.run()
            child.waitUntilExit()
            guard child.terminationStatus == 0 else {
                throw ReviewError.invalid(ids.isEmpty ? "Could not review this STEP. Choose a valid single solid." :
                    "Could not verify the alternative. Check the wall target and select centered holes perpendicular to the bore.")
            }
            return try JSONDecoder().decode(Review.self, from: Data(contentsOf: destination.appendingPathComponent("option.json")))
        }.value
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = ["step","stp"].compactMap { UTType(filenameExtension:$0) }
        guard panel.runModal() == .OK, let url = panel.url else { return }
        load(url, item: nil)
    }

    private func load(_ input: URL, item: ReviewItem?) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        busy = true
        error = ""
        Task {
            defer { busy = false }
            do {
                try await Task.detached {
                    let grant = input.startAccessingSecurityScopedResource()
                    defer { if grant { input.stopAccessingSecurityScopedResource() } }
                    try FileManager.default.createDirectory(at:folder, withIntermediateDirectories:false, attributes:[.posixPermissions:0o700])
                    let bytes = try item?.checkedFile(input) ?? Data(contentsOf:input)
                    try bytes.write(to:folder.appendingPathComponent("source.step"), options:.withoutOverwriting)
                }.value
                let receipt = try await Self.run(folder,folder.appendingPathComponent("review"),ids:[],wall:target)
                if let old = directory { try? FileManager.default.removeItem(at:old) }
                directory = folder
                title = item?.title ?? input.lastPathComponent
                review = receipt
                result = nil
                selected = []
            } catch {
                try? FileManager.default.removeItem(at:folder)
                self.error = error.localizedDescription
            }
        }
    }

    private func preview() {
        guard let folder = directory, !selected.isEmpty else { return }
        let destination = folder.appendingPathComponent(UUID().uuidString)
        error = ""
        busy = true
        result = nil
        Task {
            defer { busy = false }
            do {
                let receipt = try await Self.run(folder,destination,ids:selected.sorted(),wall:target)
                guard receipt.alternative?.valid == true else { throw ReviewError.invalid("Unverified solid.") }
                review = receipt
                result = destination
            } catch { self.error = error.localizedDescription }
        }
    }

    private func export(_ url: URL) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Save review here"
        guard panel.runModal() == .OK, let parent = panel.url else {return}
        let grant = parent.startAccessingSecurityScopedResource()
        defer { if grant { parent.stopAccessingSecurityScopedResource() } }
        do {
            let dest = parent.appendingPathComponent("Outpace review " + String(UUID().uuidString.prefix(6)))
            try FileManager.default.copyItem(at:url,to:dest)
            NSWorkspace.shared.activateFileViewerSelecting([dest.appendingPathComponent("option.step")])
        } catch { self.error = error.localizedDescription }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("Review bore openings").font(.title2.bold())
                Spacer()
                Button("Done"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            Text("Openings can be intentional. Compare the drawing and the part’s function before deciding which paths to isolate. The original stays unchanged.")
            HStack {
                Button("Choose STEP…"){choose()}
                if let item = current, let url = item.step {
                    Button("Check current STEP"){load(url,item:item)}
                }
                Text(title).lineLimit(1).foregroundStyle(.secondary)
            }
            if busy { ProgressView("Checking STEP geometry through MCP…").controlSize(.small) }
            if !error.isEmpty { Text(error).foregroundStyle(.red) }
            if let report = review?.before, let folder = directory {
                ScrollView {
                    VStack(alignment:.leading,spacing:10) {
                        if let im = NSImage(contentsOf:folder.appendingPathComponent("review/review-before.png")) {
                            Image(nsImage:im).resizable().scaledToFit()
                        }
                        Text((report.partial ? "Partial coverage. " : "") + report.scope).font(.caption).foregroundStyle(.secondary)
                        if report.flags.isEmpty { Text("No openings or thin partitions flagged in these samples.") }
                        ForEach(report.flags) { flag in
                            Toggle(isOn: Binding(get:{ selected.contains(flag.id) },set:{ on in
                                if on {selected.insert(flag.id)} else {selected.remove(flag.id)}
                                result = nil
                            })) {
                                Text(flag.title + "  ·  " + flag.entry.map(measures.number).joined(separator:", ") + " " + measures.symbol)
                            }.disabled(flag.kind != "open_into_bore" || report.partial)
                        }
                        if !selected.isEmpty {
                            HStack {
                                Text("Center wall in " + measures.symbol)
                                TextField(measures.symbol,value:Binding(get:{target / measures.scale},set:{target = $0 * measures.scale}),format:.number.precision(.fractionLength(0...5))).frame(width:82)
                                    .onChange(of:target) { _,_ in result = nil }
                                Button("Preview isolation"){preview()}.disabled(!target.isFinite || target <= 0)
                                Spacer()
                            }
                            Text("This makes flat-bottom blind holes. Verify fastener engagement, tolerances and tooling.").font(.caption)
                        }
                        if let result, let alt = review?.alternative {
                            Divider()
                            ForEach(alt.measurements) { row in
                                Text(row.id + " · Depth " + measures.length(row.depth_mm) + " · Measured wall " + measures.length(row.center_material_mm))
                            }
                            Button("Save STEP and measurements…"){export(result)}.buttonStyle(.borderedProminent)
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }
            }
        }.padding(20).frame(width:760).frame(minHeight:210,idealHeight:570,maxHeight:700)
            .disabled(busy).interactiveDismissDisabled(busy)
            .onDisappear { if let folder = directory { try? FileManager.default.removeItem(at:folder) } }
    }
}
