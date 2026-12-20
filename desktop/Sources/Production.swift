import SwiftUI

struct ProductionPlan: Decodable, Equatable {
    struct Lot: Decodable, Equatable {
        let volume, required, ordered: Int
        let batch: Int?
    }
    struct PieceCost: Decodable, Equatable {
        let material, allowance, labor, hourly: Int
    }
    struct Route: Decodable, Equatable, Identifiable {
        let piece_cost: PieceCost?
        let id, title, sketch, change, basis: String
        let price, days: Int?
        let setup, tooling, freight, minimum, pack, multiple: Int
        let lots: [Lot]
        func lot(_ volume: Int) -> Lot? { lots.first { $0.volume == volume } }
    }
    struct Part: Decodable, Equatable, Identifiable {
        let id, name, family, check: String
        let grams, density, minutes, processing, cycle: Double?
        let rate, count: Int
        let has_stl: Bool?
        let occurrences: [String]
        let routes: [Route]
    }
    struct Total: Decodable, Equatable, Identifiable {
        let volume, missing: Int
        let batch: Int?
        let choices: [String:String]
        var id: Int { volume }
    }
    let run, scope, assumptions: String
    let parts: [Part]
    let totals: [Total]
    func part(_ occurrence: String?) -> Part? {
        guard let occurrence else { return nil }
        return parts.first { $0.occurrences.contains(occurrence) }
    }
}

func dollars(_ cents: Int?, per count: Int = 1) -> String {
    guard let cents, count > 0 else { return "—" }
    return (Double(cents) / (100 * Double(count))).formatted(.currency(code:"USD"))
}

@MainActor
extension ProjectPartsState {
    func route(_ part: ProductionPlan.Part, at volume: Int) -> ProductionPlan.Route? {
        let choice = overrides[volume]?[part.id] ?? plan?.totals.first { $0.volume == volume }?.choices[part.id]
        return part.routes.first { $0.id == choice } ?? part.routes.first
    }
    func batch(_ part: ProductionPlan.Part, _ method: ProductionPlan.Route, _ volume: Int) -> Int? {
        quotes[volume]?[part.id]?[method.id] ?? method.lot(volume)?.batch
    }
    func subtotal(_ volume: Int) -> (batch: Int?, missing: Int) {
        let rows = plan?.parts ?? []
        let prices = rows.compactMap { part in
            route(part,at:volume).flatMap { batch(part,$0,volume) }
        }
        return (prices.isEmpty ? nil : prices.reduce(0,+), rows.count - prices.count)
    }
    func choose(_ part: ProductionPlan.Part, _ volume: Int, _ key: String?, amount: Int? = nil) {
        if let key {
            if key == "auto" {
                overrides[volume]?[part.id] = nil
                quotes[volume]?[part.id] = nil
            }
            else if part.routes.contains(where:{$0.id == key}) {
                if let amount, (1...100_000_000_000).contains(amount) {
                    quotes[volume,default:[:]][part.id,default:[:]][key] = amount
                }
                overrides[volume, default:[:]][part.id] = key
            }
        }
        quantity = volume
        compareCost(part)
    }
    func compareCost(_ part:ProductionPlan.Part?) {
        guard let plan else {return}
        let volume = quantity
        let total = subtotal(volume)
        let title = part?.name ?? "Assembly"
        let selected = part.flatMap { route($0,at:volume) }
        let cost = part.flatMap { item in selected.flatMap { batch(item,$0,volume) } } ?? (part == nil ? total.batch : nil)
        let summary = "\(title) · \(volume.formatted()) × · " + (cost.map { dollars($0) + " batch" } ?? "Unpriced")
        var fields:[WorkResult.Field] = []
        if let selected { fields.append(.init("Selected",selected.title + " · " + selected.change)) }
        if let part {
            for method in part.routes {
                let price = batch(part,method,volume)
                fields.append(.init(method.title,(price.map { dollars($0) } ?? "Unpriced") + " · " + method.basis))
            }
        }
        for row in plan.totals {
            let amount = subtotal(row.volume)
            fields.append(.init("Assembly × \(row.volume.formatted())",dollars(amount.batch) + " batch · \(amount.missing) unpriced"))
        }
        fields.append(.init("Assumptions",plan.assumptions))
        let work = WorkResult(tool:"cost",title:"Make or buy",summary:summary,fields:fields,
                              occurrence:part?.occurrences.first,quantity:volume)
        if comparisonResult?.work != work { comparisonResult = (plan.run,UUID().uuidString,work) }
    }
    func snapshot(_ run: String, _ occurrence: String?) -> JSONObject? {
        if showBed, plan?.run == run { return bedSnapshot }
        guard let plan, plan.run == run, let part = plan.part(occurrence),
              let current = route(part,at:quantity), let lot = current.lot(quantity) else { return nil }
        let total = subtotal(quantity)
        var data: JSONObject = ["quantity":quantity, "part":part.id, "occurrence":occurrence ?? "",
            "route":current.id, "design":current.change, "missing":total.missing,
            "required":lot.required, "ordered":lot.ordered, "currency":"USD", "cad_changed":false]
        if let piece = current.piece_cost, quotes[quantity]?[part.id]?[current.id] == nil {
            data["piece_cost_minor"] = ["material":piece.material,"allowance":piece.allowance,"labor":piece.labor]
            data["setup_minor"] = current.setup
        }
        if let value = batch(part,current,quantity) { data["part_batch_minor"] = value }
        data["user_amount"] = quotes[quantity]?[part.id]?[current.id] != nil
        if let batch = total.batch { data["subtotal_minor"] = batch }
        return data
    }
}

struct ProductionView: View {
    @ObservedObject var state: ProjectPartsState
    let plan: ProductionPlan
    let selected: String?
    let canDraft: Bool
    let draft: (String) -> Void
    let publish: () -> Void
    @State private var details = false
    private var part: ProductionPlan.Part? { plan.part(selected) }
    private var volume: Int { state.quantity }

    @ViewBuilder var body: some View {
        VStack(spacing:0) {
            if let part, let route = state.route(part,at:volume), let lot = route.lot(volume) {
                ScrollView {
                    volumeBar
                    VStack(alignment:.leading, spacing:8) {
                        heading(part,route)
                        methods(part,route)
                        design(part, route, lot)
                    }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
                }.id(part.id)
            } else { volumeBar }
        }.font(.callout)
        .onChange(of:state.quantity) { _,_ in publish() }
        .onChange(of:state.quotes) { _,_ in publish() }
        .onChange(of:state.overrides) { _,_ in publish() }
        .onAppear { publish() }
    }

    private var volumeBar: some View {
        VStack(alignment:.leading,spacing:6) {
            HStack {
                Text("Build quantity").fontWeight(.semibold)
                Spacer()
                if part == nil && !plan.printableKeys.isEmpty {
                    Button("Shared print bed",systemImage:"printer") {
                        state.openBed(.home,keys:state.bedItems)
                    }.controlSize(.small).help("Compare home prototyping and commercial manufacturing")
                }
                Button { details.toggle() } label: {Image(systemName:"info.circle")}
                    .buttonStyle(.plain).help("Estimate assumptions")
                    .popover(isPresented:$details) {
                        VStack(alignment:.leading,spacing:10) {
                            Text("Model assumptions").font(.headline)
                            Text(plan.scope)
                            Text(plan.assumptions)
                            Text("Lowest estimated cost starts each comparison. Confirm feasibility first. Your selections apply to this view and quantity only.")
                            if let p = part, let minutes = p.minutes, let processing = p.processing, let cycle = p.cycle {
                                Text(p.name).font(.headline)
                                Text("Material $\(p.rate)/kg · \(minutes.formatted()) min in-house · \(processing.formatted(.currency(code:"USD"))) local processing · \(cycle.formatted(.currency(code:"USD"))) tooled cycle")
                            }
                        }.textSelection(.enabled).padding().frame(width:340)
                    }
            }
            HStack(spacing:6) {
                ForEach(plan.totals) { total in
                    let n = total.volume
                    let amount = state.subtotal(n)
                    let active = n == volume
                    Button { state.quantity = n; state.compareCost(part) } label: {
                        VStack(alignment:.leading,spacing:2) {
                            Text(n.formatted()+" ×").font(.caption.bold()).foregroundStyle(active ? OutpacePalette.teal : .secondary)
                            if let part, let choice = state.route(part,at:n), let line = choice.lot(n) {
                                let batch = state.batch(part,choice,n)
                                Text(dollars(batch,per:line.required)).font(.headline.monospacedDigit())
                                Text(dollars(batch)+" batch").font(.caption).foregroundStyle(.secondary)
                            } else {
                                Text(dollars(amount.batch,per:n)).font(.system(size:17,weight:.semibold)).monospacedDigit()
                                Text(amount.missing == 0 ? dollars(amount.batch)+" batch" : "Partial · \(amount.missing) open")
                                    .font(.caption2).foregroundStyle(amount.missing > 0 ? Color.orange : .secondary)
                            }
                        }.lineLimit(1).minimumScaleFactor(0.66).padding(7).frame(maxWidth:.infinity,alignment:.leading)
                        .background(active ? OutpacePalette.teal.opacity(0.13) : .secondary.opacity(0.07),in:RoundedRectangle(cornerRadius:7))
                        .overlay(RoundedRectangle(cornerRadius:7).stroke(active ? OutpacePalette.teal : .secondary.opacity(0.16)))
                        .contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                    .help("Estimate for \(n.formatted()) products · \(dollars(amount.batch)) in modeled parts")
                }
            }
            Text(part == nil ? "Estimated parts per product · USD · excludes assembly and tax" : "Estimated cost per part · USD · excludes assembly and tax").font(.caption2).foregroundStyle(.secondary)
        }.padding(.horizontal,12).padding(.vertical,8)
    }

    private func heading(_ part: ProductionPlan.Part, _ route: ProductionPlan.Route) -> some View {
        HStack {
            VStack(alignment:.leading,spacing:2) {
                Text(part.name).font(.headline)
                Text("\(part.count) per product · \(part.family) assumed" + (part.grams.map { " · " + $0.formatted(.number.precision(.fractionLength(2)))+" g" } ?? ""))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            BatchAmount(part:part,route:route,volume:volume) { cents in
                state.choose(part,volume,route.id,amount:cents)
            }.id(part.id+route.id+String(volume))
            if state.overrides[volume]?[part.id] != nil {
                Button("Reset") { state.choose(part,volume,"auto") }.controlSize(.small)
            }
        }
    }

    private func methods(_ part: ProductionPlan.Part, _ selected: ProductionPlan.Route) -> some View {
        VStack(spacing:2) {
            HStack {
                Text(state.batch(part,selected,volume) == nil ? "Review required" : state.overrides[volume]?[part.id] == nil ? "Lowest estimate selected" : "Your choice").fontWeight(.medium)
                Spacer()
                Text("Batch").frame(width:84,alignment:.trailing)
                Text("Each").frame(width:72,alignment:.trailing)
            }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,6)
            ForEach(part.routes) { r in
                if let lot = r.lot(volume) {
                    let active = r.id == selected.id
                    let amount = state.batch(part,r,volume)
                    Button { state.choose(part,volume,r.id) } label: {
                        HStack(spacing:5) {
                            Image(systemName:active ? "checkmark.circle.fill" : "circle")
                            Text(r.title).multilineTextAlignment(.leading)
                            Spacer(minLength:0)
                            if state.quotes[volume]?[part.id]?[r.id] != nil { Image(systemName:"pencil").help("User-entered batch cost") }
                            Text(amount == nil ? "Unpriced" : dollars(amount)).lineLimit(1).frame(width:84,alignment:.trailing)
                            Text(dollars(amount,per:lot.required)).fontWeight(.semibold).lineLimit(1).frame(width:72,alignment:.trailing)
                        }.monospacedDigit().font(.callout).minimumScaleFactor(0.78).padding(.horizontal,6).padding(.vertical,3)
                        .foregroundStyle(active ? OutpacePalette.teal : Color.primary)
                        .background(active ? OutpacePalette.teal.opacity(0.13) : Color.clear,in:RoundedRectangle(cornerRadius:5))
                        .contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                }
            }
        }
    }

    private func breakdown(_ piece: ProductionPlan.PieceCost, minutes: Double, rate: Int,
                           route: ProductionPlan.Route, batch: Int) -> some View {
        let components = "Per piece · \(dollars(piece.material)) material + \(dollars(piece.allowance)) allowance + \(dollars(piece.labor)) labor"
        let assumptions = "Setup \(dollars(route.setup)) per batch of \(batch.formatted()) · \(minutes.formatted()) min each at \(dollars(piece.hourly))/h · $\(rate)/kg"
        return VStack(alignment:.leading,spacing:3) {
            Text(components).fontWeight(.medium)
            Text(assumptions)
            if route.sketch == "print" {
                Text("Solid CAD mass plus 50% allowance. Printer time, electricity and actual infill are unknown.")
                    .foregroundStyle(.secondary)
            }
        }.fixedSize(horizontal:false,vertical:true)
    }

    private func design(_ p: ProductionPlan.Part,_ r: ProductionPlan.Route,_ lot: ProductionPlan.Lot) -> some View {
        VStack(alignment:.leading,spacing:5) {
            if let price = state.quotes[volume]?[p.id]?[r.id] {
                Text("Your batch cost · "+dollars(price)+" for "+lot.required.formatted()+" required · includes all charges you entered")
                    .foregroundStyle(OutpacePalette.teal)
            } else if let piece = r.piece_cost, let minutes = p.minutes {
                breakdown(piece,minutes:minutes,rate:p.rate,route:r,batch:lot.ordered)
            } else if r.price != nil {
                Text("Cost includes \(lot.ordered.formatted()) ordered for \(lot.required.formatted()) needed · \(dollars(r.price)) / \(r.pack == 1 ? "piece" : "pack of \(r.pack)")")
                if r.id != "catalog" {
                    Text("Setup \(dollars(r.setup)) · Tool \(dollars(r.tooling)) · Freight \(dollars(r.freight)) · Min \(r.minimum.formatted())" + (r.days.map { " · ~\($0)d to start" } ?? ""))
                } else {
                    Text("Saved listing · \(r.basis) · reconfirm price, availability and fit")
                }
            } else {
                Text("Excluded from subtotal until priced.").foregroundStyle(.orange)
            }
            Divider()
            HStack(alignment:.top,spacing:10) {
                ProcessSection(kind:r.sketch).frame(width:68,height:54)
                VStack(alignment:.leading,spacing:4) {
                    Text("Proposed change · original CAD above").fontWeight(.semibold).foregroundStyle(OutpacePalette.teal)
                    Text(r.change).font(.callout)
                    Text(p.check).foregroundStyle(.secondary)
                }.fixedSize(horizontal:false,vertical:true)
            }
            HStack {
                Text("Process sketch").foregroundStyle(.secondary)
                Spacer()
                Button("Draft change in Chat",systemImage:"bubble.left") {
                    draft("Preview a manufacturing change for \(p.id) at \(volume) products, using \(r.title). \(r.change) \(p.check) Treat process and material as unverified assumptions. Preserve mating interfaces and unrelated parts. Show a new CAD preview for review and explain fit risks. Do not apply, order, contact suppliers or claim a quote.")
                }.controlSize(.small).disabled(!canDraft)
            }
        }.font(.caption).textSelection(.enabled)
    }
}

private struct BatchAmount: View {
    let part: ProductionPlan.Part
    let route: ProductionPlan.Route
    let volume: Int
    let submit: (Int) -> Void
    @State private var editing = false
    @State private var value = ""
    private var cents: Int? {
        guard value.range(of:"^[0-9]{1,10}([.][0-9]{1,2})?$",options:.regularExpression) != nil,
              let amount = Decimal(string:value,locale:Locale(identifier:"en_US_POSIX")),
              amount > 0, amount <= 1_000_000_000 else { return nil }
        return NSDecimalNumber(decimal:amount * 100).intValue
    }
    var body: some View {
        Button("Enter cost") { value = ""; editing = true }
            .controlSize(.small)
            .popover(isPresented:$editing) {
                VStack(alignment:.leading,spacing:10) {
                    Text(part.name+" · "+route.title).font(.headline)
                    Text("Enter the full USD cost for \((volume * part.count).formatted()) required, including setup, minimum orders, tooling and freight.")
                    TextField("Batch total in USD",text:$value)
                    Text("Only for this method and quantity in this view. Reset removes entered costs for this part at this quantity.").font(.caption)
                    HStack {
                        Button("Cancel") { editing = false }
                        Spacer()
                        Button("Use batch cost") {
                            if let cents { submit(cents); editing = false }
                        }.disabled(cents == nil).keyboardShortcut(.defaultAction)
                    }
                }.padding().frame(width:295)
            }
    }
}

// Illustrative sections, deliberately separate from the exact scene and its picking.
private struct ProcessSection: View {
    let kind: String
    var body: some View {
        Canvas { c,size in
            let ink = GraphicsContext.Shading.color(OutpacePalette.teal)
            func line(_ points:[CGPoint],width:CGFloat=2) {
                var path=Path()
                path.addLines(points)
                c.stroke(path,with:ink,style:StrokeStyle(lineWidth:width,lineCap:.round,lineJoin:.round))
            }
            let center=CGPoint(x:size.width/2,y:size.height/2)
            switch kind {
            case "mold":
                line([.init(x:10,y:41),.init(x:15,y:13),.init(x:53,y:13),.init(x:58,y:41)],width:5)
                for x:CGFloat in [26,42] { line([.init(x:x,y:14),.init(x:x,y:33)],width:3) }
            case "sheet":
                line([.init(x:6,y:14),.init(x:15,y:14),.init(x:22,y:38),.init(x:46,y:38),.init(x:53,y:14),.init(x:62,y:14)],width:4)
            case "print":
                for i in 0...6 {
                    let y=CGFloat(40-i*4), x=CGFloat(10+i*2)
                    line([.init(x:x,y:y),.init(x:68-x,y:y)])
                }
            case "stock":
                for radius:CGFloat in [8,18] {
                    c.stroke(Path(ellipseIn:CGRect(x:center.x-radius,y:center.y-radius,width:2*radius,height:2*radius)),with:ink,lineWidth:2)
                }
                line([.init(x:9,y:27),.init(x:59,y:27)],width:1)
            case "form":
                line([.init(x:9,y:13),.init(x:22,y:13),.init(x:22,y:21),.init(x:58,y:21),.init(x:58,y:33),.init(x:22,y:33),.init(x:22,y:41),.init(x:9,y:41),.init(x:9,y:13)])
            default:
                line([.init(x:9,y:17),.init(x:24,y:17),.init(x:24,y:30),.init(x:44,y:30),.init(x:44,y:17),.init(x:59,y:17),.init(x:59,y:41),.init(x:9,y:41),.init(x:9,y:17)])
                line([.init(x:33,y:9),.init(x:33,y:23)],width:6)
            }
        }.background(OutpacePalette.teal.opacity(0.09),in:RoundedRectangle(cornerRadius:6))
        .accessibilityLabel("Illustrative process section")
    }
}

struct PartThumbnail: View {
    let model: ReviewScene?
    let key: String
    @State private var image: NSImage?
    var body: some View {
        Group {
            if let image { Image(nsImage:image).resizable().scaledToFit() }
            else { Image(systemName:"cube").foregroundStyle(.secondary) }
        }.frame(width:104,height:96)
            .background(Color.white.opacity(0.045),in:RoundedRectangle(cornerRadius:8))
            .id(key)
            .task(id:model.map(ObjectIdentifier.init)) {
                await Task.yield()
                if !Task.isCancelled { image = model?.partImage(key) }
            }
    }
}
