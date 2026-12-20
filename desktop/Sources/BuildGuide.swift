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
    struct Printer: Codable {
        let printer, process, filament, infill: String
        let nozzle_mm, layer_mm: Double
        let walls: Int
        let supports: Bool
        var summary: String {
            let machine = printer.components(separatedBy:" \(nozzle_mm) nozzle").first ?? printer
            return "\(machine) · \(filament.components(separatedBy:" @").first ?? filament) · \(nozzle_mm) mm nozzle"
        }
        var settings: String {
            String(format:"%.2f mm layers",layer_mm) + " · \(walls) walls · \(infill) infill · supports " + (supports ? "on" : "off")
        }
    }
    struct Step: Decodable {
        let title, action, check: String
        let occurrences: [String]?
        let print_step: Bool?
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
    let stale_reason: String?
    let materials: [PartMaterial]?
    let materials_stale: Bool?
    let printer_profile: Printer?
    var prints: Bool { guide?.steps.contains { $0.print_step == true } == true }
    var printerNote: String {
        guard let p = printer_profile else { return "Confirm the printer settings in Bambu Studio. No supported saved profile found." }
        return p.summary + "\n" + p.settings
    }
    let items: [Item]
    let guide: Draft?
    let guide_id: String?
    let overlaps: Int?
    let checks: CADChatOption.BriefReview?

    func matching(_ ids: [String]) -> [Item] {
        let keys = Set(ids)
        return items.filter { keys.contains($0.id) }
    }
    func stepItems(_ step: Step) -> [Item] {
        let selected = Set(step.occurrences ?? [])
        return matching(step.items).compactMap { row in
            guard !row.occurrences.isEmpty else { return row }
            guard step.occurrences != nil else { return row.occurrences.count == 1 ? row : nil }
            let parts = row.occurrences.filter { selected.contains($0) }
            guard !parts.isEmpty else { return nil }
            return Item(id:row.id, item:row.item, method:row.method, quantity:parts.count,
                        occurrences:parts, vendor:row.vendor, sku:row.sku)
        }
    }
    func stepNames(_ step: Step) -> String {
        stepItems(step).map { $0.quantity > 1 ? "\($0.quantity) × \($0.item)" : $0.item }.joined(separator:", ")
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
            lines += ["\(i + 1). " + step.title, stepNames(step),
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

struct GuidePosition: Codable, Equatable {
    let guide: String
    let step: Int
    let title: String
}

struct BuildGuidePane: View {
    let project: CADProjectKey
    let run, title: String
    let version: Int
    let busy: Bool
    let blocked: String?
    let selection: String?
    let saveExport: (ManufacturingReceipt, CADProjectKey) throws -> Void
    let adapt: (String) -> Void
    let start: () -> Void
    let exports: () -> Void
    let position: GuidePosition?
    let remember: (GuidePosition) -> Void
    let displayStep: (GuideStepView?) -> Void
    @State private var report: BuildGuideReport?
    @State private var failure: String?
    @State private var page = 0
    @State private var step = 0
    @State private var marked = false
    @State private var choosingPrintStep = false
    @State private var preparing = false
    @State private var plate: PreparedPlate?
    @State private var plateError: String?
    @State private var preparation: Task<Void,Never>?

    private func clearPlate() {
        preparation?.cancel()
        preparation = nil
        preparing = false
        plate = nil
        plateError = nil
    }

    private func startPrintingPreview(_ report: BuildGuideReport, index: Int) {
        choosingPrintStep = false
        step = index
        page = 1
        openPlate(report,index:index)
    }

    private func openPlate(_ report: BuildGuideReport, index: Int) {
        guard !preparing, !busy, let guideID = report.guide_id,
              let draft = report.guide, draft.steps.indices.contains(index),
              draft.steps[index].print_step == true else { return }
        clearPlate()
        preparing = true
        preparation = Task { @MainActor in
            defer { if !Task.isCancelled { preparing = false } }
            do {
                let result = try await GoalMCP().printStep(project,run:run,guideID:guideID,step:index+1)
                try Task.checkCancellation()
                guard self.report?.guide_id == guideID, page == 1, step == index, !busy else {return}
                plate = result
                try await ManufacturingReceipt.openStudio(result.url)
            } catch is CancellationError { return }
            catch { if !Task.isCancelled { plateError = error.localizedDescription } }
        }
    }

    @ViewBuilder private func printButton(_ report: BuildGuideReport) -> some View {
        printer(report)
        if preparing {
            HStack {
                ProgressView().controlSize(.small)
                Text("Orienting and slicing locally…")
                Button("Cancel",action:clearPlate).controlSize(.small)
            }
        } else {
            HStack {
                Button { openPlate(report, index:step) } label: {
                    Label("Open in Bambu Studio",systemImage:"arrow.up.right.square")
                }.buttonStyle(.borderedProminent)
                    .disabled(report.printer_profile == nil || report.guide_id == nil || busy)
                    .accessibilityIdentifier("make-open-bambu")
                if let plate {
                    Button("Show files") { NSWorkspace.shared.activateFileViewerSelecting([plate.url]) }
                }
            }
            if let plateError {
                Text(plateError).foregroundStyle(.orange)
                Button("Reload Make") { Task { clearPlate(); page=0; await read() } }
            } else if let plate {
                Text("\(plate.total_time) · \(plate.grams.formatted()) g · \(plate.bed)")
                    .font(.caption).foregroundStyle(OutpacePalette.teal)
                ForEach(plate.warnings.indices,id: \.self) { index in
                    let warning = plate.warnings[index]
                    Label(warning == "bed_temperature_too_high_than_filament"
                          ? "Bambu flagged a high bed temperature for this filament. Check before printing."
                          : "Bambu warning · " + warning.replacingOccurrences(of:"_",with:" "),
                          systemImage:"exclamationmark.triangle")
                        .font(.caption).foregroundStyle(.orange)
                        .fixedSize(horizontal:false,vertical:true)
                }
            } else {
                Text("Opens a sliced 3MF for review. Nothing is sent to the printer.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func read() async {
        guard !busy else { return }
        failure = nil
        do {
            let result = try await GoalMCP().buildGuide(project, run: run)
            try Task.checkCancellation()
            guard result.run == run else { throw ReviewError.invalid("Reopen this CAD result.") }
            report = result
            if let draft = result.guide {
                if let position, position.guide == result.guide_id, draft.steps.indices.contains(position.step) {
                    step = position.step
                }
                mark(result,draft)
            }
        } catch is CancellationError { return }
        catch { if !Task.isCancelled { failure = error.localizedDescription } }
    }

    private func mark(_ report: BuildGuideReport, _ draft: BuildGuideReport.Draft) {
        marked = page == 1 && draft.steps.indices.contains(step)
        displayStep(marked ? GuideStepView(run:run,index:step,title:draft.steps[step].title,
                    items:report.stepItems(draft.steps[step])) : nil)
    }

    private func printer(_ report: BuildGuideReport) -> some View {
        Label(report.printerNote,systemImage:"printer")
            .font(.caption).fixedSize(horizontal:false,vertical:true)
            .foregroundStyle(report.printer_profile == nil ? Color.orange : Color.primary)
            .help(report.printer_profile?.process ?? "Select a stock profile in Bambu Studio.")
    }

    private func partFiles(_ report: BuildGuideReport, _ row: BuildGuideReport.Step?) -> some View {
        ManufacturingChooser(project:project,report:report,selection:selection,step:row,blocked:blocked,saveExport:saveExport,adapt:adapt)
    }

    @ViewBuilder private func parts(_ report: BuildGuideReport, _ draft: BuildGuideReport.Draft) -> some View {
        if report.prints {
          DisclosureGroup("Optional · Bambu Studio") {
            printer(report)
            if report.printer_profile != nil, report.guide_id != nil {
                let indices = draft.steps.indices.filter { draft.steps[$0].print_step == true }
                Button {
                    if indices.count == 1, let index = indices.first {
                        startPrintingPreview(report, index:index)
                    } else {
                        choosingPrintStep.toggle()
                    }
                } label: {
                    HStack {
                        Label("Open in Bambu Studio",systemImage:"printer")
                        if indices.count > 1 {
                            Image(systemName:choosingPrintStep ? "chevron.up" : "chevron.down")
                        }
                    }
                }.accessibilityIdentifier("make-bambu-steps")
                if choosingPrintStep {
                    ForEach(indices,id: \.self) { i in
                        Button("Step \(i+1) · " + draft.steps[i].title) {
                            startPrintingPreview(report, index:i)
                        }.buttonStyle(.link).multilineTextAlignment(.leading)
                            .fixedSize(horizontal:false,vertical:true)
                            .accessibilityIdentifier("make-bambu-step-\(i+1)")
                    }
                }
            } else {
                Button("Reload printer settings") { Task { await read() } }
            }
          }
        }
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
            }.controlSize(.small).disabled(preparing)
            Text(row.title).font(.headline).fixedSize(horizontal:false,vertical:true)
            Text(report.stepNames(row))
                .font(.caption).foregroundStyle(OutpacePalette.teal)
            if report.stepItems(row).contains(where:{$0.id.hasPrefix("part:")}) {
                DisclosureGroup("Part files") { partFiles(report, row).id(step) }
            }
            if row.print_step == true {
                DisclosureGroup("Optional · Slice in Bambu Studio") { printButton(report) }
            }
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
                Button("Project files",action:exports).controlSize(.small)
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
                if page == 0 {
                    partFiles(report,nil)
                    Divider()
                }
                if let guide = report.guide {
                    if page != 2,let first = report.warnings.first {
                        Button {page = 2} label:{
                            Label(first,systemImage:"exclamationmark.triangle")
                                .font(.caption).foregroundStyle(.orange).lineLimit(2)
                        }.buttonStyle(.plain).help(first)
                    }
                    instructions(report,guide)
                } else {
                    if report.stale { Text(report.stale_reason ?? "The brief changed. Generate an updated guide.").foregroundStyle(.orange) }
                    Button("Generate build guide",action:start).buttonStyle(.borderedProminent)
                        .disabled(blocked != nil).accessibilityIdentifier("make-guide-generate")
                    Text(blocked ?? "\(report.items.count) parts-list entries · One chat request. No orders.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            } else { ProgressView("Reading parts…").controlSize(.small) }
        }.font(.callout).textSelection(.enabled).padding(12)
        .background(OutpacePalette.teal.opacity(0.075),in:RoundedRectangle(cornerRadius:11))
        .task(id:"\(run)-\(version)-\(busy)") {
            clearPlate()
            report = nil
            if marked { displayStep(nil); marked = false }
            page = 1; step = 0; choosingPrintStep = false
            await read()
        }
        .preference(key:GuideFocus.self,value:report == nil ? "" : "\(run)-\(page)-\(step)")
        .onChange(of:page) { _, next in if next != 1 { clearPlate() } }
        .onChange(of:step) { _, next in
            if !preparing { clearPlate() }
            if let guide = report?.guide_id, let draft = report?.guide, draft.steps.indices.contains(next) {
                remember(GuidePosition(guide:guide,step:next,title:draft.steps[next].title))
            }
        }
        .onDisappear { clearPlate(); if marked { displayStep(nil) } }
    }
}
