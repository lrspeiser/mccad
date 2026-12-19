import SwiftUI

/// A selection is a proposal pinned to an immutable CAD run, never an export.
struct MakePlan: Codable, Equatable {
    struct Group: Codable, Equatable {
        let name: String
        let copies: [String]
    }
    let run, revision, process: String
    let parts: [Group]
    var copies: [String] { parts.flatMap(\.copies) }
    var summary: String {
        ManufacturingChooser.title(process) + " · " + parts.map { "\($0.copies.count) × " + $0.name }.joined(separator:", ")
    }
}

struct MakePreview: View {
    static let height: CGFloat = 152
    let plan: MakePlan
    let model: ReviewScene?
    let open: () -> Void
    var body: some View {
        Button(action:open) {
            VStack(alignment:.leading,spacing:7) {
                HStack(spacing:7) {
                    ForEach(Array(plan.parts.prefix(3).enumerated()),id:\.offset) { _, group in
                        if let key = group.copies.first {
                            PartThumbnail(model:model,key:key)
                                .overlay(alignment:.topTrailing) {
                                    Text("×\(group.copies.count)").font(.caption.bold()).padding(4)
                                        .background(.black.opacity(0.66),in:Capsule()).padding(3)
                                }.help(group.name)
                        }
                    }
                    Spacer(minLength:0)
                }
                HStack {
                    Text("Choose equipment or supplier").font(.callout.weight(.medium))
                    Spacer()
                    Text("Make").bold()
                    Image(systemName:"arrow.right")
                }.foregroundStyle(OutpacePalette.teal)
            }.padding(9).background(OutpacePalette.surface,in:RoundedRectangle(cornerRadius:11))
        }.buttonStyle(.plain).accessibilityIdentifier("chat-open-make")
    }
}

struct MakePlateResult {
    struct Drawing: Decodable { let paths: [String:[[[Double]]]] }
    let receipt: ManufacturingReceipt
    let paths: [String:[[[Double]]]]
}

struct MakeBoard: View {
    let project: CADProjectKey
    let run: String
    let model: ReviewScene?
    let plan: MakePlan?
    let blocked: String?
    let busy: Bool
    let save: (ManufacturingReceipt,CADProjectKey) throws -> Void
    let adapt: (String) -> Void
    let assemble: () -> Void
    let start: () -> Void
    let showFiles: () -> Void
    enum Route: String, CaseIterable {
        case bambu = "3D print", local = "Other equipment", supplier = "Order parts"
        var icon: String { self == .bambu ? "printer" : self == .local ? "wrench.and.screwdriver" : "shippingbox" }
    }
    @State private var report: BuildGuideReport?
    @State private var route: Route?
    @State private var selected = Set<String>()
    @State private var part: String?
    @State private var error: String?
    @State private var plate: MakePlateResult?
    @State private var working = false
    @State private var task: Task<Void,Never>?
    @State private var all = false
    @State private var initial = Set<String>()
    @State private var refresh = 0
    @State private var inventory = ShopInventory(machines:[])
    @State private var editing = false
    @State private var machine: ShopMachine?
    @State private var layout: PlateLayout?
    @State private var centered: ManufacturingReceipt?
    @State private var layoutError: String?
    @State private var updating = false

    private func pickMachine(_ value: ShopMachine?) {
        machine = value
        plate = nil
        centered = nil
        layout = nil
        layoutError = nil
        error = nil
        if let value {
            route = value.process == "print" ? .bambu : value.process == "supplier" ? .supplier : .local
        }
    }
    private var devices: [ShopMachine] {
        if route == .bambu { return inventory.printers }
        return inventory.machines.filter { route == .supplier ? $0.process == "supplier" : !["supplier","print"].contains($0.process) }
    }
    private func remember(_ value:ShopMachine) {
        var next=inventory
        next.selected=value.id
        updating=true
        Task { @MainActor in
            defer { updating=false }
            do {
                try await GoalMCP().saveWorkshop(next)
                inventory=next
                pickMachine(value)
            } catch { self.error=error.localizedDescription }
        }
    }

    private var layoutKey: [String] {
        guard route == .bambu, let m = machine else { return [] }
        return [m.id,m.name,m.title] + selected.sorted()
    }

    private func updateLayout(_ data:BuildGuideReport) async {
        layout=nil
        layoutError=nil
        guard route == .bambu, let machine, (1...32).contains(selected.count) else { return }
        do {
            try await Task.sleep(for:.milliseconds(180))
            let value = try await GoalMCP().layout(project,report:data,machine:machine,copies:selected.sorted(),export:false)
            try Task.checkCancellation()
            layout=value
        } catch { if !Task.isCancelled { layoutError=error.localizedDescription } }
    }

    private func exportLayout(_ data:BuildGuideReport, _ printer:ShopMachine) {
        working=true
        let keys = selected.sorted()
        task=Task { @MainActor in
            defer { working=false }
            do {
                let result = try await GoalMCP().layout(project,report:data,machine:printer,copies:keys,export:true)
                try Task.checkCancellation()
                if let file=result.receipt {
                    centered=file
                    try save(file,project)
                }
            } catch { if !Task.isCancelled { self.error=error.localizedDescription } }
        }
    }

    private func load() async {
        error = nil
        report = nil
        do {
            async let settings = GoalMCP().workshop()
            let data = try await GoalMCP().buildGuide(project,run:run)
            let shop = try await settings
            try Task.checkCancellation()
            guard data.run == run else { throw ReviewError.invalid("Refresh this version.") }
            let valid = Set(data.items.filter{$0.id.hasPrefix("part:")}.flatMap(\.occurrences))
            if let plan {
                guard plan.revision == data.revision, plan.run == run, Set(plan.copies).isSubset(of:valid)
                else { throw ReviewError.invalid("The proposed parts changed. Ask chat to update the selection.") }
                selected = Set(plan.copies)
                part = plan.copies.first
            } else {
                let suggested = data.guide?.steps.filter{$0.print_step == true}.flatMap{$0.occurrences ?? []} ?? []
                let make = Set(data.guide?.instructions.filter{$0.route == "make"}.flatMap(\.items) ?? [])
                selected = Set(suggested).intersection(data.items.filter{make.contains($0.id)}.flatMap(\.occurrences)).intersection(valid)
                part = nil
            }
            inventory=shop
            let method = plan?.process ?? shop.active?.process ?? "print"
            route = method == "print" ? .bambu : ["supplier","bom"].contains(method) ? .supplier : .local
            let suggested = shop.active.flatMap { preferred in devices.first(where:{$0.id == preferred.id}) }
            pickMachine(suggested ?? devices.first(where:{$0.process == method}) ?? devices.first)
            initial = selected
            all = selected.isEmpty
            plate = nil
            report = data
        } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
    }

    private func slice(_ data:BuildGuideReport) {
        working = true
        error = nil
        let keys = selected.sorted()
        task = Task { @MainActor in
            defer { working = false }
            do {
                let result = try await GoalMCP().makePlate(project,report:data,copies:keys)
                try Task.checkCancellation()
                plate = result
                try save(result.receipt,project)
            } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
        }
    }

    @ViewBuilder private func routes(_ data:BuildGuideReport) -> some View {
        LazyVGrid(columns:[GridItem(.adaptive(minimum:153))],spacing:8) {
            ForEach(Route.allCases,id:\.self) { choice in
                Button {
                    route = choice
                    let match = devices.first(where:{$0.id == inventory.selected}) ?? devices.first
                    pickMachine(match)
                } label: {
                    Label(choice.rawValue,systemImage:choice.icon).fontWeight(.medium)
                        .frame(maxWidth:.infinity,minHeight:38)
                        .background(route == choice ? OutpacePalette.teal.opacity(0.17) : Color.white.opacity(0.055),in:RoundedRectangle(cornerRadius:9))
                        .overlay(RoundedRectangle(cornerRadius:9).stroke(route == choice ? OutpacePalette.teal : .clear))
                }.buttonStyle(.plain).disabled(working || updating)
            }
        }
        if !devices.isEmpty {
            Menu {
                ForEach(devices) { option in
                    Button(option.title + (option.id == "studio" ? " · Bambu Studio" : "")) { remember(option) }
                }
            } label: { Text((machine?.title ?? "Select equipment") + (machine?.id == "studio" ? " · Bambu Studio" : "")) }
                .disabled(working || updating)
        }
        if route == .bambu, machine?.id == "studio" {
            Label(data.printerNote,systemImage:"printer").font(.callout)
                .foregroundStyle(data.printer_profile == nil ? Color.orange : Color.primary)
        } else if route == .bambu {
            Text(machine == nil ? "Add a printer in My equipment." : "Centered 3MF · Review and slice on your printer.")
                .foregroundStyle(.secondary)
        } else if route == .supplier {
            Text("Choose a part for a quote or save the whole parts list. Nothing is sent.").foregroundStyle(.secondary)
        } else if route == .local {
            Text("Choose a part for a standard 3MF, CNC, sheet metal or cutting files.").foregroundStyle(.secondary)
        }
    }

    private func toggle(_ keys:[String]) {
        if Set(keys).isSubset(of:selected) { selected.subtract(keys) }
        else { selected.formUnion(keys) }
        plate = nil
        centered = nil
        error = nil
    }

    private func tile(_ row:BuildGuideReport.Item) -> some View {
        let keys = row.occurrences
        let count = selected.intersection(keys).count
        let batch = route == nil || route == .bambu
        let active = batch ? count > 0 : part.map(keys.contains) == true
        return VStack(spacing:5) {
            Button {
                if batch { toggle(keys) } else { part = keys.first }
            } label: {
                VStack(spacing:5) {
                    if let key = keys.first { PartThumbnail(model:model,key:key) }
                    Text(row.item).font(.callout.weight(.medium)).lineLimit(2)
                    Text(batch ? "\(count) of \(keys.count)" : "×\(keys.count)").font(.caption).foregroundStyle(.secondary)
                }.padding(8).frame(maxWidth:.infinity)
                    .background(active ? OutpacePalette.teal.opacity(0.09) : Color.white.opacity(0.035),in:RoundedRectangle(cornerRadius:10))
                    .overlay(RoundedRectangle(cornerRadius:10).stroke(active ? OutpacePalette.teal : .clear))
                    .overlay(alignment:.topLeading) {
                        Image(systemName:active ? "checkmark.circle.fill" : "circle").foregroundStyle(active ? OutpacePalette.teal : Color.secondary).padding(8)
                    }
            }.buttonStyle(.plain)
            if batch && keys.count > 1 {
                Menu("Choose copies") {
                    ForEach(keys,id:\.self) { key in
                        Toggle(key,isOn:Binding(get:{selected.contains(key)},set:{_ in toggle([key])}))
                    }
                }.controlSize(.small)
            }
        }
    }

    @ViewBuilder private func choices(_ data:BuildGuideReport) -> some View {
        let rows = data.items.filter{$0.id.hasPrefix("part:") && !$0.occurrences.isEmpty}
        let proposed = initial.union(selected)
        let subset = rows.filter{!proposed.isDisjoint(with:$0.occurrences)}
        HStack {
            Text(route == .local || route == .supplier ? "Choose one part" : "\(selected.count) selected").font(.headline)
            Spacer()
            if !subset.isEmpty && subset.count < rows.count {
                Button(all ? "Show selection" : "All parts (\(rows.count))") { all.toggle() }
            }
        }
        HStack(alignment:.top,spacing:12) {
            LazyVGrid(columns:[GridItem(.adaptive(minimum:132,maximum:180),alignment:.top)],alignment:.leading,spacing:12) {
                ForEach(all || subset.isEmpty ? rows : subset,id:\.id) { row in tile(row) }
            }.disabled(working)
            if route == .bambu, machine != nil, !selected.isEmpty {
                VStack(alignment:.leading,spacing:5) {
                    if let plate, let info=plate.receipt.plate {
                        PlateDrawing(parts:info.parts,paths:plate.paths,area:inventory.studio)
                    } else if let layout {
                        PlateDrawing(parts:layout.parts,paths:layout.paths,area:layout.area,proposed:true)
                    } else if let layoutError {
                        Text(layoutError).foregroundStyle(.orange)
                    } else if selected.count <= 32 {
                        ProgressView("Arranging parts…").controlSize(.small)
                    }
                }.frame(minWidth:150,maxWidth:.infinity)
            }
        }
        if route == .bambu {
            if selected.count > 32 { Text("Choose up to 32 pieces per plate.").foregroundStyle(.orange) }
            if working {
                ProgressView("Preparing your plate locally…").controlSize(.small)
            } else if let plate {
                ManufacturingFiles(receipt:plate.receipt)
            } else if let centered {
                ManufacturingFiles(receipt:centered)
            } else if let machine {
                HStack {
                    if machine.id == "studio" {
                        Button("Slice in Bambu Studio") { slice(data) }.buttonStyle(.borderedProminent)
                            .disabled(data.printer_profile == nil).accessibilityIdentifier("make-shared-plate")
                    }
                    Button("Create centered 3MF") { exportLayout(data,machine) }.disabled(layout == nil)
                }.disabled(selected.isEmpty || selected.count > 32 || busy || updating)
                Text("One plate · Nothing goes to the printer.").font(.caption).foregroundStyle(.secondary)
            }
        } else if route != nil {
            ManufacturingChooser(project:project,report:data,selection:part,step:nil,blocked:blocked,
                saveExport:save,adapt:adapt,sourcing:route == .supplier,equipment:machine).id(machine?.id ?? route?.rawValue)
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:16) {
                HStack {
                    Text("Make").font(.title2.bold())
                    Spacer()
                    Button("My equipment",systemImage:"slider.horizontal.3") { editing=true }
                        .disabled(working || updating || report == nil)
                    Button("Generated files",action:showFiles)
                    Button { refresh += 1 } label: { Image(systemName:"arrow.clockwise") }.disabled(working || updating).help("Refresh printer and parts")
                }
                if let report {
                    HStack {
                        Label("Assembly",systemImage:"wrench.and.screwdriver").font(.headline)
                        Spacer()
                        if let draft = report.guide {
                            Button("Start · \(draft.steps.count) steps",action:assemble)
                        } else {
                            Button("Create instructions in chat",action:start).disabled(blocked != nil || busy)
                                .help(blocked ?? "Generate steps for this CAD version")
                        }
                    }
                    if report.guide == nil, let blocked, !busy {
                        Text(blocked).font(.caption).foregroundStyle(.secondary)
                    }
                    Divider()
                    Text("How will you make it?").font(.headline)
                    routes(report)
                    choices(report).task(id:layoutKey) { await updateLayout(report) }
                } else if error == nil { ProgressView("Reading parts…") }
                if let error { Text(error).foregroundStyle(.orange).textSelection(.enabled) }
            }.padding(20).frame(maxWidth:.infinity,alignment:.leading)
        }.background(Color(red:0.075,green:0.113,blue:0.137))
            .task(id:refresh) { await load() }
            .sheet(isPresented:$editing) {
                EquipmentEditor(draft:inventory) { shop in
                    inventory=shop
                    pickMachine(shop.active ?? shop.printers.first)
                }
            }
            .onDisappear { task?.cancel() }
    }
}
