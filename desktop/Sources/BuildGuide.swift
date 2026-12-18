import SwiftUI

struct BuildGuideReport: Decodable {
    struct Item: Decodable {
        let id, item, method: String
        let quantity: Int
        let occurrences: [String]
        let vendor, sku: String?
        var label: String {
            ([String(quantity) + " × " + item] + [vendor, sku].compactMap { $0 }).joined(separator: " · ")
        }
    }
    struct Instruction: Decodable {
        let items: [String]
        let route, detail: String
    }
    struct Step: Decodable {
        let title, action, check: String
        let items: [String]
    }
    struct Draft: Decodable {
        let purpose: String
        let instructions: [Instruction]
        let supplies, limits: [String]
        let steps: [Step]
    }
    let run, revision, status: String
    let stale: Bool
    let items: [Item]
    let guide: Draft?
    let overlaps: Int?
    let checks: CADChatOption.BriefReview?

    func matching(_ ids: [String]) -> [Item] {
        let keys = Set(ids)
        return items.filter { keys.contains($0.id) }
    }
    func names(_ ids: [String]) -> String {
        matching(ids).map(\.label).joined(separator: "\n")
    }
    static let routes = [("buy","Buy"), ("make","Make"), ("stock","From stock"),
                         ("reference","Tools & references"), ("review","Decide before building")]
    var openChecks: [String] {
        var result: [String] = []
        if let overlaps, overlaps > 0 { result.append("\(overlaps) CAD overlaps need review.") }
        for check in checks?.checks ?? [] where check.status != "passed" {
            result.append(check.label + " · " + check.status + "\n" + check.detail)
        }
        return result
    }
    var warnings:[String] { openChecks + (guide?.limits ?? []) }
    func text(_ title: String) -> String {
        guard let guide else { return "" }
        var lines = [title, "Draft · 1 assembly · \(status) · \(revision.prefix(10)) · \(run.prefix(8))",
                     guide.purpose, "Before you start"] + warnings
        for (key, label) in Self.routes {
            let rows = guide.instructions.filter { $0.route == key }
            if !rows.isEmpty { lines.append(label) }
            for row in rows { lines.append(names(row.items) + "\n" + row.detail) }
        }
        if !guide.supplies.isEmpty { lines += ["Additional supplies & tools"] + guide.supplies }
        lines.append("Assembly · Part counts above are totals for the entire build.")
        for (i, step) in guide.steps.enumerated() {
            lines += ["\(i + 1). " + step.title, matching(step.items).map(\.item).joined(separator: ", "),
                      step.action, "Check · " + step.check]
        }
        return lines.joined(separator: "\n\n")
    }
}

struct GuideFocus: PreferenceKey {
    static var defaultValue: String { "" }
    static func reduce(value: inout String, nextValue: () -> String) {
        let next = nextValue()
        if !next.isEmpty { value = next }
    }
}

struct BuildGuidePane: View {
    let project: CADProjectKey
    let run, title: String
    let version: Int
    let busy: Bool
    let blocked: String?
    let start: () -> Void
    let exports: () -> Void
    let displayStep: (GuideStepView?) -> Void
    @State private var report: BuildGuideReport?
    @State private var failure: String?
    @State private var page = 0
    @State private var step = 0
    @State private var marked = false

    private func read() async {
        guard !busy else { return }
        failure = nil
        do {
            let result = try await GoalMCP().buildGuide(project, run: run)
            try Task.checkCancellation()
            guard result.run == run else { throw ReviewError.invalid("Reopen this CAD result.") }
            report = result
        } catch is CancellationError { return }
        catch { if !Task.isCancelled { failure = error.localizedDescription } }
    }

    private func mark(_ report: BuildGuideReport, _ draft: BuildGuideReport.Draft) {
        marked = page == 1 && draft.steps.indices.contains(step)
        displayStep(marked ? GuideStepView(run:run,index:step,title:draft.steps[step].title,
                    items:report.matching(draft.steps[step].items)) : nil)
    }

    @ViewBuilder private func parts(_ report: BuildGuideReport, _ draft: BuildGuideReport.Draft) -> some View {
        ForEach(BuildGuideReport.routes.indices,id:\.self) { i in
            let (key, label) = BuildGuideReport.routes[i]
            let rows = draft.instructions.filter { $0.route == key }
            if !rows.isEmpty {
                DisclosureGroup("\(label) (\(rows.flatMap(\.items).count))") {
                    ForEach(rows.indices,id:\.self) { j in
                        VStack(alignment:.leading,spacing:4) {
                            Text(report.names(rows[j].items)).bold()
                            Text(rows[j].detail)
                        }.frame(maxWidth:.infinity,alignment:.leading).padding(.vertical,5)
                    }
                }
            }
        }
        if !draft.supplies.isEmpty {
            DisclosureGroup("Tools & supplies") {
                ForEach(draft.supplies.indices,id:\.self) { i in
                    Text(draft.supplies[i]).frame(maxWidth:.infinity,alignment:.leading).padding(.vertical,3)
                }
            }
        }
    }

    @ViewBuilder private func instructions(_ report: BuildGuideReport, _ draft: BuildGuideReport.Draft) -> some View {
        Picker("Guide",selection:$page) {
            Text("Parts").tag(0)
            Text("Assembly").tag(1)
            Text("Checks (\(report.openChecks.count))").tag(2)
        }.labelsHidden().pickerStyle(.segmented).onChange(of:page) { _,_ in mark(report,draft) }
        if page == 0 {
            parts(report,draft)
            Button("Start assembly · \(draft.steps.count) steps") { step = 0; page = 1 }
                .accessibilityIdentifier("make-start-assembly")
        } else if page == 1, draft.steps.indices.contains(step) {
            let row = draft.steps[step]
            HStack {
                Button("Back") { step -= 1 }.disabled(step == 0)
                Spacer()
                Menu("Step \(step+1) of \(draft.steps.count)") {
                    ForEach(draft.steps.indices,id:\.self) { i in
                        Button("\(i+1). " + draft.steps[i].title) { step = i }
                    }
                }.fixedSize()
                Spacer()
                if step+1 == draft.steps.count {
                    Button("Review checks") { page = 2 }
                } else {
                    Button("Next") { step += 1 }
                        .accessibilityIdentifier("make-next-step")
                }
            }.controlSize(.small)
            Text(row.title).font(.headline).fixedSize(horizontal:false,vertical:true)
            Text(report.matching(row.items).map(\.item).joined(separator:", "))
                .font(.caption).foregroundStyle(OutpacePalette.teal)
            Text(row.action)
            Label(row.check,systemImage:"checklist").font(.callout)
                .onChange(of:step) { _,_ in mark(report,draft) }
        } else {
            if report.openChecks.isEmpty { Text("No open CAD checks. Read the limits before building.") }
            ForEach(report.openChecks.indices,id:\.self) { i in
                Label(report.openChecks[i],systemImage:"checklist")
            }
            if !draft.limits.isEmpty {
                DisclosureGroup("Notes and limits (\(draft.limits.count))") {
                    ForEach(draft.limits.indices,id:\.self) { i in Text(draft.limits[i]).padding(.vertical,4) }
                }
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Label("Build guide",systemImage:"hammer").font(.headline)
                Spacer()
                Button("Exports",action:exports).controlSize(.small)
                if let report, report.guide != nil {
                    CopyControl("Copy build guide",text:report.text(title))
                    Menu {
                        Button("Regenerate for one assembly",action:start).disabled(blocked != nil)
                        if let blocked {Text(blocked)}
                    } label: { Image(systemName:"ellipsis.circle") }.fixedSize()
                }
            }
            if busy {
                Text("Waiting for CAD Chat to finish.").foregroundStyle(.secondary)
            } else if let failure {
                Text(failure).foregroundStyle(.orange)
                Button("Reload parts") { Task { await read() } }
            } else if let report {
                Text("Draft · 1 assembly · " + title).font(.caption).foregroundStyle(.secondary)
                if let guide = report.guide {
                    if page != 2,let first = report.warnings.first {
                        Button {page = 2} label:{
                            Label(first,systemImage:"exclamationmark.triangle")
                                .font(.caption).foregroundStyle(.orange).lineLimit(2)
                        }.buttonStyle(.plain).help(first)
                    }
                    instructions(report,guide)
                } else {
                    if report.stale { Text("The brief changed. Generate an updated guide.").foregroundStyle(.orange) }
                    Button("Generate build guide",action:start).buttonStyle(.borderedProminent)
                        .disabled(blocked != nil).accessibilityIdentifier("make-guide-generate")
                    Text(blocked ?? "\(report.items.count) parts-list entries · One chat request. No orders.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            } else { ProgressView("Reading parts…").controlSize(.small) }
        }.font(.callout).textSelection(.enabled).padding(12)
        .background(OutpacePalette.teal.opacity(0.075),in:RoundedRectangle(cornerRadius:11))
        .task(id:"\(run)-\(version)-\(busy)") {
            report = nil
            if marked { displayStep(nil); marked = false }
            page = 0; step = 0
            await read()
        }
        .preference(key:GuideFocus.self,value:report == nil ? "" : "\(run)-\(page)-\(step)")
        .onDisappear { if marked { displayStep(nil) } }
    }
}
