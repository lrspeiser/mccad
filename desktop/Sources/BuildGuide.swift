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
        let add_occurrences: [String]?
        let insert_from: String?
        let tools: [String]?
        var equipment:String {
            guard let tools else {return "Tools not specified · check before starting"}
            return tools.isEmpty ? "By hand" : tools.joined(separator:" · ")
        }
        let print_step: Bool?
        let items: [String]
    }
    struct Draft: Decodable {
        let purpose: String
        let instructions: [Instruction]
        let supplies, limits: [String]
        var kit:[String] {
            var seen=Set<String>()
            return (steps.flatMap { $0.tools ?? [] } + supplies).filter {seen.insert($0.lowercased()).inserted}
        }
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
    let partial: Bool?
    let draft_updated_at: Double?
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
        if !guide.kit.isEmpty { lines += ["Tools & supplies"] + guide.kit }
        lines.append("Assembly · Part counts above are totals for the entire build.")
        for (i, step) in guide.steps.enumerated() {
            lines += ["\(i + 1). " + step.title, stepNames(step),
                      "Tools · " + step.equipment, step.action, "Check · " + step.check]
        }
        return lines.joined(separator: "\n\n")
    }
}

struct GuidePosition: Codable, Equatable {
    let guide: String
    let step: Int
    let title: String
}

struct BuildGuidePane: View {
    let model: ReviewScene?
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
    @State private var separate: Bool?
    @State private var isolated: String?
    @State private var fileStep: Int?
    @State private var inspected: String?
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
                step = 0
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
        displayStep(marked ? report.illustration(step) : nil)
    }

    private func printer(_ report: BuildGuideReport) -> some View {
        Label(report.printerNote,systemImage:"printer")
            .font(.caption).fixedSize(horizontal:false,vertical:true)
            .foregroundStyle(report.printer_profile == nil ? Color.orange : Color.primary)
            .help(report.printer_profile?.process ?? "Select a stock profile in Bambu Studio.")
    }

    private func partFiles(_ report: BuildGuideReport, _ row: BuildGuideReport.Step?) -> some View {
        ManufacturingChooser(project:project,report:report,selection:row == nil ? selection : isolated,step:row,blocked:blocked,saveExport:saveExport,adapt:adapt,lockSelection:row != nil && isolated != nil)
    }


    private var ink: Color { OutpacePalette.teal }

    private func partTile(_ item:BuildGuideReport.Item, added:Set<String>, select:Bool) -> some View {
        let active = item.occurrences.contains(isolated ?? "")
        let new = item.occurrences.filter { added.contains($0) }
        let key = new.first ?? item.occurrences.first
        let source = [item.vendor,item.sku].compactMap{$0}.joined(separator:" · ")
        return Button {
            if !select { inspected=item.id }
            else { isolated = active ? nil : key }
        } label: {
            VStack(alignment:.leading,spacing:5) {
                MiniCanvas(model:model,keys:Set([key].compactMap{$0}),accent:Set(new),symbol:"shippingbox")
                    .frame(height:58)
                    .overlay(alignment:.topLeading) {
                        Text("\(item.quantity)×").font(.system(size:12,weight:.bold,design:.rounded))
                            .padding(.horizontal,6).padding(.vertical,3)
                            .background(.black.opacity(0.58),in:Capsule()).padding(3)
                    }
                Text(item.item).font(.system(size:12,weight:.medium)).multilineTextAlignment(.leading)
                    .fixedSize(horizontal:false,vertical:true).frame(maxWidth:.infinity,alignment:.leading)
                if !new.isEmpty {
                    Text("\(new.count) new in view").font(.caption2.bold()).foregroundStyle(ink)
                }
                if !select, !source.isEmpty {
                    Text(source).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                }
            }.padding(6)
                .background(active && select ? ink.opacity(0.13) : Color.white.opacity(0.035),in:RoundedRectangle(cornerRadius:10))
                .overlay(RoundedRectangle(cornerRadius:10).stroke(active && select ? ink : .clear,lineWidth:1.5))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(select && (key == nil || model == nil))
            .help(select && key != nil ? (active ? "Show all step parts" : "Isolate one " + item.item) : "Inspect " + item.label)
            .accessibilityLabel(item.label).accessibilityIdentifier("guide-item-" + item.id)
    }

    private func tray(_ rows:[BuildGuideReport.Item], added:Set<String>=[], selectable:Bool=false) -> some View {
        LazyVGrid(columns:[GridItem(.adaptive(minimum:108,maximum:175),spacing:8,alignment:.top)],
                  alignment:.leading,spacing:8) {
            ForEach(rows,id:\.id) { partTile($0,added:added,select:selectable) }
        }
    }

    private func partDetail(_ row:BuildGuideReport.Item,report:BuildGuideReport,draft:BuildGuideReport.Draft) -> some View {
        VStack(alignment:.leading,spacing:14) {
            Button("All parts",systemImage:"chevron.left") {inspected=nil}
            Text(row.label).font(.title2.bold()).textSelection(.enabled)
            if let key=row.occurrences.first,let model {
                let one=BuildGuideReport.Item(id:row.id,item:row.item,method:row.method,quantity:1,
                    occurrences:[key],vendor:row.vendor,sku:row.sku)
                let drawing=GuideStepView(run:run,index:step,title:row.item,items:[one],added:[key])
                GuideCanvas(model:model,step:drawing,selected:.constant(nil),separate:.constant(false))
                    .frame(height:245).id(key)
            }
            ForEach(draft.instructions.indices.filter{ draft.instructions[$0].items.contains(row.id) },id:\.self) { i in
                Text(draft.instructions[i].detail).textSelection(.enabled)
            }
            let uses=draft.steps.indices.filter{draft.steps[$0].items.contains(row.id)}
            if !uses.isEmpty {
                Text("Used in").font(.headline)
                LazyVGrid(columns:[GridItem(.adaptive(minimum:155),alignment:.topLeading)],spacing:12) {
                    ForEach(uses,id:\.self) { i in
                        let picture=report.illustration(i)
                        Button {step=i;page=1} label: {
                            VStack(alignment:.leading,spacing:4) {
                                MiniCanvas(model:model,keys:picture?.keys ?? [],accent:picture?.added ?? [],wide:true)
                                    .frame(height:86)
                                Text("Step \(i+1)").foregroundStyle(ink).bold()
                                Text(draft.steps[i].title).multilineTextAlignment(.leading).fixedSize(horizontal:false,vertical:true)
                            }
                        }.buttonStyle(.plain).accessibilityIdentifier("part-go-to-step-\(i+1)")
                    }
                }
            }
            if row.id.hasPrefix("part:"),let key=row.occurrences.first {
                Divider()
                ManufacturingChooser(project:project,report:report,selection:key,step:nil,blocked:blocked,
                    saveExport:saveExport,adapt:adapt,lockSelection:true)
            }
        }
    }

    private func parts(_ report:BuildGuideReport,_ draft:BuildGuideReport.Draft) -> some View {
        VStack(alignment:.leading,spacing:16) {
            Text("Parts for one assembly").font(.title2.bold())
            Text(draft.purpose).fixedSize(horizontal:false,vertical:true)
            ForEach(BuildGuideReport.routes.indices,id:\.self) { i in
                let (key, label) = BuildGuideReport.routes[i]
                let rows = draft.instructions.filter { $0.route == key }
                if !rows.isEmpty {
                    Text(label).font(.headline).foregroundStyle(ink)
                    ForEach(rows.indices,id:\.self) { j in
                        tray(report.matching(rows[j].items))
                        Text(rows[j].detail).fixedSize(horizontal:false,vertical:true)
                    }
                    Divider()
                }
            }
            if !draft.kit.isEmpty {
                Text("Tools & supplies").font(.headline)
                ForEach(draft.kit.indices,id:\.self) { i in
                    Label(draft.kit[i],systemImage:"wrench").fixedSize(horizontal:false,vertical:true)
                }
            }
            if report.prints {
                Text("Print steps").font(.headline)
                printer(report)
                ForEach(draft.steps.indices.filter{draft.steps[$0].print_step == true},id:\.self) { i in
                    Button("Step \(i+1) · " + draft.steps[i].title) { step=i;page=1 }
                        .accessibilityIdentifier("make-bambu-step-\(i+1)")
                }
                Button("Reload printer settings") {Task { await read() }}
            }
            partFiles(report,nil)
        }.textSelection(.enabled)
    }

    private func checks(_ report:BuildGuideReport,_ draft:BuildGuideReport.Draft) -> some View {
        VStack(alignment:.leading,spacing:14) {
            Text("Before you build").font(.title2.bold())
            if report.openChecks.isEmpty { Text("No open CAD checks. Physical fit still needs to be verified.") }
            ForEach(report.openChecks.indices,id:\.self) { i in
                Label(report.openChecks[i],systemImage:"exclamationmark.triangle").foregroundStyle(.orange)
            }
            if !draft.limits.isEmpty {
                Text("Notes and limits").font(.headline)
                ForEach(draft.limits.indices,id:\.self) { i in
                    Text(draft.limits[i]).fixedSize(horizontal:false,vertical:true)
                }
            }
            Button("Return to step \(step+1)") {page=1}.buttonStyle(.borderedProminent)
        }.textSelection(.enabled)
    }

    private func navigation(_ draft:BuildGuideReport.Draft) -> some View {
        HStack(spacing:10) {
            Button { step-=1 } label: { Image(systemName:"chevron.left").frame(height:21) }
                .disabled(step==0).accessibilityLabel("Previous step").accessibilityIdentifier("make-previous-step")
            Text("Step \(step+1) of \(draft.steps.count)").font(.headline.monospacedDigit()).foregroundStyle(ink)
            Spacer(minLength:0)
            if step+1 == draft.steps.count {
                Button("Review checks") { page=2 }
            } else {
                Button {step+=1} label: {
                    HStack {Text("Next"); Image(systemName:"chevron.right")}.frame(height:21)
                }.buttonStyle(.borderedProminent).tint(ink).foregroundStyle(Color.black)
                    .accessibilityIdentifier("make-next-step")
            }
        }.padding(.horizontal,14).padding(.vertical,8)
    }

    @ViewBuilder private func sheet(_ report:BuildGuideReport, _ row:BuildGuideReport.Step, _ picture:GuideStepView, height:CGFloat) -> some View {
        VStack(alignment:.leading,spacing:12) {
            Text(row.title).font(.system(size:21,weight:.semibold,design:.rounded))
                .fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
            if let model, !picture.keys.isEmpty {
                GuideCanvas(model:model,step:picture,selected:$isolated,
                            separate:Binding(get:{separate ?? (picture.entry != nil)},set:{separate=$0}))
                    .frame(height:max(225,min(420,height*0.41)))
                    .id(ObjectIdentifier(model))
            } else {
                Label("No modeled parts for this step",systemImage:"list.bullet").foregroundStyle(.secondary)
            }
            if row.print_step == true {printButton(report)}
            Label(row.equipment,systemImage:row.tools?.isEmpty == true ? "hand.raised" : "wrench.and.screwdriver")
                .font(.callout.weight(.medium)).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
            Text(row.action).font(.system(size:15)).lineSpacing(3)
                .fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
            HStack(alignment:.top,spacing:9) {
                Image(systemName:"checkmark.circle").font(.title3).foregroundStyle(ink)
                VStack(alignment:.leading,spacing:3) {
                    Text("Check before moving on").font(.callout.bold()).foregroundStyle(ink)
                    Text(row.check).font(.system(size:13)).lineSpacing(2)
                        .fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                }
            }.padding(11).frame(maxWidth:.infinity,alignment:.leading)
                .background(ink.opacity(0.075),in:RoundedRectangle(cornerRadius:10))
            if !picture.items.isEmpty {
                HStack {
                    Text("Parts in this step").font(.headline)
                    Spacer()
                    if picture.items.contains(where:{$0.id.hasPrefix("part:")}) {
                        Button(fileStep == step ? "Hide files" : "Part files",systemImage:"doc.on.doc") {
                            fileStep = fileStep == step ? nil : step
                        }.controlSize(.small).accessibilityIdentifier("guide-part-files")
                    }
                }
                if fileStep == step {
                    if let isolated, let part=picture.items.first(where:{$0.occurrences.contains(isolated)}),
                       part.id.hasPrefix("part:") {
                        Text(part.item).font(.callout.bold()).foregroundStyle(ink)
                        partFiles(report,row).id(isolated)
                    } else {
                        Text("Choose a pictured part to prepare its files.").foregroundStyle(ink)
                    }
                }
                tray(picture.items,added:picture.added,selectable:true)
            }
        }.frame(maxWidth:.infinity,alignment:.leading).padding(.horizontal,16).padding(.bottom,16)
    }

    @ViewBuilder private func pages(_ report:BuildGuideReport, _ draft:BuildGuideReport.Draft) -> some View {
        if page==1,let picture=report.illustration(step) {
            GeometryReader { proxy in
                let narrow=proxy.size.width<620
                let layout=narrow ? AnyLayout(VStackLayout(spacing:0)) : AnyLayout(HStackLayout(spacing:0))
                layout {
                    VStack(spacing:0) {
                        navigation(draft).disabled(preparing)
                        ScrollView {
                            sheet(report,draft.steps[step],picture,height:proxy.size.height-(narrow ? 110 : 0))
                        }.id(step)
                    }.frame(maxWidth:.infinity,maxHeight:.infinity)
                    Divider()
                    GuideSequence(report:report,steps:draft.steps,model:model,index:$step,horizontal:narrow)
                        .frame(width:narrow ? nil : 186,height:narrow ? 117 : nil)
                        .disabled(preparing)
                }
            }
        } else {
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    if page == 0,let row=report.items.first(where:{$0.id == inspected}) {
                        partDetail(row,report:report,draft:draft)
                    } else if page == 0 {parts(report,draft)}
                    else {checks(report,draft)}
                }.frame(maxWidth:.infinity,alignment:.leading).padding(16)
            }.id(inspected ?? String(page))
        }
    }

    private func tabs(_ report:BuildGuideReport) -> some View {
        HStack(spacing:10) {
            Picker("Guide",selection:$page) {
                Text("Steps").tag(1)
                Text("Parts").tag(0)
                Text("Checks (\(report.openChecks.count))").tag(2)
            }.labelsHidden().pickerStyle(.segmented).frame(maxWidth:260)
            Spacer(minLength:0)
            Button(action:exports) {Image(systemName:"folder")}.help("Project files").accessibilityLabel("Project files")
            CopyControl("Copy build guide",text:report.text(title))
            Menu {
                Button("Regenerate for one assembly",action:start).disabled(blocked != nil)
                if let blocked {Text(blocked)}
            } label: {Image(systemName:"ellipsis.circle")}.fixedSize().accessibilityLabel("Guide actions")
        }.controlSize(.small).padding(.horizontal,14).padding(.vertical,10)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:0) {
            if busy {
                ProgressView("Waiting for CAD Chat to finish…").padding()
            } else if let failure {
                Text(failure).foregroundStyle(.orange).padding()
                Button("Reload parts") {Task {await read()}}.padding()
            } else if let report {
                if let guide=report.guide {
                    tabs(report)
                    if page != 2 {
                        Button {page=2} label: {
                            HStack(spacing:6) {
                                Text(report.partial == true ? "PARTIAL DRAFT" : "DRAFT").font(.caption2.bold())
                                if let at=report.draft_updated_at {
                                    Text(Date(timeIntervalSince1970:at),style:.time)
                                    Text(String(run.prefix(8)))
                                }
                                if let first=report.warnings.first {
                                    Label(String(first.prefix(while:{$0 != "\n"})),systemImage:"exclamationmark.triangle")
                                        .lineLimit(1)
                                    Image(systemName:"chevron.right")
                                } else {Text(title).lineLimit(1)}
                                Spacer(minLength:0)
                            }.font(.caption).foregroundStyle(report.warnings.isEmpty ? Color.secondary : .orange)
                                .contentShape(Rectangle()).padding(.horizontal,14).padding(.bottom,8)
                        }.buttonStyle(.plain).help(report.warnings.first ?? "Review checks")
                    }
                    Divider()
                    pages(report,guide)
                } else {
                    ScrollView {
                        VStack(alignment:.leading,spacing:14) {
                            if report.stale { Text(report.stale_reason ?? "The brief changed. Generate an updated guide.").foregroundStyle(.orange) }
                            Button("Generate build guide",action:start).buttonStyle(.borderedProminent)
                                .disabled(blocked != nil).accessibilityIdentifier("make-guide-generate")
                            Text(blocked ?? "\(report.items.count) parts-list entries · One chat request. No orders.")
                            partFiles(report,nil)
                        }.padding()
                    }
                }
            } else {ProgressView("Reading parts…").controlSize(.small).padding()}
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .background(OutpacePalette.surface)
        .task(id:"\(run)-\(version)-\(busy)") {
            clearPlate()
            report = nil
            if marked { displayStep(nil); marked = false }
            page=1; step=0; isolated=nil; fileStep=nil; inspected=nil
            await read()
            while busy && !Task.isCancelled {
                do { try await Task.sleep(for:.seconds(5)) } catch { return }
                if let data = try? await GoalMCP().buildGuide(project,run:run), data.partial == true, !Task.isCancelled {
                    report = data
                }
            }
        }
        .onChange(of:page) { _, next in
            if next != 1 { clearPlate() }
            isolated=nil;fileStep=nil;inspected=nil
            if let report,let draft=report.guide {mark(report,draft)}
        }
        .onChange(of:step) { _, next in
            isolated=nil;fileStep=nil;inspected=nil
            clearPlate()
            guard let report,let draft=report.guide,draft.steps.indices.contains(next) else {return}
            mark(report,draft)
            if let guide = report.guide_id {
                remember(GuidePosition(guide:guide,step:next,title:draft.steps[next].title))
            }
        }
        .onDisappear { clearPlate(); if marked {displayStep(nil)} }
    }
}
