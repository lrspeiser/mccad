import AppKit
import SwiftUI

enum WorkflowTab: String, CaseIterable, Identifiable {
    case brief = "Environment"
    case model = "Design"
    case concepts = "Options"
    case cad = "Checks"
    case electrical = "Electrical"
    case parts = "Parts & cost"
    case release = "Exports"
    case history = "History"

    var id: Self { self }
    init?(panel: String) {
        switch panel {
        case "brief", "environment": self = .brief
        case "design": self = .model
        case "options": self = .concepts
        case "checks": self = .cad
        case "electrical": self = .electrical
        case "parts": self = .parts
        case "files", "exports", "make": self = .release
        case "history": self = .history
        default: return nil
        }
    }

    var icon: String {
        switch self {
        case .brief: "map"
        case .model: "cube"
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
    let generate: (GoalTask,String) -> Void
    let canGenerate: Bool
    let situation: OperatingReview?
    let showContext: () -> Void
    let showComparison: (() -> Void)?
    let showOptions: () -> Void
    @AppStorage(DisplayUnits.key) private var units = DisplayUnits.metric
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
                    Label("This review uses an earlier brief.",systemImage:"clock").font(.caption).foregroundStyle(.orange)
                    if let situation, situation.brief_version != workflow.document.brief_version {
                        Button("Recheck environment",systemImage:"arrow.clockwise") {
                            generate(.discover,"Review the current brief and references and ask the next decision.")
                        }.disabled(!canGenerate)
                    } else {
                        Button("Refresh comparison",systemImage:"arrow.clockwise") {
                            generate(.compare,"Recheck both concepts against the current brief and save the updated comparison. Leave changes in preview.")
                        }.disabled(!canGenerate)
                    }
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
                case .model: selectedDesign
                case .concepts: conceptList
                case .electrical:
                    if review.validation?.wiring != nil { ValidationPanel(review: review, electrical: true) }
                    else { engineering }
                case .cad:
                    if let option = options.first(where: { $0.id == visibleRun }), !option.canApply {
                        Text("Preview checks").font(.headline)
                        if let checks = option.brief_checks {
                            ForEach(checks.checks.indices,id:\.self) { index in
                                let check = checks.checks[index]
                                if check.status != "passed" {
                                    Text(check.label + " · " + check.status.capitalized).fontWeight(.medium)
                                    Text(check.detail).font(.caption)
                                }
                            }
                        }
                        if let problem = option.review_unavailable { Text(problem).foregroundStyle(.orange) }
                        if !option.issues.isEmpty { Text("\(option.issues.count) fit issues") }
                        if option.brief_checks == nil && option.issues.isEmpty && option.review_unavailable == nil {
                            Text("No completed checks for this preview. Ask in CAD Chat before applying.")
                        }
                    }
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
                        Button("Generate hybrid preview", systemImage: "bubble.left") {
                            generate(.build,"Find comparison " + run + " with review_history on the source revisions. Use robot_hybrid_preview for " + winner.id + " and show the checked editable design before applying. Keep the drive assumptions separate from measured properties.")
                        }.buttonStyle(.link)
                    }
                    ValidationPanel(review: review, electrical: false)
                    if review.validation?.robots != nil && chat.history.revision != nil && project == chat.history.key {
                        Button("Compare fitted robots", systemImage: "square.stack.3d.up") { comparing = true }.disabled(chat.running)
                    }
                    Button("Compare revisions", systemImage: "rectangle.split.2x1") {
                        generate(.test,"Compare the current design with its previous revision. Identify changes in geometry, fit, mass and validation evidence. Flag missing information.")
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

    private func goalSymbol(_ goal:String) -> String {
        let text=goal.lowercased()
        if text.contains("fast") || text.contains("speed") || text.contains("rate") {return "speedometer"}
        if text.contains("hold") || text.contains("capacity") {return "shippingbox"}
        if text.contains("clear") || text.contains("fit") {return "arrow.up.and.down"}
        if text.contains("cost") {return "dollarsign.circle"}
        if text.contains("weight") || text.contains("mass") {return "scalemass"}
        return "target"
    }

    private var brief: some View {
        VStack(alignment: .leading, spacing: 9) {
            if let situation {
                EnvironmentDescription(report:situation)
                EnvironmentLimits(report:situation,units:units)
            } else if let board=ChatDecisions(chat.history,workflow.document) {
                DecisionRail(board:board)
                Button("Compare options",systemImage:"square.on.square",action:showOptions)
                Button("Check environment",systemImage:"map") {
                    generate(.discover,"Check operating conditions and limits before we design.")
                }.disabled(!canGenerate || board.current != nil)
                    .help("Answer the current question before requesting a deeper review.")
            } else {
                if chat.history.openingRequest == nil && workflow.document.notes.isEmpty {
                    Text("Your first message starts the project brief.").foregroundStyle(.secondary)
                } else if let request=chat.history.openingRequest,chat.history.goalBrief == nil {
                    DisclosureGroup("Original request") {Text(request).font(.callout).textSelection(.enabled)}
                }
                if chat.history.openingRequest != nil || !workflow.document.notes.isEmpty {
                    Button("Review constraints",systemImage:"map") {
                        generate(.discover,"Check operating conditions and limits before we design.")
                    }.disabled(!canGenerate).help("Check for constraints that could change the design.")
                }
            }
            if let brief=chat.history.goalBrief {
                HStack {
                    Text("Ranked goals").font(.headline)
                    Spacer()
                    CopyControl("Copy goals and tests",text:brief.summary)
                }
                ForEach(brief.objectives.indices,id:\.self) { i in
                    let goal=brief.objectives[i]
                    HStack(alignment:.top,spacing:9) {
                        Image(systemName:goalSymbol(goal.outcome))
                            .font(.title2).foregroundStyle(OutpacePalette.teal).frame(width:34,height:34)
                            .background(OutpacePalette.teal.opacity(0.10),in:RoundedRectangle(cornerRadius:8))
                        VStack(alignment:.leading,spacing:4) {
                            Text("G"+String(i+1)+(goal.required ? " · Required":" · Preferred"))
                                .font(.caption.bold()).foregroundStyle(.secondary)
                            Text(goal.outcome).font(.callout)
                        }
                    }
                }
            }
            references
            let notes = workflow.document.notes.isEmpty ? (chatBrief ?? "") : workflow.document.notes
            if !notes.isEmpty {
                HStack {
                    DisclosureGroup("Full brief") { Text(notes).font(.callout).textSelection(.enabled) }
                    CopyControl("Copy brief",text:notes)
                }
            }
            requirements
        }
    }

    @ViewBuilder private var sketchTools:some View {
            HStack {
                Button("Draw part", systemImage: "pencil.tip") { picture = nil; showingPicture = true }
                Button("Add picture") {
                    let panel = NSOpenPanel()
                    panel.allowedContentTypes = [.png, .jpeg]
                    if panel.runModal() == .OK, let url = panel.url { workflow.attach(url) }
                }
                Button("Paste image") { workflow.pastePicture() }
            }.controlSize(.small).disabled(workflow.busy || chat.running || project != chat.history.key)
            if let err = workflow.error { Text(err).font(.caption).foregroundStyle(.orange) }
            if let draft = workflow.pictureDraft, draft.run != visibleRun {
                Button("Reopen picture preview") { view(draft.run) }.buttonStyle(.link)
            }
    }

    @ViewBuilder private var references: some View {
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
    }

    @ViewBuilder private var requirements:some View {
            if let review = workflow.document.review {
                Divider()
                HStack {
                    Text("Acceptance criteria").font(.headline)
                    Spacer()
                    CopyControl("Copy acceptance criteria",text:review.requirements.map {
                        [$0.statement,$0.acceptance,$0.source].joined(separator:"\n")
                    }.joined(separator:"\n\n"))
                }
                ForEach(review.requirements.indices, id: \.self) { index in
                    let row = review.requirements[index]
                    Takeaway(title:row.statement) {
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

    @ViewBuilder private var selectedDesign:some View {
        let doc=workflow.document
        let selected=chat.history.chosen(in:doc)
        let linked=selected.flatMap {doc.evidence[$0.id]}
        let current = options.first { $0.id == visibleRun }
        Button("Compare options",systemImage:"square.on.square",action:showOptions).controlSize(.small)
        if let selected {
            if let linked, linked.review_version == doc.review_version {
                Button(visibleRun == linked.run ? "Viewing CAD":"Open linked CAD",systemImage:"cube") {
                    view(linked.run)
                }.disabled(visibleRun == linked.run)
                if let solids=linked.solids {Text("\(solids) STEP solids")}
                if let clashes=linked.interference_count {Text("\(clashes) overlaps")}
            } else {
                Label("Concept · no current CAD",systemImage:"lightbulb").foregroundStyle(.secondary)
                if let situation, situation.brief_version != doc.brief_version {
                    Button("Review environment",systemImage:"map",action:showContext)
                } else if !chat.history.queue.isEmpty {
                    Text("Review the queued message in Chat before generating CAD.").font(.caption)
                } else {
                    Button("Generate CAD",systemImage:"cube") { generate(.build,selected.buildRequest) }
                        .buttonStyle(.borderedProminent).disabled(!canGenerate)
                }
            }
            ConceptDetail(concept:selected)
        } else if let current {
            Text(current.label).font(.headline)
            Text(current.mass_g.formatted()+" g modeled")
            Text("Revision "+current.revision.prefix(8))
            if let checks=current.brief_checks {
                ForEach(checks.checks.indices,id:\.self) { i in
                    let check=checks.checks[i]
                    Text(check.status.capitalized+" · "+check.label).bold()
                    Text(check.detail)
                }
            }
        } else if let item=review.active {
            Text(item.title).font(.headline)
            Text(item.subtitle)
            if let revision=item.revision { Text("Revision "+revision.prefix(8)) }
        } else {
            if chat.history.canAdvance(doc) {
                if let board=ChatDecisions(chat.history,doc) { DecisionRail(board:board) }
                else { Text(chat.history.intakeGoal(doc)).textSelection(.enabled) }
                Text("Start a preview now or refine the brief in chat.").foregroundStyle(.secondary)
            } else {
                Text("Choose an option to see its design details or start with a sketch.").foregroundStyle(.secondary)
            }
        }
        Divider()
        sketchTools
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
            if let board=ChatDecisions(chat.history,workflow.document) {
                DecisionRail(board:board)
                Button("See environment",systemImage:"map",action:showContext)
                if board.current == nil {
                    Text("Use Show options now to compare two ideas.").font(.callout).foregroundStyle(.secondary)
                }
            } else if let showComparison {
                Button("View comparison",systemImage:"rectangle.split.2x1",action:showComparison)
                    .buttonStyle(.borderedProminent)
            } else if chat.history.mode == .agent && concepts.isEmpty && options.isEmpty && chat.history.goalBrief != nil {
                Button("Generate comparisons",systemImage:"rectangle.split.2x1") {
                    generate(.compare,"Compare two design directions against the current goals. Label assumptions and save both in Options.")
                }.disabled(!canGenerate).buttonStyle(.borderedProminent)
            } else if let situation, situation.answer == nil {
                Button("Choose a direction",systemImage:"map",action:showContext).buttonStyle(.borderedProminent)
            } else if chat.history.revision == nil && options.isEmpty && concepts.isEmpty && chat.history.goalBrief != nil && situation == nil {
                Button("Check environment",systemImage:"map") {
                    generate(.discover,"Check the environment, then ask one high-impact question.")
                }.disabled(!canGenerate)
            } else if options.count < 2 && concepts.count < 2 {
                Button("Generate comparisons",systemImage:"rectangle.split.2x1") {
                    generate(.compare,"Compare two distinct design options against the ranked goals. Show the tradeoffs and tests for each. Leave Apply to me.")
                }.disabled(!canGenerate).buttonStyle(.borderedProminent)
            }
            if chat.history.revision != nil {
                Button("Generate variations", systemImage: "square.grid.3x3") {
                    generate(.compare,"Check which variables can be varied on this design. Confirm my objective and bounds, then use a compatible study to screen up to 400 variants. Compare the leading results and let me pick before applying. Distinguish actual CAD checks from estimates. If unsupported, explain why.")
                }.buttonStyle(.link).disabled(!canGenerate)
            }
            if let summary = workflow.document.review?.summary {
                let title = firstPoint(summary)
                if title == summary {
                    Text(summary).font(.callout)
                } else {
                    Takeaway(title:title) {Text(summary).font(.callout)}.id(summary)
                }
            }
            if !trials.isEmpty {
                StudyBrowser(rows: trials, current: visibleRun, view: view).id(project)
                Divider()
            }
            ForEach(options) { option in
                let concept = concepts.first { links[$0.id]?.run == option.id }
                DisclosureGroup(concept?.name ?? option.label) {
                    if let concept { conceptDetails(concept) }
                    if !concepts.isEmpty {
                        Button("Open in Design",systemImage:"cube") { view(option.id) }
                    }
                    Text(option.mass_g.formatted(.number.precision(.fractionLength(1))) + " g modeled")
                        .font(.caption).monospacedDigit().foregroundStyle(.secondary)
                    let status = option.brief_checks?.status
                    if applied == option.id {
                        Label("Applied", systemImage: "checkmark.seal").font(.caption)
                    } else if let version = option.brief_version, version != workflow.document.brief_version,
                              option.kind != "restore" {
                        Label("Earlier brief",systemImage:"clock").font(.caption).foregroundStyle(.orange)
                        Button("Recheck option",systemImage:"arrow.clockwise") {
                            generate(.revise,"Recheck option " + option.label + " (" + option.id + ") against the current brief and stage the updated preview. Leave Apply to me.")
                        }.disabled(!canGenerate)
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
                    if let evidence = option.goal_evidence, !evidence.isEmpty {
                        DisclosureGroup("Ranked goals") {
                            ForEach(evidence,id:\.rank) { row in
                                Text("\(row.rank) · "+row.outcome+" · "+row.status)
                                Text(row.details.isEmpty ? row.test : row.details.joined(separator:" · ")).font(.caption)
                            }
                        }
                    }
                    if let problem = option.review_unavailable { Text(problem).foregroundStyle(.orange) }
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
            ForEach(alternateActivity) { event in
                optionCard(title: "Agent option", run: event.run) { Text(event.text) }
            }
        }
    }

    private func conceptDetails(_ concept: WorkflowConcept, includeApproach: Bool = true) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            if includeApproach { Text(concept.approach) }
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
                Button("Open in Design", systemImage: "cube") { view(run) }.controlSize(.small)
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
                    Button("View CAD", systemImage: "cube") { view(model.run) }.controlSize(.small)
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
