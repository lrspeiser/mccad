import SwiftUI

/// The relationship belongs to the child. Creating or discarding a draft never
/// writes a new version into the parent's CAD, conversation or agent session.
struct DesignLink: Codable, Equatable {
    enum Kind: String, Codable, CaseIterable, Identifiable {
        case subsystem, prototype, final
        var id: String { rawValue }
        var label: String {
            switch self {
            case .subsystem: "Subsystem"
            case .prototype: "Prototype"
            case .final: "Final version"
            }
        }
        var icon: String {
            switch self {
            case .subsystem: "square.stack.3d.up"
            case .prototype: "wrench.and.screwdriver"
            case .final: "flag"
            }
        }
    }
    let kind: Kind
    let project: String
    let branch: String
    let run: String?
    let focus: String?
    let parentTitle: String?
    var purpose: String?
    var submittedRuns: [String]?
    var submissionID: UUID?
    var reviewGoals: AssemblyGoals?
    var parent: CADProjectKey { CADProjectKey(project:project,branch:branch) }
}

struct DesignTreeRow: Identifiable {
    let project: CADChatProject
    let depth: Int
    var id: CADProjectKey { project.id }

    static func family(_ projects:[CADChatProject], current:CADProjectKey) -> [Self] {
        let index = Dictionary(projects.map { ($0.id,$0) },uniquingKeysWith:{ a,_ in a })
        guard var root = index[current] else { return [] }
        var seen = Set<CADProjectKey>()
        while let key = root.link?.parent, let parent = index[key], seen.insert(key).inserted {
            root = parent
        }
        let children = Dictionary(grouping:projects,by:{ $0.link?.parent })
        var stack = [Self(project:root,depth:0)]
        var rows:[Self] = []
        seen.removeAll()
        while let row = stack.popLast() {
            guard seen.insert(row.id).inserted else { continue }
            rows.append(row)
            let ordered = (children[row.id] ?? []).sorted {
                let left = $0.link?.kind == .final, right = $1.link?.kind == .final
                if left != right { return !left }
                if $0.title == $1.title { return $0.id.project < $1.id.project }
                return $0.title.localizedStandardCompare($1.title) == .orderedAscending
            }
            stack.append(contentsOf:ordered.reversed().map { Self(project:$0,depth:row.depth+1) })
        }
        return rows
    }
}

struct DesignSeed: Decodable {
    let project: String
    let turn: String
    let option: CADChatOption
    var assembly: AssemblyRecord?
}

struct NewDesignThread: View {
    let parent: CADChatHistory
    let item: ReviewItem?
    let selection: String?
    let groups: [AssemblyGroup]
    let existingTitles: Set<String>
    @State private var picks: [CADProjectKey:AssemblyVersion] = [:]
    @State private var report: AssemblyReport?
    private var assembling: Bool { kind == .final && canCopy && !groups.isEmpty }
    private var ready: Bool { report?.seed != nil && report?.status == "checked" }
    private var action: String {
        guard assembling else { return "Create" }
        return ready ? "Open final candidate" : "Check fit & motion"
    }
    let create: (DesignLink.Kind,String,String?,String?,DesignSeed?) throws -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var kind: DesignLink.Kind
    init(parent:CADChatHistory,item:ReviewItem?,selection:String?,initialKind:DesignLink.Kind,
         existingTitles:Set<String> = [],groups:[AssemblyGroup] = [],
         create:@escaping (DesignLink.Kind,String,String?,String?,DesignSeed?) throws -> Void) {
        self.parent = parent
        self.item = item
        self.selection = selection
        self.groups = groups
        self.existingTitles = existingTitles
        self.create = create
        _kind = State(initialValue:initialKind)
    }
    @State private var title = ""
    @State private var copyCAD = false
    @State private var busy = false
    @State private var problem: String?
    @FocusState private var typing: Bool
    private var defaultTitle: String {
        let name = kind == .final ? parent.displayName : selection ?? parent.displayName
        switch kind {
        case .subsystem: return selection ?? ""
        case .prototype: return "Prototype " + (parent.designLink?.kind == .subsystem ? parent.displayName : name)
        case .final: return AssemblyPlan.title(for:name,existing:existingTitles)
        }
    }
    private var name: String {
        let value = title.trimmingCharacters(in:.whitespacesAndNewlines)
        return value.isEmpty ? String(defaultTitle.prefix(75)) : value
    }
    private var canCopy: Bool {
        guard let item else { return false }
        return item.projectID == parent.project && item.branch == parent.key.branch &&
            item.revision != nil && !item.iteration && !item.sample
    }

    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            Text("Add to " + parent.displayName).font(.title3.bold()).lineLimit(2)
            Picker("Design thread",selection:$kind) {
                ForEach(DesignLink.Kind.allCases,id:\.self) { k in Text(k.label).tag(k) }
            }.pickerStyle(.segmented).labelsHidden()
                .onChange(of:kind) { _, k in copyCAD = canCopy && (k != .subsystem || selection != nil) }
            TextField(defaultTitle.isEmpty ? "Subsystem name" : defaultTitle,text:$title)
                .textFieldStyle(.roundedBorder).focused($typing)
                .accessibilityIdentifier("thread-name")
            if assembling {
                AssemblyPicker(groups:groups,picks:$picks,report:report)
            } else {
                copyOptions
            }
            if let problem { Text(problem).foregroundStyle(.orange).textSelection(.enabled) }
            HStack {
                if busy {
                    ProgressView().controlSize(.small)
                    Text(assembling ? "Checking fit and motion…" : "Rebuilding the copy…")
                }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button(action) { Task { await submit() } }.keyboardShortcut(.defaultAction)
                    .disabled(name.isEmpty || name.count > 75 || (kind == .final && (!canCopy || !copyCAD)))
            }
            if kind == .final && !canCopy {
                Text("Start a final version from a saved CAD preview.").font(.caption)
            }
        }.padding(24).frame(width:assembling ? 510 : 440)
            .background(OutpacePalette.surface).preferredColorScheme(.dark)
            .disabled(busy).interactiveDismissDisabled(busy)
            .onChange(of:picks) { _,_ in report = nil; problem = nil }
            .onChange(of:title) { _,_ in report = nil; problem = nil }
            .onChange(of:kind) { _,_ in report = nil; problem = nil }
            .onChange(of:item?.id) { _,_ in report = nil; picks.removeAll() }
            .onChange(of:groups) { _,_ in report = nil; picks.removeAll() }
            .onAppear {
                typing = true
                copyCAD = canCopy && (selection != nil || kind != .subsystem)
            }
    }

    @ViewBuilder private var copyOptions: some View {
        if canCopy {
            Toggle("Start with an editable copy of the CAD in view",isOn:$copyCAD).disabled(kind == .final)
            if copyCAD, kind != .final, let selection {
                Text("Focus on \(selection). The full assembly is copied to preserve fit and connections.").font(.callout)
            }
        }
        Text(kind == .final
             ? "A separate final candidate. It does not combine other prototypes or carry over their test results."
             : "This thread has its own CAD and chat. Changes stay here and leave the parent unchanged.")
            .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
    }

    @MainActor private func submit() async {
        guard !busy else { return }
        busy = true
        problem = nil
        defer { busy = false }
        do {
            var seed:DesignSeed?
            if assembling, let item, let revision = item.revision {
                let plan = AssemblyPlan(item:item,revision:revision,parent:parent.key,title:name,groups:groups,picks:picks)
                if let checked = plan.candidate(report) {
                    seed = checked
                } else {
                    report = nil
                    report = try await plan.check()
                    return
                }
            } else if copyCAD, let item, let revision = item.revision {
                seed = try await DesignSeed.copy(item:item,revision:revision,parent:parent.key,title:name)
            }
            try create(kind,name,copyCAD ? item?.id : nil,selection,seed)
            dismiss()
        } catch { problem = error.localizedDescription }
    }
}
