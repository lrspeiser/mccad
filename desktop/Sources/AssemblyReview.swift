import SwiftUI

struct AssemblyGoals: Codable, Equatable {
    struct Gap: Codable, Equatable {
        let first, second: String
        let minimum_mm: Double
    }
    struct Target: Codable, Equatable {
        let occurrence, axis: String
        let target_mm, tolerance_mm: Double
    }
    let goal: String
    let interfaces: [String]
    let targets: [Target]
    let clearances: [Gap]
}

struct CandidateReview: Codable {
    struct Role: Codable, Identifiable {
        let subsystem, title, owner, goal, decision, reason: String
        let changes: [String]
        let canDecide: Bool
        var id: String { subsystem }
    }
    let project, branch, candidate, revision, run, status: String
    let version: Int
    let roles: [Role]
    let canApprove: Bool
    let problem: String?
    var request: JSONObject {
        ["project":project,"candidate":candidate,"revision":revision,"version":version]
    }
    var label: String {
        switch status {
        case "held": return "Changes requested"
        case "approved": return "Approved assembly"
        case "superseded": return "Previous approval"
        case "stale": return "Check versions again"
        case "ready": return "Ready for approval"
        default: return "Review requested"
        }
    }
}

/// A local submission only exposes this version to the parent picker on this Mac.
struct DraftSubmission: View {
    @ObservedObject var chat: CADChatState
    let context: AssemblyChatContext
    @State private var expanded = false
    @State private var goal = ""
    @State private var part = ""
    @State private var neighbor = ""
    @State private var gap = ""
    @State private var axis = "x"
    @State private var target = ""
    @State private var error: String?
    private var link: DesignLink? { chat.history.designLink }
    private var submitted: Bool { link?.submittedRuns?.contains(context.item.id) ?? false }

    private func load() {
        let rules = link?.reviewGoals
        goal = rules?.goal ?? link?.purpose ?? ""
        part = rules?.interfaces.first ?? context.focus ?? ""
        neighbor = rules?.clearances.first?.second ?? ""
        gap = rules?.clearances.first.map { String($0.minimum_mm) } ?? ""
        target = rules?.targets.first.map { String($0.target_mm) } ?? ""
        axis = rules?.targets.first?.axis ?? "x"
        error = nil
    }

    private func submit() {
        let text = goal.trimmingCharacters(in:.whitespacesAndNewlines)
        var gaps = [AssemblyGoals.Gap]()
        var targets = [AssemblyGoals.Target]()
        guard !text.isEmpty, text.count <= 1000 else { error = "Add a short design goal first."; return }
        if !gap.isEmpty || !neighbor.isEmpty {
            guard part != neighbor, context.parts.contains(part), context.parts.contains(neighbor),
                  let mm = Double(gap), mm > 0, mm <= 5000 else {
                error = "Pick two different parts and a positive gap in mm."; return
            }
            gaps = [.init(first:part,second:neighbor,minimum_mm:mm)]
        }
        if !target.isEmpty {
            guard context.parts.contains(part), let mm = Double(target), mm.isFinite else {
                error = "Choose a part and enter a coordinate in mm."; return
            }
            targets = [.init(occurrence:part,axis:axis,target_mm:mm,tolerance_mm:0)]
        }
        save(AssemblyGoals(goal:text,interfaces:part.isEmpty ? [] : [part],targets:targets,clearances:gaps))
    }

    private func save(_ constraints: AssemblyGoals?) {
        do {
            try chat.submitSubsystem(owner:context.owner,run:context.item.id,goals:constraints)
            expanded = false
            error = nil
        } catch { self.error = error.localizedDescription }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            HStack {
                Label(submitted ? "Submitted for review" : "Private draft",
                      systemImage:submitted ? "checkmark.circle" : "lock")
                Spacer()
                Button(expanded ? "Close" : submitted ? "Review goal" : "Submit version") {
                    load()
                    expanded.toggle()
                }.accessibilityIdentifier("assembly-submission")
            }
            if expanded {
                Text("This version replaces your last submission in the parent’s picker on this Mac. Your chat stays here.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                TextField("What must still work?",text:$goal,axis:.vertical).lineLimit(1...3)
                HStack {
                    Picker("Protect",selection:$part) {
                        Text("Any part").tag("")
                        ForEach(context.parts,id:\.self) { Text($0).tag($0) }
                    }
                }
                if !part.isEmpty {
                    HStack {
                        Picker("Gap to",selection:$neighbor) {
                            Text("Optional").tag("")
                            ForEach(context.parts.filter{$0 != part},id:\.self) { Text($0).tag($0) }
                        }
                        TextField("Min mm",text:$gap).frame(width:78)
                    }
                    HStack {
                        Text("Part origin")
                        Picker("Axis",selection:$axis) {
                            ForEach(["x","y","z"],id:\.self) { Text($0.uppercased()).tag($0) }
                        }.labelsHidden().pickerStyle(.segmented).frame(maxWidth:120)
                        TextField("Target mm",text:$target)
                    }
                }
                HStack {
                    if submitted { Button("Withdraw") { save(nil) } }
                    Spacer()
                    Button("Submit for review",action:submit).buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("assembly-submit")
                }
            }
            if let error { Text(error).foregroundStyle(.orange) }
        }.font(.callout)
        .onChange(of:part) { old,new in
            if old != new && new.isEmpty { gap = ""; neighbor = ""; target = "" }
        }
    }
}

struct CandidateCard: View {
    @ObservedObject var chat: CADChatState
    let original: CandidateReview
    let visibleRun: String?
    let select: (String,CADIteration?) -> Void
    @State private var updated: CandidateReview?
    @State private var expanded = true
    @State private var roleID = ""
    @State private var note = ""
    @State private var busy = false
    @State private var error: String?
    @State private var confirm = false
    @State private var fresh = false
    private var review: CandidateReview { updated ?? original }
    private var active: CandidateReview.Role? { review.roles.first { $0.id == roleID } ?? review.roles.first }
    private var count: Int { review.roles.filter { $0.decision == "accept" }.count }

    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            HStack {
                Button { expanded.toggle() } label: {
                    Label(review.label + " · \(count)/\(review.roles.count)",
                          systemImage:expanded ? "chevron.down" : "chevron.right")
                }.buttonStyle(.plain).font(.headline)
                Spacer()
                Button("Refresh",systemImage:"arrow.clockwise") { perform() }.labelStyle(.iconOnly)
            }
            if visibleRun != review.run {
                Button("Show checked CAD") { select(review.run,nil) }
            } else if let problem = review.problem {
                Text(problem).foregroundStyle(.orange)
            } else if expanded, let role = active {
                Picker("Subsystem",selection:Binding(get:{role.id},set:{roleID=$0;note=""})) {
                    ForEach(review.roles) { row in
                        Text(row.title + " · " + row.decision.capitalized).tag(row.id)
                    }
                }.labelsHidden()
                ScrollView {
                    VStack(alignment:.leading,spacing:5) {
                        Text(role.goal).bold()
                        ForEach(Array(role.changes.enumerated()),id:\.offset) { _,s in Text(s) }
                        if !role.reason.isEmpty { Text(role.reason).foregroundStyle(.secondary) }
                    }.frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)
                }.frame(maxHeight:112)
                if role.canDecide && fresh {
                    TextField("Reason for this decision",text:$note,axis:.vertical).lineLimit(1...3)
                    HStack {
                        Button("Hold") { perform("hold") }.accessibilityIdentifier("assembly-hold")
                        Button("Accept change") { perform("accept") }.accessibilityIdentifier("assembly-accept")
                    }.disabled(note.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                }
            }
            if review.canApprove && visibleRun == review.run && fresh {
                Button("Approve assembly") { confirm=true }.buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("assembly-approve")
                    .confirmationDialog("Approve this snapshot on this Mac?",isPresented:$confirm) {
                        Button("Approve this version") { perform("approve") }
                    } message: {
                        Text("Keep this as the approved assembly. The source designs stay unchanged. Physical operation still needs testing.")
                    }
            }
            if let error { Text(error).foregroundStyle(.orange).textSelection(.enabled) }
        }.font(.callout).padding(12).background(OutpacePalette.teal.opacity(0.06))
            .disabled(busy).task(id:original.candidate) { perform() }
    }

    private func perform(_ action:String? = nil) {
        guard !busy else { return }
        let before = review, key = chat.history.key
        var tool = "assembly_candidates"
        var payload: JSONObject = ["project":before.project,"candidate":before.candidate]
        let title = active?.title ?? ""
        if let action {
            guard fresh, visibleRun == before.run else { return }
            payload = before.request
            if action == "approve" { tool = "assembly_promote" }
            else if let role = active {
                tool = "assembly_decide"
                payload["subsystem"] = role.id
                payload["decision"] = action
                payload["reason"] = note
            } else { return }
        }
        busy = true
        error = nil
        Task { @MainActor in
            defer { busy = false }
            do {
                let value = try await GoalMCP().candidate(tool,payload)
                guard chat.history.key == key, value.candidate == before.candidate else { return }
                updated = value
                if action == nil && roleID.isEmpty {
                    roleID = value.roles.first(where:{$0.decision == "hold"})?.id ?? value.roles.first(where:{$0.decision == "pending"})?.id ?? ""
                    if value.status == "approved" { expanded = false }
                }
                fresh = true
                if let action {
                    try chat.recordDecision(value,action:action,title:title,note:note)
                    note = ""
                    if action == "accept", let next = value.roles.first(where:{$0.decision != "accept"}) { roleID = next.id }
                }
            } catch {
                fresh = false
                self.error = error.localizedDescription
            }
        }
    }
}
