import SwiftUI

enum BedMode: String, Decodable, CaseIterable {
    case home, commercial
    var name: String { self == .home ? "Home prototyping" : "Commercial manufacturing" }
}

struct BedResult: Codable, Equatable {
    struct Cost: Codable, Equatable {
        let home_minor, commercial_minor, material_minor, filament_per_kg_minor: Int
        let setup_minor, labor_minor, operator_minutes, operator_hourly_minor: Int
        let machine_minor, machine_hourly_minor: Int
        func price(_ mode: BedMode) -> Int { mode == .home ? home_minor : commercial_minor }
    }
    let run, printer, filament, bed, infill, total_time, print_time: String
    let grams, metres, layer_mm, slicing_seconds: Double
    let seconds, layers, walls: Int
    let support: Bool
    let parts: [String]
    let paths: [String:[[[Double]]]]
    let cost: Cost
    var area: BedArea?
}

extension ProductionPlan {
    var printableKeys: Set<String> { Set(parts.filter { $0.has_stl == true }.flatMap(\.occurrences)) }
    var suggestedBed: Set<String> {
        Set(parts.filter { part in
            part.has_stl == true && part.routes.contains { $0.id == "make" && $0.sketch == "print" }
        }.flatMap(\.occurrences))
    }
}

@MainActor
extension ProjectPartsState {
    func resetBed() {
        showBed = false
        bedMode = .home
        updateBed([])
    }
    func updateBed(_ keys: Set<String>) {
        bedTicket = UUID()
        savedBedID = nil
        bedItems = keys
        bedResult = nil
        bedError = nil
        slicing = false
    }
    func openBed(_ mode: BedMode, keys: Set<String>) {
        if keys != bedItems { updateBed(keys) }
        bedMode = mode
        showBed = true
    }
    func slicePlate() {
        guard let plan, !slicing, (1...32).contains(bedItems.count),
              bedItems.isSubset(of:plan.printableKeys) else { return }
        updateBed(bedItems)
        slicing = true
        let ticket = bedTicket, run = plan.run, keys = bedItems.sorted()
        Task {
            do {
                let data = try await DesktopWorkflowCommand.run([
                    "action":"print_bed", "run":run, "occurrences":keys
                ])
                guard ticket == bedTicket else { return }
                let result = try JSONDecoder().decode(BedResult.self, from:data)
                guard result.run == run, result.parts.sorted() == keys else {
                    throw ReviewError.invalid("The plate changed. Slice the selected parts again.")
                }
                bedResult = result
            } catch {
                guard ticket == bedTicket else { return }
                bedError = error.localizedDescription
            }
            slicing = false
        }
    }
    var bedSnapshot: JSONObject {
        var data: JSONObject = ["cost_mode":bedMode.rawValue, "slicing":slicing, "quantity":1,
            "bed_occurrences":bedItems.sorted(), "cad_changed":false, "currency":"USD"]
        if let result = bedResult {
            data["seconds"] = result.seconds
            data["grams"] = result.grams
            data["home_minor"] = result.cost.home_minor
            data["commercial_minor"] = result.cost.commercial_minor
            data["bed_cost_minor"] = result.cost.price(bedMode)
        }
        if let bedError { data["error"] = bedError }
        return data
    }
}

struct BedPicker: View {
    @ObservedObject var state: ProjectPartsState
    let plan: ProductionPlan
    let swatch: (String) -> NSColor?

    var body: some View {
        Text("One plate · \(state.bedItems.count) selected").font(.headline)
        HStack {
            Button("Suggested") { state.updateBed(plan.suggestedBed) }
            Button("Clear") { state.updateBed([]) }
        }.controlSize(.small).disabled(state.slicing)
        ForEach(plan.parts) { part in
            ForEach(part.occurrences,id:\.self) { key in
                Toggle(isOn:Binding(get:{ state.bedItems.contains(key) }, set:{ checked in
                    state.updateBed(checked ? state.bedItems.union([key]) : state.bedItems.subtracting([key]))
                })) {
                    HStack(spacing:5) {
                        if let color = swatch(key) {
                            RoundedRectangle(cornerRadius:2).fill(Color(nsColor:color)).frame(width:10,height:10)
                        }
                        VStack(alignment:.leading,spacing:2) {
                            Text(part.name)
                            if part.count > 1 { Text(key).font(.caption) }
                            if part.has_stl != true { Text("No STL").font(.caption) }
                            else if !plan.suggestedBed.contains(key) {
                                Text("Shape study only").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }.toggleStyle(.checkbox).disabled(part.has_stl != true || state.slicing)
            }
        }
    }
}

struct PlateDrawing: View {
    let parts: [String]
    let paths: [String:[[[Double]]]]
    var plan: ProductionPlan?
    var area: BedArea?
    var proposed = false
    private let palette: [Color] = [OutpacePalette.teal, Color(red:0.89,green:0.72,blue:0.48),
                                   Color(red:0.52,green:0.72,blue:0.92)]
    private var points: [[Double]] { paths.values.flatMap { $0.flatMap { $0 } } }
    var body: some View {
        let xy = points
        if !xy.isEmpty && parts.allSatisfy({ paths[$0]?.isEmpty == false }) {
            Canvas { ctx, size in
                let xs = xy.map { $0[0] }, ys = xy.map { $0[1] }
                let x0 = area == nil ? xs.min()! : 0
                let y0 = area == nil ? ys.min()! : 0
                let x1 = area?.width ?? xs.max()!
                let y1 = area?.depth ?? ys.max()!
                let scale = min((size.width-32)/max(1,x1-x0), (size.height-32)/max(1,y1-y0))
                func point(_ p: [Double]) -> CGPoint {
                    CGPoint(x:size.width/2 + (p[0]-(x0+x1)/2)*scale,
                            y:size.height/2 - (p[1]-(y0+y1)/2)*scale)
                }
                let rect = CGRect(origin:point([x0,y1]),size:CGSize(width:(x1-x0)*scale,height:(y1-y0)*scale))
                ctx.fill(Path(rect),with:.color(.white.opacity(0.05)))
                ctx.stroke(Path(rect),with:.color(.white.opacity(0.49)),lineWidth:1.4)
                ctx.clip(to:Path(rect))
                if let area, area.exclude.count > 2 {
                    var exclusion = Path()
                    exclusion.addLines(area.exclude.map(point))
                    exclusion.closeSubpath()
                    ctx.fill(exclusion,with:.color(.orange.opacity(0.45)))
                }
                var grid = Path()
                for i in stride(from:0.0,to:max(rect.width,rect.height),by:max(8,10*scale)) {
                    grid.move(to:CGPoint(x:rect.minX+i,y:0)); grid.addLine(to:CGPoint(x:rect.minX+i,y:size.height))
                    grid.move(to:CGPoint(x:0,y:rect.minY+i)); grid.addLine(to:CGPoint(x:size.width,y:rect.minY+i))
                }
                ctx.stroke(grid,with:.color(.white.opacity(0.07)),lineWidth:0.7)
                for (i,key) in parts.enumerated() {
                    var path = Path()
                    for line in paths[key] ?? [] where line.count > 1 {
                        path.addLines(line.map(point))
                        path.closeSubpath()
                    }
                    let color = palette[i % palette.count]
                    ctx.fill(path,with:.color(color.opacity(0.5)),style:FillStyle(eoFill:true))
                    ctx.stroke(path,with:.color(color),lineWidth:1.5)
                }
            }.frame(height:area == nil ? 180 : 252).background(Color.black.opacity(0.22),in:RoundedRectangle(cornerRadius:9))
            Text((proposed ? "Centered footprints" : "Sliced first layer") + " · " + (area?.label ?? "Zoomed"))
                .font(.caption).foregroundStyle(.secondary)
            if let area, !area.exclude.isEmpty {
                Label("Reserved area",systemImage:"square.fill").font(.caption).foregroundStyle(.orange)
            }
            LazyVGrid(columns:[GridItem(.adaptive(minimum:137),alignment:.leading)]) {
                ForEach(parts.indices,id:\.self) { i in
                    let key = parts[i]
                    let part = plan?.part(key)
                    HStack(spacing:5) {
                        Circle().fill(palette[i % palette.count]).frame(width:8,height:8)
                        Text(part?.count == 1 ? part?.name ?? key : key)
                    }.font(.caption)
                }
            }
        }
    }
}

struct PrintBedView: View {
    @ObservedObject var state: ProjectPartsState
    let plan: ProductionPlan
    let publish: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:12) {
                HStack {
                    Button("Parts",systemImage:"chevron.left") { state.showBed = false; publish() }
                    Text("Shared print bed").font(.title3.bold())
                    Spacer()
                    Button(state.bedResult == nil ? "Slice selected parts" : "Slice again") {
                        state.slicePlate()
                    }.buttonStyle(.borderedProminent)
                        .disabled(state.slicing || !(1...32).contains(state.bedItems.count))
                }
                Text("One plate · \(state.bedItems.count) pieces · CAD and order estimates unchanged")
                    .foregroundStyle(.secondary)
                HStack(spacing:10) {
                    ForEach(BedMode.allCases,id:\.self) { mode in
                        let active = mode == state.bedMode
                        Button { state.bedMode = mode } label: {
                            VStack(alignment:.leading,spacing:5) {
                                Label(mode.name,systemImage:active ? "checkmark.circle.fill" : "circle")
                                    .font(.headline).foregroundStyle(active ? OutpacePalette.teal : .primary)
                                Text(dollars(state.bedResult?.cost.price(mode))).font(.title.bold()).monospacedDigit()
                                Text(mode == .home ? "Filament only" : "Filament + setup + handling")
                                    .font(.caption).foregroundStyle(.secondary)
                            }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
                                .background((active ? OutpacePalette.teal : Color.secondary).opacity(0.1),in:RoundedRectangle(cornerRadius:10))
                                .overlay(RoundedRectangle(cornerRadius:10).stroke(active ? OutpacePalette.teal : Color.secondary.opacity(0.25)))
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                    }
                }
                if !state.bedItems.isSubset(of:plan.suggestedBed) {
                    Text("Includes parts outside the suggested print list. Check material and function before use.").foregroundStyle(.orange)
                }
                if state.slicing {
                    ProgressView("Arranging and slicing in Bambu Studio…").controlSize(.small)
                } else if let r = state.bedResult {
                    details(r)
                } else {
                    if let error = state.bedError { Text(error).foregroundStyle(.orange) }
                    Text("Select 1–32 pieces in the sidebar. Bambu Studio arranges them together with your saved stock printer, process and first filament. Only one plate is priced.")
                    Text("Slicing runs locally. Nothing is sent to a printer.").foregroundStyle(.secondary)
                }
            }.padding(16).frame(maxWidth:.infinity,alignment:.leading)
        }.textSelection(.enabled)
            .onAppear { publish() }
            .onChange(of:state.slicing) { _,_ in publish() }
            .onChange(of:state.bedItems) { _,_ in publish() }
            .onChange(of:state.bedMode) { _,_ in publish() }
    }

    @ViewBuilder private func details(_ r: BedResult) -> some View {
        let cost = r.cost
        HStack {
            Text(r.total_time).font(.title2.bold())
            Text("estimated print").foregroundStyle(.secondary)
            Spacer()
            Text(String(format:"%.2f g · %.2f m",r.grams,r.metres)).font(.headline)
        }
        PlateDrawing(parts:r.parts,paths:r.paths,plan:plan,area:r.area)
        Divider()
        LabeledContent("Filament at \(dollars(cost.filament_per_kg_minor))/kg",value:dollars(cost.material_minor))
        if state.bedMode == .commercial {
            LabeledContent("One setup",value:dollars(cost.setup_minor))
            LabeledContent("Handling · \(cost.operator_minutes) min at \(dollars(cost.operator_hourly_minor))/h",value:dollars(cost.labor_minor))
            LabeledContent("Machine charge at \(dollars(cost.machine_hourly_minor))/h",value:dollars(cost.machine_minor))
        }
        Text("Screening estimate only. Excludes power, failures, finishing, tax and shipping.").font(.caption).foregroundStyle(.secondary)
        Divider()
        Text("\(r.printer) · \(r.bed)").font(.headline)
        Text("\(r.filament) · \(String(format:"%.2f",r.layer_mm)) mm layers · \(r.infill) infill · \(r.walls) walls · \(r.support ? "supports" : "no supports")")
        Text("Bambu Studio sliced locally in \(String(format:"%.2f",r.slicing_seconds)) s · \(r.layers) layers · \(r.print_time) model time. Nothing sent to a printer.")
            .font(.caption).foregroundStyle(.secondary)
    }
}
