import AppKit
import SwiftUI
import UniformTypeIdentifiers

enum WorkflowTab: String, CaseIterable, Identifiable {
    case brief = "Brief"
    case concepts = "Options"
    case cad = "Checks"
    case parts = "Parts & cost"
    case release = "Files"

    var id: Self { self }
    init?(panel: String) {
        switch panel {
        case "brief": self = .brief
        case "options": self = .concepts
        case "checks": self = .cad
        case "parts": self = .parts
        case "files": self = .release
        default: return nil
        }
    }

    var icon: String {
        switch self {
        case .brief: "doc.text"
        case .concepts: "square.on.square"
        case .cad: "checkmark.shield"
        case .parts: "shippingbox"
        case .release: "folder"
        }
    }
}

struct WorkflowPane: View {
    let tab: WorkflowTab
    @ObservedObject var workflow: WorkflowState
    let chatBusy: Bool
    let analyze: () -> Void
    let view: (String) -> Void
    let chatBrief: String?
    let parts: ProjectPartsPane
    let files: AnyView
    let vendorFit: VendorFitSummary?
    let highlight: ([String]) -> Void
    @State private var pickingFile = false

    private var concepts: [WorkflowConcept] { workflow.document.review?.concepts ?? [] }
    private let docx = UTType(filenameExtension: "docx") ?? .data

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let error = workflow.error {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.callout).foregroundStyle(.red)
                }
                if workflow.document.reviewNeedsUpdate && tab != .brief {
                    Label("The brief changed. Refresh the structured review before relying on these plans.",
                          systemImage: "arrow.trianglehead.clockwise").font(.caption).foregroundStyle(.orange)
                }
                switch tab {
                case .brief: brief
                case .concepts: conceptList
                case .cad:
                    if let vendorFit { VendorFitPane(fit: vendorFit, highlight: highlight) }
                    if !concepts.isEmpty {
                        cadList
                        DisclosureGroup("Manufacturing plans") { manufacturing }
                        DisclosureGroup("Failure & validation") { failures }
                    } else if vendorFit == nil {
                        Text("Open a result to inspect fit, geometry, or analysis.").foregroundStyle(.secondary)
                    }
                case .parts: parts
                case .release:
                    files
                    if !concepts.isEmpty { release }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
        }
        .textSelection(.enabled)
        .fileImporter(isPresented: $pickingFile, allowedContentTypes: [.plainText, .pdf, .png, .jpeg, docx]) {
            switch $0 {
            case .success(let url): workflow.attach(url)
            case .failure(let error): workflow.error = error.localizedDescription
            }
        }
    }

    private var brief: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Project brief").font(.headline)
            TextEditor(text: $workflow.notes)
                .font(.body)
                .frame(minHeight: 95)
                .scrollContentBackground(.hidden)
                .background(.background, in: RoundedRectangle(cornerRadius: 6))
                .overlay { RoundedRectangle(cornerRadius: 6).strokeBorder(.quaternary) }
                .accessibilityLabel("Project brief notes")
            HStack {
                Button("Save notes") { workflow.save() }
                    .disabled(!workflow.unsaved || workflow.busy || workflow.notes.count > 16_000)
                if workflow.error != nil && workflow.unsaved { Button("Reload notes") { workflow.reloadNotes() } }
                Button("Add file", systemImage: "paperclip") { pickingFile = true }.disabled(workflow.busy)
                Button("Paste picture", systemImage: "photo") { workflow.pastePicture() }.disabled(workflow.busy)
            }.controlSize(.small)
            HStack {
                Spacer()
                Button("Structure brief") { analyze() }
                    .buttonStyle(.borderedProminent)
                    .disabled(!workflow.canAnalyze || chatBusy)
                    .help("Send saved notes, document text, and pictures to ChatGPT via Codex")
            }.controlSize(.small)
            if workflow.unsaved { Text("Unsaved notes").font(.caption).foregroundStyle(.secondary) }
            if workflow.notes.count > 16_000 { Text("Keep notes under 16,000 characters.").font(.caption).foregroundStyle(.red) }
            ForEach(workflow.document.attachments) { file in
                HStack {
                    if file.media_type.hasPrefix("image/"), let picture = NSImage(contentsOf: file.localFile) {
                        Image(nsImage: picture).resizable().scaledToFit().frame(width: 42, height: 34)
                    } else { Image(systemName: "doc.text").frame(width: 42) }
                    VStack(alignment: .leading) {
                        Text(file.filename).font(.callout)
                        Text(file.description).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Open") { NSWorkspace.shared.open(file.localFile) }
                    Button("Detach") { workflow.detach(file) }.disabled(workflow.busy)
                }.controlSize(.small)
            }
            if let chatBrief, workflow.document.review == nil, !chatBrief.isEmpty {
                DisclosureGroup("Working requirements from chat") {
                    Text(chatBrief).font(.callout)
                }
            }
            if let review = workflow.document.review {
                Divider()
                Text("Requirements").font(.headline)
                ForEach(review.requirements.indices, id: \.self) { index in
                    let row = review.requirements[index]
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.statement).font(.callout.weight(.semibold))
                        Text(row.acceptance).font(.callout)
                        Text(row.source).font(.caption).foregroundStyle(.secondary)
                    }
                }
                if !review.questions.isEmpty {
                    Text("Open decisions").font(.headline)
                    lines(review.questions)
                }
            }
        }
    }

    private var conceptList: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let summary = workflow.document.review?.summary { Text(summary).font(.callout) }
            designCards { concept in
                Text(concept.approach)
                detail("Load path", concept.load_path)
                if !concept.benefits.isEmpty { Text("Benefits").font(.subheadline.bold()); lines(concept.benefits) }
                if !concept.tradeoffs.isEmpty { Text("Tradeoffs").font(.subheadline.bold()); lines(concept.tradeoffs) }
                if let cad = workflow.document.evidence[concept.id] {
                    Button("View CAD", systemImage: "cube") { view(cad.run) }.controlSize(.small)
                }
            }
        }
    }

    private var cadList: some View {
        designCards { concept in
            if let model = workflow.document.evidence[concept.id] {
                HStack {
                    Button("View in viewer", systemImage: "cube") { view(model.run) }.controlSize(.small)
                    Text("Revision " + model.revision.prefix(8)).font(.caption).foregroundStyle(.secondary)
                }
                if model.review_version != workflow.document.review_version || workflow.document.reviewNeedsUpdate {
                    Text("This CAD was linked before the latest brief review.").font(.caption).foregroundStyle(.orange)
                }
                if let solids = model.solids { detail("STEP solids", String(solids)) }
                if let count = model.interference_count { detail("Solid overlaps", String(count)) }
                if let checks = model.brief_checks {
                    ForEach(checks.checks.indices, id: \.self) { index in
                        let check = checks.checks[index]
                        Label {
                            Text(check.label + " — " + check.detail)
                        } icon: {
                            Image(systemName: check.status == "passed" ? "checkmark.circle"
                                  : check.status == "failed" ? "xmark.circle" : "clock")
                        }.font(.caption)
                    }
                }
            } else {
                Text("No signed CAD evidence linked yet.").foregroundStyle(.secondary)
            }
        }
    }

    private var manufacturing: some View {
        designCards { concept in
            ForEach(concept.manufacturing.indices, id: \.self) { index in
                let row = concept.manufacturing[index]
                Text(row.part).font(.subheadline.bold())
                Text(row.material + " · " + row.process).foregroundStyle(.secondary)
                lines(row.operations)
                detail("Inspect", row.inspection)
                if index != concept.manufacturing.indices.last { Divider() }
            }
        }
    }

    private var failures: some View {
        designCards { concept in
            ForEach(concept.failures.indices, id: \.self) { index in
                let row = concept.failures[index]
                Text(row.mode).font(.subheadline.bold())
                detail("Consequence · " + row.consequence, row.effect)
                detail("Mitigation", row.mitigation)
                detail("Validation planned", row.validation)
                if index != concept.failures.indices.last { Divider() }
            }
        }
    }

    private var release: some View {
        designCards { concept in
            if concept.release_blockers.isEmpty {
                Text("Review the manufacturing and validation evidence before release.")
            } else { lines(concept.release_blockers) }
            if let cad = workflow.document.evidence[concept.id] {
                Button("Open signed CAD preview", systemImage: "cube") { view(cad.run) }.controlSize(.small)
            }
        }
    }

    private func designCards<Content: View>(@ViewBuilder _ content: @escaping (WorkflowConcept) -> Content) -> some View {
        VStack(alignment: .leading, spacing: 11) {
            if concepts.isEmpty {
                Text("Structure the brief to create this review.").foregroundStyle(.secondary)
            }
            ForEach(concepts) { concept in
                VStack(alignment: .leading, spacing: 7) {
                    Text(concept.name).font(.headline)
                    content(concept)
                }
                .font(.callout)
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 8))
            }
        }
    }

    private func detail(_ title: String, _ body: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            Text(body).font(.callout)
        }
    }

    private func lines(_ values: [String]) -> some View {
        ForEach(values.indices, id: \.self) { index in
            Label(values[index], systemImage: "circle.fill").font(.caption)
        }
    }
}
