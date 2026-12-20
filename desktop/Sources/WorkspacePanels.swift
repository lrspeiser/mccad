import SwiftUI
import WebKit

enum WorkspacePanel: String, CaseIterable, Identifiable {
    case files = "Files", environment = "Environment", options = "Options", design = "Design", simulate = "Simulate", checks = "Checks"
    case electrical = "Electrical", parts = "Parts", make = "Make", history = "History"
    case purchasing = "Purchasing", assembly = "Assembly"
    var id: String { rawValue.lowercased() }
    var icon: String {
        switch self {
        case .files: "folder"
        case .environment: "map"
        case .design: "cube"
        case .options: "square.on.square"
        case .simulate: "waveform.path.ecg"
        case .checks: "checkmark.shield"
        case .electrical: "bolt"
        case .purchasing: "cart"
        case .assembly: "wrench.and.screwdriver"
        case .parts: "shippingbox"
        case .make: "hammer"
        case .history: "clock.arrow.circlepath"
        }
    }

    var workflow: WorkflowTab? {
        switch self {
        case .files, .simulate: nil
        case .environment: .brief
        case .design: .model
        case .options: .concepts
        case .checks: .cad
        case .electrical: .electrical
        case .parts, .purchasing: .parts
        case .make, .assembly: .release
        case .history: .history
        }
    }

    // Legacy brief and library requests remain valid. Files always means the project list.
    static func destination(_ name:String, placement:Bool) -> Self? {
        switch name {
        case "testing": return .checks
        case "library": return .files
        case "exports": return .make
        case "brief": return placement ? .design : .environment
        default: return (placement ? placementPanels : allCases).first { $0.id == name }
        }
    }

    static let placementPanels: [Self] = allCases.filter { ![.environment, .purchasing, .assembly].contains($0) }
}

extension WorkspacePanel {
    static let threads: [Self] = [.design, .environment, .options, .simulate, .checks, .electrical, .parts, .make, .history, .purchasing, .assembly]

    static func topic(_ id: String?) -> Self {
        threads.first { $0.id == id } ?? .design
    }

    // Read status is deliberately independent of membership and recency.
    static func recent(messages:[CADChatMessage],activity:[WorkflowActivityRow]) -> [WorkspacePanel] {
        var latest = [WorkspacePanel:TimeInterval]()
        for message in messages {
            let panel = topic(message.topicID)
            latest[panel] = max(latest[panel] ?? 0,message.recorded_at ?? 0)
        }
        for event in activity where event.id != "panel-checks/previous" {
            latest[event.topic] = max(latest[event.topic] ?? 0,event.recorded_at ?? 0)
        }
        return threads.dropFirst().filter { latest[$0] != nil }
            .sorted { (latest[$0] ?? 0) > (latest[$1] ?? 0) }
    }

    var threadTitle: String { self == .simulate ? "Simulation" : self == .checks ? "Testing" : rawValue }

    var toolTitle: String {
        switch self {
        case .environment: "Goals & constraints"
        case .options: "Compare options"
        case .design: "Design details"
        case .simulate: "Simulation tools"
        case .checks: "Check results"
        case .electrical: "Wiring & checks"
        case .purchasing: "Sourcing & prices"
        case .assembly: "Build & export tools"
        case .parts: "Parts & costs"
        case .make: "Exports"
        case .history: "Revisions"
        case .files: "Files"
        }
    }

    var conversationHint: String {
        switch self {
        case .environment: "Where will this be used? Describe a constraint or attach a reference."
        case .options: "What tradeoff should we explore? Ask for alternatives or compare two ideas."
        case .simulate: "What should move or be tested? Describe the conditions and what success looks like."
        case .checks: "What could go wrong? Ask about clearances, loads or missing checks."
        case .electrical: "Describe what needs power or control. Ask about connections or routing."
        case .purchasing: "What should we buy? Ask for quantities, part specifications or alternatives."
        case .assembly: "Ask how to put this version together or describe a problem at a step."
        case .parts: "Pick a part or ask about materials, quantities and costs."
        case .make: "Ask how to make a part, prepare files or assemble this design."
        case .history: "Ask what changed between versions or what led to a decision."
        default: "Describe your design or ask about a change."
        }
    }
}

struct WorkspaceRail: View {
    @ObservedObject var workspace: OutpaceWorkspace
    @ObservedObject var chat: CADChatState
    let panels: [WorkspacePanel]
    let threaded: Bool
    let activity: [WorkflowActivityRow]

    var pinEnvironment = false
    let canChange: Bool
    let open: (CADProjectKey) -> Void
    let add: () -> Void
    @State private var more = false

    static let chatBackground = Color(red:0.067,green:0.134,blue:0.153)

    private var family: [DesignTreeRow] {
        let hidden = Set(workspace.fileTrash.entries.map(\.id))
        return DesignTreeRow.family(chat.projects.filter { !hidden.contains(LibraryEntry.design($0.id)) },
                                    current:chat.history.key)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:4) {
            row(.files)
            if threaded {
                Divider().padding(.vertical,6).padding(.trailing,12)
                HStack {
                    Text("DESIGNS").font(.system(size:10,weight:.bold)).tracking(1.2)
                    Spacer()
                    Button(action:add) { Label("Add",systemImage:"plus").font(.callout).foregroundStyle(OutpacePalette.teal).frame(height:24) }
                        .help("Add a subsystem, prototype or final version")
                        .accessibilityLabel("Add design thread").accessibilityIdentifier("add-design-thread")
                        .disabled(!canChange)
                }.buttonStyle(.plain).foregroundStyle(.secondary).padding(.horizontal,12)
                ForEach(family) { node in
                    let indent = CGFloat(min(3,node.depth)) * 11
                    let active = node.id == chat.history.key
                    if active {
                        row(.design).padding(.leading,indent)
                        discussions.padding(.leading,indent+10)
                    } else {
                        Button { open(node.id) } label: {
                            Label(node.project.link == nil ? "Main design" : node.project.title,
                                  systemImage:node.project.link?.kind.icon ?? "cube")
                                .lineLimit(2).multilineTextAlignment(.leading)
                                .padding(.horizontal,10).frame(maxWidth:.infinity,minHeight:36,alignment:.leading)
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain).help(node.project.title).padding(.leading,indent)
                            .accessibilityIdentifier("design-" + node.id.project).disabled(!canChange)
                    }
                }
            } else {
                ForEach(panels.filter { $0 != .files }) { item in row(item) }
            }
        }.padding(.leading,8).padding(.vertical,6)
        .onChange(of:chat.history.key) { _,_ in more = false }
    }

    private var shownTopics: [WorkspacePanel] {
        // The expanded directory has stable positions for finding unused tools.
        if more { return Array(WorkspacePanel.threads.dropFirst()) }
        let recent = WorkspacePanel.recent(messages:chat.history.messages,activity:activity)
        let extra = WorkspacePanel.threads.dropFirst().filter { item in
            !recent.contains(item) && ((item == .make && (chat.history.revision != nil || !chat.history.options.isEmpty)) || item == chat.currentTopic || chat.hasDraft(in:item) ||
                (chat.running && chat.turnTopic == item.id) || (workspace.unread[item.id] ?? 0) > 0)
        }
        if pinEnvironment {
            return [.environment] + (recent + extra).filter { $0 != .environment }
        }
        return recent + extra
    }

    private func filter(_ mode:OutpaceWorkspace.ChatView, _ title:String, _ icon:String, _ id:String) -> some View {
        let selected = workspace.chatView == mode
        return Button {
            if workspace.panel == .files || workspace.details { workspace.navigate(chat.currentTopic) }
            workspace.chatView = mode
            workspace.versionOnly = false
        } label: {
            Label(title,systemImage:icon)
                .font(.system(size:13,weight:selected ? .semibold : .regular))
                .foregroundStyle(selected ? OutpacePalette.teal : Color.secondary)
                .padding(.horizontal,10).frame(maxWidth:.infinity,minHeight:34,alignment:.leading)
                .background { highlight(selected) }.contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityIdentifier(id)
            .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var discussions: some View {
        VStack(alignment:.leading,spacing:3) {
            filter(.all,"All messages","bubble.left.and.bubble.right","all-messages")
                .help("Read or copy every topic in this design")
            if chat.history.messages.contains(where:{ $0.manufacturing != nil }) || activity.contains(where:{ $0.manufacturing != nil }) {
                filter(.files,"Generated files","arrow.down.doc","generated-files")
                    .help("Prints and manufacturing files from every version of this design")
            }
            Button {
                more.toggle()
            } label: {
                Label(more ? "Fewer topics" : "More topics",systemImage:more ? "chevron.up" : "chevron.down")
                    .font(.callout).padding(.horizontal,10).frame(maxWidth:.infinity,minHeight:28,alignment:.leading)
                    .contentShape(Rectangle())
            }.buttonStyle(.plain).foregroundStyle(.secondary).accessibilityIdentifier("more-topics")
            children(.design)
            ForEach(shownTopics) { item in
                row(item)
                children(item)
            }
        }
    }

    // Keep design workers discoverable without creating another project or
    // duplicating the transcript. Earlier runs remain in the parent conversation.
    @ViewBuilder private func children(_ panel:WorkspacePanel) -> some View {
        let jobs = WorkResult.shortcuts(chat.history.messages,panel:panel,active:chat.currentTopic == panel)
        let versions = ChatWorkspace.versions(workspace.sketchReview?.options ?? [],key:chat.history.key)
        ForEach(jobs) { job in
            let link = ResultLink(job)
            let selected = workspace.result?.id == link.id
            let index = versions.firstIndex(where: { $0.id == job.cadRun })
            let version = index.map { "V\($0 + 1)" }
            Button {
                workspace.navigate(panel)
                workspace.show(link)
            } label: {
                Label(link.result.title + (version.map { " · " + $0 } ?? ""),systemImage:"arrow.turn.down.right")
                    .font(.callout).lineLimit(2).multilineTextAlignment(.leading)
                    .padding(.leading,22).padding(.trailing,8)
                    .frame(maxWidth:.infinity,minHeight:30,alignment:.leading)
                    .background { highlight(selected) }.contentShape(Rectangle())
            }.buttonStyle(.plain).foregroundStyle(selected ? OutpacePalette.teal : Color.secondary)
                .help(link.result.title + (version.map { " · " + $0 } ?? ""))
                .accessibilityIdentifier("work-component-" + job.id)
        }
    }

    @ViewBuilder private func highlight(_ selected:Bool) -> some View {
        if selected {
            UnevenRoundedRectangle(topLeadingRadius:9,bottomLeadingRadius:9)
                .fill(Self.chatBackground)
                .overlay(alignment:.leading) { Capsule().fill(OutpacePalette.teal).frame(width:3,height:22) }
        }
    }

    private func row(_ item: WorkspacePanel) -> some View {
        let active = !workspace.allMessages && (workspace.panel == item || (threaded && workspace.panel == nil && item == .design))
        let design = threaded && item == .design
        let title = design ? (chat.history.designLink == nil ? "Main design" : chat.history.displayName) :
            threaded ? item.threadTitle : item.rawValue
        let pending = threaded && chat.running && chat.turnTopic == item.id
        let hasDraft = threaded && chat.hasDraft(in: item)
        let count = workspace.unread[item.id] ?? 0
        return Button {
            // Clicking a destination twice is idempotent, including while a tool is open.
            if !active || workspace.result != nil { workspace.navigate(item) }
        } label: {
            Group {
                if threaded {
                    HStack(spacing: 8) {
                        Image(systemName:design ? chat.history.designLink?.kind.icon ?? item.icon : item.icon).frame(width:17)
                            .foregroundStyle(active ? OutpacePalette.teal : Color.secondary)
                        Text(title).font(.system(size:13,weight:active || design ? .semibold : .regular)).lineLimit(2).multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        if pending {
                            ProgressView().controlSize(.mini)
                        } else if hasDraft && !active {
                            Image(systemName: "pencil").foregroundStyle(.secondary).help("Unsent draft")
                        } else if count > 0 {
                            Text(count > 99 ? "99+" : String(count)).font(.caption.bold()).foregroundStyle(OutpacePalette.teal)
                        }
                    }.padding(.horizontal, 10).frame(height: 36)
                } else {
                    VStack(spacing: 4) {
                        Image(systemName: item.icon).font(.system(size: 16, weight: .medium)).frame(height: 19)
                        Text(title).font(.caption)
                    }.frame(maxWidth: .infinity).frame(height: 49)
                        .overlay(alignment:.topTrailing) {
                            if count > 0 { Text("\(count)").font(.caption.bold()).foregroundStyle(OutpacePalette.teal) }
                        }
                }
            }.lineLimit(1).minimumScaleFactor(0.86)
                .foregroundStyle(active ? OutpacePalette.teal : threaded ? Color.primary : Color.secondary)
                .background { highlight(active) }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityValue("\(count) unread changes" + (hasDraft ? ", draft" : ""))
        .accessibilityIdentifier("panel-" + item.id)
        .accessibilityAddTraits(active ? .isSelected : [])
        .help("Open " + title + (hasDraft ? " · Unsent draft" : ""))
    }
}

struct PlacementInfo: Decodable {
    struct Part: Decodable, Identifiable {
        let id, name: String
    }
    struct Move: Decodable, Identifiable {
        let id, name: String
        let mm: Double
    }
    struct Wire: Decodable, Identifiable {
        let id, name, source, sink: String
        let mm: Double
    }
    struct Candidate: Decodable {
        let id: Int?
        let delta: [Double]
        let gap: Double
        let overlaps: Int
        let meets: Bool
        var detail: String {
            overlaps == 0 ? DisplayUnits.preferred.length(gap) + " gap" : "\(overlaps) possible overlaps"
        }
    }
    struct Study: Decodable {
        let target, view: String
        let revision, qualified: Int
        let options: [Candidate]
        let baseline: Candidate
        let range_mm, gap_mm: Double
    }
    struct Sweep: Decodable {
        struct Contact: Decodable, Identifiable {
            let id: String
            let enter, leave: Double
        }
        let token: String
        let tested: Int
        let distance: Double
        let contacts: [Contact]
    }
    struct Inspection: Decodable {
        let wires: [Wire]
        let token: String?
        let status: String?
        let pairs, existing: Int?
        let failure: String?
        let moves: [Move]
    }
    let parts: [Part]
}

struct PlacementPanel: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var workspace: OutpaceWorkspace
    let panel: WorkspacePanel
    @State private var search = ""
    @State private var view = "front"
    @State private var range = "25"
    @State private var gap = "1"
    @State private var label = ""
    @State private var limit = 12
    @State private var chosen: Int?
    private var inspection: PlacementInfo.Inspection? { workspace.inspection }
    private var checking: Bool { ["checking","exporting","reading"].contains(inspection?.status ?? "") }

    private func perform(_ action: String, target: String = "", settings: [String: Any] = [:]) {
        guard workspace.page == .assembly, let thread = workspace.assemblyID, workspace.openingTitle == nil else { return }
        workspace.placementView?.callAsyncJavaScript("return window.placementAction(threadID, action, target, settings)",
            arguments: ["threadID": thread, "action": action, "target": target, "settings": settings], in: nil, in: .page) { result in
                if case .failure(let failure) = result { workspace.problem = failure.localizedDescription }
            }
    }

    private var parts: [PlacementInfo.Part] {
        let all = workspace.placementParts
        guard !search.isEmpty else { return all }
        return all.filter { $0.name.localizedCaseInsensitiveContains(search) || $0.id.contains(search) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(panel.rawValue).font(.headline)
            if workspace.openingTitle != nil || workspace.assemblyID == nil {
                ProgressView("Opening STEP…")
            } else if panel == .parts {
                TextField("Find a part or ID", text: $search).textFieldStyle(.roundedBorder)
                Text("\(parts.count) of \(workspace.partCount) instances").font(.caption).foregroundStyle(.secondary)
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 3) {
                        ForEach(parts) { part in
                            Button { perform("part", target: part.id) } label: {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(part.name).lineLimit(2).multilineTextAlignment(.leading)
                                    Text(part.id).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                                }
                                .padding(7).frame(maxWidth: .infinity, alignment: .leading)
                                .background(workspace.selectedID == part.id ? Color.teal.opacity(0.20) : .clear,
                                            in: RoundedRectangle(cornerRadius: 6))
                                .contentShape(Rectangle())
                            }.buttonStyle(.plain).help(part.name)
                                .disabled(workspace.busy || workspace.preview || checking)
                        }
                    }
                }
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        switch panel {
                        case .environment: EmptyView()
                        case .design:
                            Text("STEP placement").font(.subheadline.bold())
                            Text(workspace.selectedPart ?? "Select a part in the viewer or the Parts list.")
                                .fixedSize(horizontal: false, vertical: true)
                            if let id = workspace.selectedID {
                                Text("Instance " + id).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                            }
                            HStack {
                                Button("Lasso") { perform("lasso") }
                                Button("Move") { perform("move") }.disabled(workspace.selectedID == nil)
                                Button("Fit") { perform("fit") }
                            }.disabled(workspace.busy || checking || workspace.preview)
                            if workspace.preview {
                                Button("Check & apply") { perform("apply") }.buttonStyle(.borderedProminent)
                            }
                            undo
                            Divider()
                            Text("Explore other positions in Options. Preview a move to check its path in Simulate. Use Electrical to sketch connections.")
                                .font(.callout).foregroundStyle(.secondary)
                        case .options: options
                        case .electrical: electrical
                        case .simulate: motion
                        case .checks:
                            if let error = inspection?.failure {
                                Label("Move blocked", systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
                                Text(error)
                            } else if checking {
                                ProgressView("Verifying placement…")
                            } else if workspace.preview {
                                Text("The pending move has not been checked.")
                                Button("Check & apply") { perform("apply") }
                            } else if inspection?.status == "ready" {
                                Label("Last move verified", systemImage: "checkmark.circle")
                                Text("\(inspection?.pairs ?? 0) candidate pairs tested")
                                Text("\(inspection?.existing ?? 0) pre-existing overlaps")
                            } else {
                                Text("No current move check. Select a part and preview a move in Design.")
                            }
                            Text("Placement checks cover new interference and STEP readback. Mounts, loads and motion need separate review.")
                                .font(.callout).foregroundStyle(.secondary)
                        case .make:
                            if inspection?.moves.isEmpty == false {
                                Button("Show verified STEP in Finder") { perform("reveal") }
                                Text("Latest saved placement · revision \(workspace.placementRevision)")
                            } else {
                                Text("After a move passes Check & apply, its verified STEP file appears here.")
                            }
                            MakePane(run: nil, thread: workspace.assemblyID, revision: workspace.placementRevision,
                                     selected: workspace.placementParts.first { $0.id == workspace.selectedID },
                                     pending: workspace.preview || checking)
                                .id(workspace.placementRevision)
                        case .history:
                            undo
                            ForEach((inspection?.moves ?? []).reversed()) { move in
                                Divider()
                                Text(move.name).fontWeight(.medium)
                                Text("Moved " + measures.length(move.mm)).monospacedDigit()
                            }
                            Divider()
                            Label("Original STEP", systemImage: "cube")
                            Text(workspace.assemblyName).font(.caption).foregroundStyle(.secondary)
                        default: EmptyView()
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Spacer(minLength: 0)
        }.padding(12)
        .onChange(of: workspace.study?.view, initial: true) { _, _ in
            guard let study = workspace.study, study.revision == workspace.placementRevision else { return }
            view = study.view
            range = String(study.range_mm)
            gap = String(study.gap_mm)
        }
    }

    private var blocked: Bool { workspace.busy || checking }

    private func name(_ id: String) -> String {
        guard let part = workspace.placementParts.first(where: { $0.id == id }) else { return id }
        return part.name + " · " + id
    }

    @ViewBuilder private var options: some View {
        Text("Find a position").font(.subheadline.bold())
        Text(workspace.selectedPart ?? "Select a part or group in the viewer, or choose one in Parts.")
        Picker("Plane", selection: $view) {
            Text("XY").tag("top")
            Text("XZ").tag("front")
            Text("YZ").tag("right")
        }.pickerStyle(.segmented).labelsHidden().accessibilityLabel("Plane")
        Grid(alignment: .leading) {
            GridRow { Text("Travel ± " + measures.symbol); LengthField(placeholder: measures.input("25"), mm: $range) }
            GridRow { Text("Min gap (" + measures.symbol + ")"); LengthField(placeholder: measures.input("1"), mm: $gap) }
        }.textFieldStyle(.roundedBorder)
        let radius = Double(range) ?? 0
        let minimum = Double(gap) ?? -1
        let valid = (0.01...10000).contains(radius) && (0...10000).contains(minimum)
        if !valid { Text("Travel \(measures.number(0.01))–\(measures.length(10000)), gap 0–\(measures.length(10000)).").foregroundStyle(.orange) }
        Button("Explore 440 positions") {
            limit = 12
            chosen = nil
            perform("explore", target: workspace.selectedID ?? "", settings: ["view": view, "range": radius, "gap": minimum])
        }.buttonStyle(.borderedProminent).disabled(blocked || workspace.preview || workspace.selectedID == nil || !valid)
        Text("Ranks bounding boxes by overlaps, gap shortfall and travel. Mounts, mates and wiring are excluded.")
            .font(.caption).foregroundStyle(.secondary)
        if workspace.preview {
            Button("Check path in Simulate") { workspace.navigate(.simulate) }
            HStack {
                Button("Check & apply") { perform("apply") }.disabled(blocked)
                undo
            }
        }
        if let study = workspace.study, study.target == workspace.selectedID, study.revision == workspace.placementRevision {
            results(study)
        }
    }

    @ViewBuilder private func results(_ study: PlacementInfo.Study) -> some View {
        Divider()
        let axes = study.view == "top" ? "XY" : study.view == "front" ? "XZ" : "YZ"
        Text("\(study.qualified) of \(study.options.count) meet the gap").fontWeight(.semibold)
        Text("\(axes) ±\(measures.length(study.range_mm)) · gap ≥ \(measures.length(study.gap_mm))\nCurrent · " + study.baseline.detail)
            .font(.callout).foregroundStyle(.secondary)
        if study.baseline.meets { Text("The original position already meets this gap.").font(.callout) }
        Text("Pick a row to preview. XYZ offsets in \(measures.symbol).").font(.caption)
        ForEach(study.options.prefix(limit), id: \.id) { row in
            if let rank = row.id {
                Button {
                    chosen = rank
                    perform("candidate", target: String(rank))
                } label: {
                    HStack {
                        Text("#\(rank)").foregroundStyle(.secondary)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(row.delta.map(measures.number).joined(separator: "  ·  "))
                                .monospacedDigit()
                            Text(row.detail).font(.caption).foregroundStyle(row.meets ? Color.teal : .orange)
                        }
                        Spacer()
                        Image(systemName: chosen == rank && workspace.preview ? "eye.fill" : "chevron.right")
                    }.padding(7).background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
                }.buttonStyle(.plain).disabled(blocked)
            }
        }
        if limit < study.options.count { Button("Show more positions") { limit += 24 } }
    }

    @ViewBuilder private var motion: some View {
        Text("Straight-line motion").font(.subheadline.bold())
        Text("Screen a move from start to finish. The check includes touching boxes and can flag open space inside hollow parts.")
            .font(.callout).foregroundStyle(.secondary)
        if workspace.preview, let token = inspection?.token {
            Text(workspace.selectedPart ?? "Moving selection")
            Button("Check motion path") { perform("sweep", target: token) }
                .buttonStyle(.borderedProminent).disabled(blocked)
            if let result = workspace.sweep, result.token == token {
                Text("\(measures.length(result.distance)) travel · \(result.tested) parts checked")
                if result.contacts.isEmpty {
                    Label("No bounding box contacts", systemImage: "checkmark.circle")
                } else {
                    Text("\(result.contacts.count) possible contacts").fontWeight(.semibold).foregroundStyle(.orange)
                    ForEach(result.contacts) { contact in
                        Text(name(contact.id)).lineLimit(2)
                        Text("\(measures.number(result.distance * contact.enter)) to \(measures.length(result.distance * contact.leave)) along path")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Divider()
            Text("Check & apply verifies the final CAD position only. Review the path separately.").font(.callout)
            Button("Check & apply") { perform("apply") }.disabled(blocked)
            undo
        } else {
            Text("Preview a move in Design or pick a position in Options.")
            Button("Find a position") { workspace.navigate(.options) }
        }
        Text("This STEP screen excludes joint forces, deformation and electrical behavior.").font(.caption).foregroundStyle(.secondary)
    }

    @ViewBuilder private var electrical: some View {
        Text("Automatic cable layout").font(.subheadline.bold())
        Text("Ask in chat to find connectors or route this assembly. Outpace can create a separate STEP with cable paths and tie mounts. Verify terminal locations before cutting wire.")
            .font(.callout).foregroundStyle(.secondary)
        Divider()
        Text("Sketch a wire").font(.subheadline.bold())
        Text("Choose two parts in the viewer. Lines connect centers and follow moves. Lengths exclude slack, bends and connector offsets.")
            .font(.callout).foregroundStyle(.secondary)
        let selected = workspace.placementParts.first { $0.id == workspace.selectedID }
        if let source = workspace.wireSource {
            Text("From  " + name(source)).lineLimit(2)
            if let selected, selected.id != source {
                Text("To  " + name(selected.id)).lineLimit(3)
            } else {
                Text("Select a different part for the other end.")
            }
            TextField("Wire name", text: $label).textFieldStyle(.roundedBorder)
            HStack {
                Button("Add wire") {
                    guard let selected else { return }
                    perform("wire", target: source, settings: ["sink": selected.id, "label": label])
                    workspace.wireSource = nil
                    label = ""
                }.buttonStyle(.borderedProminent)
                    .disabled(selected == nil || selected?.id == source || blocked || workspace.preview || label.count > 80)
                Button("Cancel") { workspace.wireSource = nil }
            }
        } else {
            Text(selected.map { name($0.id) } ?? "Select an individual part to begin.").lineLimit(3)
            Button("Start wire here") { workspace.wireSource = selected?.id }
                .disabled(selected == nil || blocked || workspace.preview)
        }
        Divider()
        Text("Connections · \(inspection?.wires.count ?? 0)").fontWeight(.medium)
        ForEach(inspection?.wires ?? []) { wire in
            HStack {
                Text(wire.name).fontWeight(.semibold)
                Spacer()
                Button { perform("unwire", target: wire.id) } label: { Image(systemName: "trash") }
                    .help("Remove connection").disabled(blocked || workspace.preview)
            }
            Text(name(wire.source) + "\n→ " + name(wire.sink)).lineLimit(4)
            Text(measures.length(wire.mm) + " direct").font(.caption.monospacedDigit()).foregroundStyle(.teal)
        }
        Text("Saved with this workspace. STEP exports omit these lines. Use an editable design for pin maps, routing and power checks.")
            .font(.caption).foregroundStyle(.secondary)
    }

    private var undo: some View {
        Button(checking ? "Cancel check" : workspace.preview ? "Undo preview" : "Undo move",
               systemImage: "arrow.uturn.backward") { _ = workspace.undoPlacement() }
            .disabled(workspace.busy || (!checking && !workspace.preview && inspection?.moves.isEmpty != false))
            .help("Command-Z or Control-Z")
    }
}

struct SimulationPane: View {
    let ask: (String) -> Void
    let available: Bool
    let motions: [String]
    let openOptions: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("Concept motion").font(.headline)
                if motions.isEmpty {
                    Text("No saved motion for this view. Ask for a use sequence when comparing moving designs.").font(.callout)
                } else {
                    Text("Pause or drag the slider to inspect each stage. The clock is shared across views.")
                        .font(.callout)
                    ForEach(motions.indices,id:\.self) { i in
                        Label(motions[i],systemImage:"play.circle").font(.callout).foregroundStyle(OutpacePalette.teal)
                    }
                }
                Button("Back to Options",action:openOptions)
                Divider()
                Text("Engineering checks").font(.headline)
                Text(available ? "Choose a check to draft a request in Chat. Review the inputs and press Send." : "Create or open an editable revision to run these checks.")
                    .foregroundStyle(.secondary)
                check("Motion & clearance", "arrow.left.and.right", "Moving parts, motion limits and minimum gap.",
                      "Use motion_case_plan and motion_run on this assembly. Show the tightest clearance and any blocked travel.")
                check("Stress & displacement", "arrow.down.to.line", "Single solid, material, fixtures and forces.",
                      "Use analysis_case_plan and analysis_run on this solid. Report stress, displacement and mesh sensitivity.")
                check("Temperature", "thermometer.medium", "Material, heat sources and cooling boundaries.",
                      "Use thermal_case_plan and thermal_run. Show peak temperature and the boundary conditions.")
                Text("Results appear in Chat and Checks. Review assumptions and solver limits before relying on a result.")
                    .font(.caption).foregroundStyle(.secondary)
            }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
        }
    }

    private func check(_ title: String, _ symbol: String, _ detail: String, _ prompt: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Divider()
            Button(title, systemImage: symbol) {
                ask("Check whether the current revision is supported. Ask for missing inputs one at a time before solving. " + prompt + " If you cannot run the solver, explain what is missing.")
            }.buttonStyle(.link).disabled(!available)
            Text(detail).font(.callout)
        }
    }
}
