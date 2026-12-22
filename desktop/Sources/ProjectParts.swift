import SwiftUI

struct ProjectEstimate: Decodable, Equatable {
    struct Item: Decodable, Equatable, Identifiable {
        let id: String
        let item: String
        let quantity: Int
        let method: String
        let occurrences: [String]
        let vendor: String?
        let sku: String?
        let product_url: URL?
        let configure_url: URL?
        let ordered_units: Int?
        let units_per_pack: Int?
        let unit_minor: Int?
        let total_minor: Int?
        let currency: String?
        let basis: String
        let observed_at: String?
        let available: Bool?
        let note: String?

        func money(_ amount: Int?) -> String? {
            guard let amount, let currency else { return nil }
            return (Double(amount) / 100).formatted(.currency(code: currency))
        }
    }

    let run: String
    let items: [Item]
    let subtotal_minor: [String: Int]
    let unpriced_purchase_lines: Int
    let unassigned_lines: Int
    let scope: String
    let production: ProductionPlan?
}

@MainActor
final class ProjectPartsState: ObservableObject {
    @Published private(set) var estimate: ProjectEstimate?
    @Published private(set) var loading = false
    @Published private(set) var error: String?
    @Published private(set) var plan: ProductionPlan?
    @Published var comparisonResult: (run:String,id:String,work:WorkResult)?
    @Published var quantity = 1
    @Published var quotes: [Int:[String:[String:Int]]] = [:]
    @Published var overrides: [Int:[String:String]] = [:]
    @Published var showBed = false
    @Published var bedMode = BedMode.home
    @Published var bedItems: Set<String> = []
    @Published var bedResult: BedResult?
    @Published var bedError: String?
    @Published var slicing = false
    var bedTicket = UUID()
    var savedBedID:String?
    private var requestID = UUID()

    func show(_ answer: ProjectEstimate) {
        if let production = answer.production {
            if plan?.run != production.run { bedItems = production.suggestedBed }
            plan = production
        }
        estimate = answer
        loading = false
        error = nil
    }

    func open(_ run: String?) async {
        let ticket = UUID()
        requestID = ticket
        let changed = estimate?.run != run
        if changed { comparisonResult = nil; resetBed(); estimate = nil; plan = nil; quantity = 1; overrides.removeAll(); quotes.removeAll() }
        error = nil
        guard let run, let executable = Bundle.main.executableURL else {
            loading = false
            return
        }
        loading = true
        do {
            let result = try await Task.detached {
                let child = Process()
                let input = Pipe()
                let output = Pipe()
                child.executableURL = executable
                child.arguments = ["--workflow"]
                child.standardInput = input
                child.standardOutput = output
                child.standardError = FileHandle.nullDevice
                let request = try JSONSerialization.data(withJSONObject: ["action": "parts", "run": run])
                try child.run()
                try input.fileHandleForWriting.write(contentsOf: request)
                try input.fileHandleForWriting.close()
                let data = output.fileHandleForReading.readDataToEndOfFile()
                child.waitUntilExit()
                if let failure = (try? JSONSerialization.jsonObject(with: data) as? JSONObject)?["error"] as? String {
                    throw ReviewError.invalid(failure)
                }
                return try JSONDecoder().decode(ProjectEstimate.self, from: data)
            }.value
            if requestID == ticket { show(result) }
        } catch {
            if requestID == ticket { self.error = error.localizedDescription }
        }
        if requestID == ticket { loading = false }
    }
}

struct ProjectPartsPane: View {
    @ObservedObject var parts: ProjectPartsState
    let run: String?
    let selected: String?
    let swatch: (String) -> NSColor?
    let highlight: ([String]) -> Void
    let askRefresh: () -> Void
    var sourcing = false
    @State private var selectedItem: String?
    @State private var showPricing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Text(sourcing ? "Parts for one build" : "Make or buy").font(.headline)
                Spacer()
                if run != nil {
                    Button("Draft price refresh in Chat", systemImage: "bubble.left", action: askRefresh)
                        .buttonStyle(.link).controlSize(.small)
                        .disabled(parts.loading)
                }
            }
            if parts.loading { ProgressView("Updating parts and prices…").controlSize(.small) }
            if let error = parts.error { Text(error).foregroundStyle(.orange) }
            if let estimate = parts.estimate, estimate.run == run {
                // Default fabrication scenarios are not vendor prices. In Order
                // Parts use the CAD quantities and explicit supplier assignments.
                if !sourcing, let plan = parts.plan, plan.run == run, !plan.parts.isEmpty {
                    if parts.showBed {
                        BedPicker(state:parts,plan:plan,swatch:swatch)
                    } else {
                    Text("\(plan.parts.count) parts · estimated per product")
                        .font(.caption).foregroundStyle(.secondary)
                    ForEach(plan.parts) { p in
                        let active = selected.map(p.occurrences.contains) == true
                        let method = parts.route(p,at:parts.quantity)
                        Button { highlight(p.occurrences) } label: {
                            VStack(alignment:.leading,spacing:2) {
                                HStack(spacing:4) {
                                    if let key = active ? selected : p.occurrences.first, let color = swatch(key) {
                                        RoundedRectangle(cornerRadius:2).fill(Color(nsColor:color))
                                            .frame(width:10,height:10)
                                            .overlay(RoundedRectangle(cornerRadius:2).stroke(Color.white.opacity(0.28)))
                                            .accessibilityHidden(true)
                                    }
                                    Text(p.name).fontWeight(.medium)
                                    if p.count > 1 { Text("×\(p.count)") }
                                    Spacer(minLength:2)
                                    if let method, let batch = parts.batch(p,method,parts.quantity) {
                                        Text((Double(batch) / (100 * Double(parts.quantity))).formatted(.currency(code:"USD"))).monospacedDigit()
                                    } else { Text("Open").foregroundStyle(.orange) }
                                }
                                Text(method?.title ?? "Check process").font(.caption2).foregroundStyle(.secondary)
                            }.padding(.horizontal,7).padding(.vertical,4).contentShape(Rectangle())
                            .foregroundStyle(active ? OutpacePalette.teal : Color.primary)
                            .background(active ? OutpacePalette.teal.opacity(0.14) : Color.secondary.opacity(0.06),in:RoundedRectangle(cornerRadius:6))
                        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                    }
                    }
                    Divider()
                }
                DisclosureGroup("Sourcing & vendor prices",isExpanded:Binding(
                    get:{showPricing || parts.plan?.parts.isEmpty != false},
                    set:{showPricing = $0})) {
                    ForEach(estimate.subtotal_minor.keys.sorted(), id: \.self) { currency in
                        if let value = estimate.subtotal_minor[currency] {
                            Text((Double(value) / 100).formatted(.currency(code: currency)) + " priced subtotal")
                                .font(.headline).monospacedDigit()
                        }
                    }
                    if estimate.subtotal_minor.isEmpty { Text("No priced purchase lines yet.").font(.callout) }
                    if estimate.unpriced_purchase_lines > 0 {
                        Text("\(estimate.unpriced_purchase_lines) purchase lines need pricing").foregroundStyle(.orange)
                    }
                    if estimate.unassigned_lines > 0 {
                        Text("\(estimate.unassigned_lines) parts need sourcing").foregroundStyle(.secondary)
                    }
                    Text(estimate.scope).foregroundStyle(.secondary).font(.caption)
                    let purchase = estimate.items.filter { $0.method == "buy" }
                    let other = estimate.items.filter { $0.method != "buy" }
                    if !purchase.isEmpty {
                        Text("Buy").font(.subheadline.weight(.semibold)).padding(.top, 4)
                        ForEach(purchase) { item in
                            Divider()
                            row(item)
                        }
                    }
                    if sourcing && !other.isEmpty {
                        Text("Other CAD parts").font(.subheadline.weight(.semibold))
                        ForEach(other) { item in
                            Divider()
                            row(item)
                        }
                    } else if !other.isEmpty {
                        DisclosureGroup("CAD parts · \(other.count)") {
                            ForEach(other) { item in
                                Divider()
                                row(item)
                            }
                        }
                    }
                }
            } else if run == nil {
                Text("Open a CAD result to see its parts and vendor estimates.")
                    .foregroundStyle(.secondary)
            }
        }
        .font(.callout)
        .onChange(of: run) { _, _ in selectedItem = nil }
        .onChange(of: sourcing, initial:true) { _, active in showPricing = active }
    }

    private func row(_ item: ProjectEstimate.Item) -> some View {
        let selectedInModel = selected.map(item.occurrences.contains) ?? false
        return VStack(alignment: .leading, spacing: 4) {
            Button {
                selectedItem = selectedItem == item.id ? nil : item.id
                if !item.occurrences.isEmpty { highlight(item.occurrences) }
            } label: {
                HStack(alignment: .firstTextBaseline) {
                    Text(item.item).fontWeight(.medium)
                    Spacer(minLength: 4)
                    if let total = item.money(item.total_minor) {
                        Text(total).monospacedDigit()
                    } else if item.method == "buy" {
                        Text("Unpriced").foregroundStyle(.orange)
                    }
                }.frame(maxWidth: .infinity)
            }
            .buttonStyle(.plain)
            .foregroundStyle(selectedInModel ? Color.accentColor : Color.primary)
            HStack {
                Text(item.method.capitalized + " · Qty \(item.quantity)")
                if let unit = item.money(item.unit_minor), let packs = item.ordered_units {
                    Text("· \(packs) × \(unit)")
                }
            }.font(.caption).foregroundStyle(.secondary)
            if let url = item.product_url, url.scheme == "https", let sku = item.sku {
                Link(sku, destination: url).font(.caption)
            }
            if selectedItem == item.id {
                if let date = item.observed_at {
                    Text(item.basis.replacingOccurrences(of: "_", with: " ").capitalized
                         + " · " + String(date.prefix(10))).font(.caption)
                }
                if item.available == false { Text("Marked unavailable by vendor").foregroundStyle(.orange) }
                if let note = item.note { Text(note).font(.caption).foregroundStyle(.secondary) }
                if let url = item.configure_url, url.scheme == "https" {
                    Link("Open product configurator", destination: url).font(.caption)
                }
                ForEach(item.occurrences.count > 1 ? Array(item.occurrences.prefix(12)) : [], id: \.self) { id in
                    Button(id) { highlight([id]) }.buttonStyle(.link).font(.caption)
                }
            }
        }
    }
}

struct VendorFitSummary: Decodable {
    struct Conflict: Decodable, Identifiable {
        let corner: String
        let body: Int
        let frame_index: Int
        let volume_mm3: Double

        var id: String { "\(corner)-\(body)-\(frame_index)" }
    }

    struct Ground: Decodable {
        let pan_floor_mm: Double
        let motor_floor_mm: Double
        let motor_below_pan_mm: Double
        let motor_clearances_mm: [String: Double]
        let battery_height_mm: Double
        let radio_post_mm: Double
        let breaker_post_mm: Double
        let scope: String
    let production: ProductionPlan?
    }

    let ground: Ground?
    let unexpected: [Conflict]
    let thread_overlaps: Int
    let sweep_clearance_mm: Double
    let step_verified_solids: Int?
    let scope: String
    let production: ProductionPlan?
}

struct VendorFitPane: View {
    let fit: VendorFitSummary
    let highlight: ([String]) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Label(fit.unexpected.isEmpty ? "Module fit clear" : "Module interferences found",
                  systemImage: fit.unexpected.isEmpty ? "checkmark.circle" : "exclamationmark.triangle")
                .font(.headline).foregroundStyle(fit.unexpected.isEmpty ? Color.accentColor : .orange)
            if let solids = fit.step_verified_solids { Text("\(solids) solids verified on STEP reopen") }
            Text("\(fit.thread_overlaps) intended threaded interfaces")
            Text("Nominal sweep clearance \(fit.sweep_clearance_mm, format: .number.precision(.fractionLength(2))) mm")
            if let ground = fit.ground {
                Divider()
                Text("Ground clearance").font(.headline)
                MotorSideView(ground: ground)
                Text(String(format: "%.2f mm above the modeled floor", ground.motor_floor_mm))
                Text(String(format: "%.2f mm below the pan", ground.motor_below_pan_mm))
                Button("Highlight motor housings") { highlight(ground.motor_clearances_mm.keys.sorted()) }
                    .buttonStyle(.link)
                Text(String(format: "Battery height %.1f mm", ground.battery_height_mm))
                Text(String(format: "Radio posts %.1f mm · Breaker posts %.1f mm",
                            ground.radio_post_mm, ground.breaker_post_mm))
                Text(ground.scope).font(.caption).foregroundStyle(.secondary)
            }
            ForEach(fit.unexpected) { conflict in
                Button {
                    highlight(["\(conflict.corner)-x2-\(conflict.body)"])
                } label: {
                    Text("\(conflict.corner.uppercased()) · body \(conflict.body) · \(conflict.volume_mm3, format: .number.precision(.fractionLength(1))) mm³")
                }.buttonStyle(.link)
            }
            Text(fit.scope).font(.caption).foregroundStyle(.secondary)
        }.font(.callout)
    }
}
