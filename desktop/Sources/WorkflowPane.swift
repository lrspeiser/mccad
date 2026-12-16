import AppKit
import SwiftUI

enum WorkflowTab: String, CaseIterable, Identifiable {
    case brief = "Brief"
    case concepts = "Options"
    case cad = "Checks"
    case electrical = "Electrical"
    case parts = "Parts & cost"
    case release = "Files"
    case history = "History"

    var id: Self { self }
    init?(panel: String) {
        switch panel {
        case "brief": self = .brief
        case "options": self = .concepts
        case "checks": self = .cad
        case "electrical": self = .electrical
        case "parts": self = .parts
        case "files": self = .release
        case "history": self = .history
        default: return nil
        }
    }

    var icon: String {
        switch self {
        case .brief: "doc.text"
        case .concepts: "square.on.square"
        case .cad: "checkmark.shield"
        case .electrical: "bolt.horizontal.circle"
        case .parts: "shippingbox"
        case .release: "folder"
        case .history: "clock.arrow.circlepath"
        }
    }
}

struct WorkflowPane: View {
    let tab: WorkflowTab
    @ObservedObject var workflow: WorkflowState
    @ObservedObject var review: ReviewState
    @ObservedObject var chat: CADChatState
    let adopted: (String, String, String) -> Void
    @State private var comparing = false
    @State private var drawing = [[CGPoint]]()
    @State private var sideDrawing = [[CGPoint]]()
    @State private var elevation = [[CGPoint]]()
    @State private var showingPicture = false
    @State private var picture: WorkflowFile?
    @State private var savingPicture = false
    @State private var saveError: String?
    let ask: (String) -> Void
    let options: [CADChatOption]
    let project: CADProjectKey
    let items: [ReviewItem]
    let visibleRun: String?
    let applied: String?
    let view: (String) -> Void
    let chatBrief: String?
    let parts: ProjectPartsPane
    let files: AnyView
    let history: HistoryPane
    let engineering: EngineeringPanel
    let vendorFit: VendorFitSummary?
    let highlight: ([String]) -> Void

    private var concepts: [WorkflowConcept] { workflow.document.review?.concepts ?? [] }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if workflow.document.reviewNeedsUpdate && (tab == .concepts || tab == .cad || tab == .release) {
                    Label("The brief changed. Ask Chat to refresh this review.",
                          systemImage: "arrow.trianglehead.clockwise").font(.caption).foregroundStyle(.orange)
                }
                if tab == .electrical || tab == .cad {
                    let related = items.filter {
                        $0.validationTab == tab && $0.projectID == project.project && $0.branch == project.branch
                        && $0.studyRow == nil && $0.id != visibleRun && !$0.sample
                    }
                    if !related.isEmpty {
                        Menu("Other project checks") {
                            ForEach(related) { item in
                                Button(item.subtitle + " · " + String(item.id.prefix(6))) { view(item.id) }
                            }
                        }
                    }
                }
                switch tab {
                case .brief: brief
                case .concepts: conceptList
                case .electrical:
                    if review.validation?.wiring != nil { ValidationPanel(review: review, electrical: true) }
                    else { engineering }
                case .cad:
                    if let draft = workflow.pictureDraft, draft.run == visibleRun, draft.can_commit {
                        Button(draft.base == nil ? "Save design" : "Replace geometry in new revision") {
                            savingPicture = true
                            saveError = nil
                            Task {
                                defer { savingPicture = false }
                                do {
                                    _ = try await DesktopWorkflowCommand.run(["action": "picture_apply", "project": project.project,
                                        "preview": draft.handle, "revision": draft.revision])
                                    guard chat.history.key == project else { return }
                                    workflow.pictureDraft = nil
                                    adopted(draft.revision, draft.label, draft.detail)
                                } catch { saveError = error.localizedDescription }
                            }
                        }.buttonStyle(.borderedProminent).disabled(savingPicture || chat.running || project != chat.history.key)
                        if let saveError { Text(saveError).foregroundStyle(.orange) }
                    }
                    if let study = review.validation?.robots, let id = study.recommendation,
                       let winner = study.cases.first(where: { $0.id == id && $0.source_file != nil }),
                       let run = visibleRun {
                        Button("Edit recommended hybrid in Chat", systemImage: "bubble.left") {
                            ask("Find comparison " + run + " with review_history on the source revisions. Use robot_hybrid_preview for " + winner.id + " and show the checked editable design before applying. Keep the drive assumptions separate from measured properties.")
                        }.buttonStyle(.link)
                    }
                    ValidationPanel(review: review, electrical: false)
                    if review.validation?.robots != nil && chat.history.revision != nil && project == chat.history.key {
                        Button("Compare fitted robots", systemImage: "square.stack.3d.up") { comparing = true }.disabled(chat.running)
                    }
                    Button("Compare revisions in Chat", systemImage: "rectangle.split.2x1") {
                        ask("Compare the current design with its previous revision. Identify changes in geometry, fit, mass and validation evidence. Flag missing information.")
                    }.buttonStyle(.link)
                    if review.validation?.machining == nil { engineering }
                    if let vendorFit { VendorFitPane(fit: vendorFit, highlight: highlight) }
                    if !concepts.isEmpty {
                        cadList
                        DisclosureGroup("Manufacturing plans") { manufacturing }
                        DisclosureGroup("Failure & validation") { failures }
                    } else if vendorFit == nil && visibleRun == nil {
                        Text("Open a result to inspect fit, geometry, or analysis.").foregroundStyle(.secondary)
                    }
                case .parts: parts
                case .release:
                    if review.validation?.machining != nil { ValidationPanel(review: review, electrical: false) }
                    files
                    if !concepts.isEmpty { release }
                case .history: history
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
        }
        .textSelection(.enabled)
        .sheet(isPresented: $comparing) {
            if let revision = chat.history.revision {
                RobotStudio(project: project, revision: revision, open: view)
            }
        }
        .onChange(of: project) { _, _ in drawing = []; elevation = []; sideDrawing = []; picture = nil; saveError = nil }
        .sheet(isPresented: $showingPicture) {
            PictureStudio(project: project, base: chat.history.revision, file: picture, files: workflow.document.attachments, plan: $drawing, elevation: $elevation, right: $sideDrawing) { draft in
                workflow.pictureDraft = draft
                saveError = nil
                view(draft.run)
            }
        }
    }

    private var brief: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Project brief").font(.headline)
            HStack {
                Button("Draw part", systemImage: "pencil.tip") { picture = nil; showingPicture = true }
                Button("Add picture") {
                    let panel = NSOpenPanel()
                    panel.allowedContentTypes = [.png, .jpeg]
                    if panel.runModal() == .OK, let url = panel.url { workflow.attach(url) }
                }
                Button("Paste") { workflow.pastePicture() }
            }.controlSize(.small).disabled(workflow.busy || chat.running || project != chat.history.key)
            if let err = workflow.error { Text(err).font(.caption).foregroundStyle(.orange) }
            if let draft = workflow.pictureDraft, draft.run != visibleRun {
                Button("Reopen picture preview") { view(draft.run) }.buttonStyle(.link)
            }
            let notes = workflow.document.notes.isEmpty ? (chatBrief ?? "") : workflow.document.notes
            if notes.isEmpty {
                Text("Describe the goal and requirements in Chat.").foregroundStyle(.secondary)
            } else {
                Text(notes).font(.callout)
            }
            Button("Update brief in Chat", systemImage: "bubble.left") { ask("Update the project brief to ") }
                .buttonStyle(.link).controlSize(.small)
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
                    if file.media_type.hasPrefix("image/") {
                        Button("Build CAD") { picture = file; showingPicture = true }
                            .disabled(chat.running || project != chat.history.key)
                    }
                    Button("Open") { NSWorkspace.shared.open(file.localFile) }
                }.controlSize(.small)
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
        let links = workflow.document.evidence
        let trials = items.filter { $0.projectID == project.project && $0.branch == project.branch }.compactMap(\.studyRow)
        let optionRuns = Set(options.map(\.id))
        let linkedRuns = Set(links.values.map(\.run))
        let alternateActivity = (workflow.document.activity ?? []).filter {
            $0.destination == .concepts && $0.run.map { !optionRuns.contains($0) && !linkedRuns.contains($0) } == true
        }
        return VStack(alignment: .leading, spacing: 12) {
            Button("Explore variations in Chat", systemImage: "square.grid.3x3") {
                ask("Check which variables can be varied on this design. Confirm my objective and bounds, then use a compatible study to screen up to 400 variants. Compare the leading results and let me pick before applying. Distinguish actual CAD checks from estimates. If unsupported, explain why.")
            }.buttonStyle(.link)
            Text("For part positions, open a STEP assembly and select a part in Options.").font(.caption).foregroundStyle(.secondary)
            if let summary = workflow.document.review?.summary { Text(summary).font(.callout) }
            if !trials.isEmpty {
                StudyBrowser(rows: trials, current: visibleRun, view: view).id(project)
                Divider()
            }
            if trials.isEmpty && options.isEmpty && concepts.isEmpty && alternateActivity.isEmpty {
                Text("Ask Chat to generate alternatives. Their CAD previews and tradeoffs will appear here.")
                    .foregroundStyle(.secondary)
            }
            Button("Compare designs in Chat", systemImage: "bubble.left") {
                ask("Compare distinct design options and show the CAD and tradeoffs for each.")
            }.buttonStyle(.link).controlSize(.small)
            ForEach(options) { option in
                let concept = concepts.first { links[$0.id]?.run == option.id }
                optionCard(title: concept?.name ?? option.label, run: option.id) {
                    if let concept { conceptDetails(concept) }
                    Text(option.mass_g.formatted(.number.precision(.fractionLength(1))) + " g modeled")
                        .font(.caption).monospacedDigit().foregroundStyle(.secondary)
                    let status = option.brief_checks?.status
                    if applied == option.id {
                        Label("Applied", systemImage: "checkmark.seal").font(.caption)
                    } else if let version = option.brief_version, version != workflow.document.brief_version,
                              option.kind != "restore" {
                        Label("Brief changed · recheck in Chat", systemImage: "clock.arrow.circlepath")
                            .font(.caption).foregroundStyle(.orange)
                    } else if option.canApply {
                        Label("Checked", systemImage: "checkmark.circle").font(.caption)
                    } else {
                        Label(status == "failed" ? "Failed requirements" : "Draft · review needed",
                              systemImage: "exclamationmark.circle").font(.caption).foregroundStyle(.orange)
                    }
                    if !option.issues.isEmpty { Text("\(option.issues.count) fit issues").font(.caption) }
                    if let tradeoffs = option.tradeoffs, concept == nil {
                        if !tradeoffs.pros.isEmpty { detail("Benefits", tradeoffs.pros.joined(separator: " · ")) }
                        if !tradeoffs.cons.isEmpty { detail("Tradeoffs", tradeoffs.cons.joined(separator: " · ")) }
                    }
                    if let checks = option.brief_checks, !checks.checks.isEmpty {
                        DisclosureGroup("Requirement checks") {
                            ForEach(checks.checks.indices, id: \.self) { index in
                                let check = checks.checks[index]
                                Text(check.label + " · " + check.status.capitalized + "\n" + check.detail)
                                    .font(.caption)
                            }
                        }
                    }
                }
            }
            ForEach(concepts.filter { links[$0.id].map { !optionRuns.contains($0.run) } ?? true }) { concept in
                optionCard(title: concept.name, run: links[concept.id]?.run) {
                    conceptDetails(concept)
                    if links[concept.id] == nil {
                        Label("Concept · CAD pending", systemImage: "lightbulb").font(.caption)
                        Button("Request CAD in Chat") { ask("Build the CAD option for " + concept.name + ".") }
                            .buttonStyle(.link).controlSize(.small)
                    }
                }
            }
            ForEach(alternateActivity) { event in
                optionCard(title: "Agent option", run: event.run) { Text(event.text) }
            }
        }
    }

    private func conceptDetails(_ concept: WorkflowConcept) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(concept.approach)
            detail("Load path", concept.load_path)
            if !concept.benefits.isEmpty { detail("Benefits", concept.benefits.joined(separator: " · ")) }
            if !concept.tradeoffs.isEmpty { detail("Tradeoffs", concept.tradeoffs.joined(separator: " · ")) }
        }
    }

    private func optionCard<Details: View>(title: String, run: String?, @ViewBuilder details: () -> Details) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            if let run, let item = items.first(where: { $0.id == run }) {
                Button { view(run) } label: { OptionThumbnail(item: item) }
                    .buttonStyle(.plain).accessibilityLabel("View " + title)
            }
            Text(title).font(.callout.weight(.semibold))
            details()
            if let run {
                Button(run == visibleRun ? "Viewing CAD" : "View CAD", systemImage: "cube") { view(run) }
                    .disabled(run == visibleRun).controlSize(.small)
            }
        }
        .padding(9)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 7))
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
                Text("Ask Chat to review the brief for this project.").foregroundStyle(.secondary)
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
