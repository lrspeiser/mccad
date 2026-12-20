import SwiftUI
import SceneKit

struct WireLink: Decodable {
    let source: String
    let sink: String
    let net: String
    let cable: String
    let protection: String
    let channel: String
    let allowance_mm: Double
    let points_mm: [[Double]]
    var color: NSColor {
        switch net {
        case "return": .systemPurple
        case "CAN0": .systemYellow
        case "ethernet", "signal", "data": .systemCyan
        case "motor", "positive", "power", "supply": .systemOrange
        default: .systemMint
        }
    }
}

extension ReviewScene {
    /// X-ray planning overlay in assembly millimetres. Excluded from picks and model bounds.
    func showWires(_ links: [WireLink]) {
        scene.rootNode.childNode(withName: "mccad-wire-overlay", recursively: false)?.removeFromParentNode()
        guard !links.isEmpty else { return }
        let group = SCNNode()
        group.name = "mccad-wire-overlay"
        for link in links {
            let points: [SIMD3<Float>] = link.points_mm.compactMap { row in
                guard row.count == 3, row.allSatisfy({ $0.isFinite && abs($0) < 1e6 }) else { return nil }
                return SIMD3(Float(row[0]),Float(row[2]),Float(-row[1])) / 1000
            }
            let mat = SCNMaterial()
            mat.diffuse.contents = link.color
            mat.lightingModel = .constant
            mat.readsFromDepthBuffer = false
            mat.writesToDepthBuffer = false
            for (a,b) in zip(points,points.dropFirst()) {
                let length = simd_distance(a,b)
                guard length > 1e-6 else { continue }
                let rod = SCNCylinder(radius: links.count == 1 ? 0.003 : 0.0017, height: CGFloat(length))
                rod.radialSegmentCount = 8
                rod.materials = [mat]
                let node = SCNNode(geometry: rod)
                node.simdPosition = (a+b)/2
                node.simdOrientation = simd_quatf(from: SIMD3<Float>(0,1,0), to: (b-a)/length)
                node.renderingOrder = 400
                node.categoryBitMask = 2
                group.addChildNode(node)
            }
        }
        scene.rootNode.addChildNode(group)
    }
}

struct EngineeringReview: Decodable {
    struct Delta: Decodable {
        let name: String
        let before: Double
        let after: Double
    }
    struct Change: Decodable {
        let occurrence: String
        let changes: [String]
    }
    struct Difference: Decodable {
        let total: Int?
        let changes: [Change]
    }
    struct Address: Decodable { let device: String; let suggested_id: String }
    struct Load: Decodable { let device: String; let voltage_v: Double; let current_a: Double }
    struct Power: Decodable {
        let bus_v: Double
        let input_w: Double
        let loss_w: Double
        let total_a: Double
        let scope: String
        let branches: [Load]
    }
    struct Circuit: Decodable {
        let links: [WireLink]
        let addresses: [Address]
        let power: Power?
        let warnings: [String]
        let scope: String
    }
    struct Issue: Codable {
        let occurrences: [String]?
        let previous_mm3: Double?
        let status: String?
        let volume_mm3: Double?

        func summary(volume: (Double) -> String = { $0.formatted(.number.precision(.significantDigits(1...6))) + " mm³" }) -> String {
            let before = previous_mm3.map { volume($0) + " → " } ?? ""
            let after = volume_mm3.map(volume) ?? (status == "absent" ? "part removed · recheck" : (status ?? "unverified"))
            return (occurrences ?? []).joined(separator:" × ") + " · " + before + after
        }
    }
    struct Terrain: Decodable {
        let obstacle_margin_mm: Double
        let crest_margin_mm: Double
        let scope: String
    }
    let run: String
    let baseline: String?
    let delta: [Delta]
    let difference: Difference?
    let brief: CADChatOption.BriefReview?
    let checks: [CADChatOption.BriefReview.Check]
    let electrical: Circuit?
    let issues: [Issue]
    let repaired_pairs: [Issue]?
    let removed_occurrences: [String]?
    let terrain: Terrain?
    let rejected: [String]?
}

@MainActor
final class EngineeringState: ObservableObject {
    @Published private(set) var review: EngineeringReview?
    @Published private(set) var failure: String?
    private var ticket = UUID()
    func load(_ run: String?, compare: Bool = false) async {
        ticket = UUID()
        let key = ticket
        if review?.run != run { review = nil }
        failure = nil
        guard let run else { return }
        do {
            let data = try await DesktopWorkflowCommand.run(["action":"engineering", "run":run, "compare_in_viewer":compare])
            let value = try JSONDecoder().decode(EngineeringReview.self, from:data)
            if key == ticket && value.run == run { review = value }
        } catch {
            if key == ticket { failure = error.localizedDescription }
        }
    }
}

struct EngineeringPanel: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var state: EngineeringState
    let run: String?
    let electrical: Bool
    let ask: (String) -> Void
    let highlight: ([String]) -> Void
    let wires: ([WireLink]) -> Void

    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            if let error = state.failure { Text(error).foregroundStyle(.orange) }
            if let result = state.review, result.run == run {
                if electrical {
                    circuit(result.electrical)
                } else {
                    checkPanel(result)
                }
            } else if run == nil {
                Text("Open a model to inspect its evidence.").foregroundStyle(.secondary)
            } else if state.failure == nil {
                ProgressView("Reading engineering results…").controlSize(.small)
            }
        }.font(.callout).frame(maxWidth:.infinity,alignment:.leading)
    }

    private func metricTitle(_ name: String) -> String {
        let parts = name.split(separator: "_")
        guard let last = parts.last else { return name }
        let unit = ["mm":"mm", "g":"g", "mpa":"MPa"][String(last)]
        return unit.map { parts.dropLast().joined(separator: " ").capitalized + " (" + $0 + ")" }
            ?? name.replacingOccurrences(of:"_",with:" ").capitalized
    }

    private func issueTitle(_ row: EngineeringReview.Issue) -> String {
        row.summary { measures.volume($0) }
    }

    @ViewBuilder private func issuesPanel(_ result: EngineeringReview) -> some View {
        if let rejected = result.rejected {
            Label("Rejected fit",systemImage:"exclamationmark.triangle").foregroundStyle(.orange)
            Text(rejected.joined(separator:" · ")).font(.caption)
        }
        ForEach(result.issues.indices,id:\.self) { i in
            let row = result.issues[i]
            if let pair = row.occurrences {
                Button(issueTitle(row)) { highlight(pair) }.buttonStyle(.link)
            }
        }
        if let removed = result.removed_occurrences, !removed.isEmpty {
            DisclosureGroup("Removed · review omissions") { Text(removed.joined(separator:", ")).textSelection(.enabled) }
        }
        if let resolved = result.repaired_pairs {
            ForEach(resolved.indices,id:\.self) { i in
                let row = resolved[i]
                if let pair = row.occurrences {
                    Button(issueTitle(row)) { highlight(pair) }.disabled(row.status == "absent")
                }
            }
        }
    }

    @ViewBuilder private func checkPanel(_ result: EngineeringReview) -> some View {
        issuesPanel(result)
        if result.baseline != nil {
            Button("Compare before and after",systemImage:"rectangle.split.2x1") {
                Task { await state.load(result.run, compare:true) }
            }.buttonStyle(.link)
            ForEach(result.delta.indices,id:\.self) { i in
                let row = result.delta[i]
                VStack(alignment:.leading,spacing:2) {
                    Text(metricTitle(row.name)).font(.caption).foregroundStyle(.secondary)
                    Text(String(format:"%.2f  →  %.2f",row.before,row.after)).monospacedDigit()
                }
            }
            if let difference = result.difference, let total = difference.total {
                DisclosureGroup("Changed parts (\(total))") {
                    ForEach(difference.changes.indices,id:\.self) { index in
                        let item = difference.changes[index]
                        Button(item.occurrence + " · " + item.changes.joined(separator:", ")) { highlight([item.occurrence]) }
                            .buttonStyle(.link).disabled(item.changes.contains("removed"))
                    }
                    if total > difference.changes.count { Text("Showing the first \(difference.changes.count)").font(.caption) }
                }
            }
        }
        if let terrain = result.terrain { Text(terrain.scope).font(.caption).foregroundStyle(.secondary) }
        if !result.checks.isEmpty {
            Divider()
            let passed = result.checks.filter { $0.status == "passed" }.count
            DisclosureGroup("Calculations · \(passed)/\(result.checks.count) passed") {
            ForEach(result.checks.indices,id:\.self) { i in
                let check = result.checks[i]
                Label(check.label, systemImage: check.status == "passed" ? "checkmark.circle" : "exclamationmark.triangle")
                    .foregroundStyle(check.status == "passed" ? Color.teal : Color.orange)
                Text(check.detail).font(.caption).foregroundStyle(.secondary)
            }
            }.tint(passed == result.checks.count ? .teal : .orange)
        }
    }

    @ViewBuilder private func circuit(_ data: EngineeringReview.Circuit?) -> some View {
        if let data {
            Text("Wiring plan").font(.headline)
            Text("\(data.links.count) links · \(data.addresses.count) CAN addresses")
            HStack {
                Button("Show wires") { wires(data.links) }
                Button("Hide wires") { wires([]) }
            }
            Text(data.scope).font(.caption).foregroundStyle(.secondary)
            ForEach(data.warnings,id:\.self) { Text($0).foregroundStyle(.orange) }
            Divider()
            Text("DC power").font(.headline)
            if let power = data.power {
                Text(String(format:"%.2f A · %.2f W input\n%.2f V bus · %.2f W loss",power.total_a,power.input_w,power.bus_v,power.loss_w))
                ForEach(power.branches,id:\.device) { row in
                    Text(row.device + String(format:"  %.2f A · %.2f V",row.current_a,row.voltage_v))
                }
                Text(power.scope).font(.caption).foregroundStyle(.secondary)
            } else {
                Text("Enter load currents, source voltage and path resistances in Chat to calculate voltage drop.").font(.caption)
            }
            Button("Draft power check in Chat") { ask("Use the current CAD wiring plan to review DC power. Ask for missing inputs one at a time and save the scenario when complete.") }.buttonStyle(.link)
            if !data.addresses.isEmpty {
                DisclosureGroup("Proposed CAN addresses") {
                    ForEach(data.addresses,id:\.device) { row in
                        HStack { Text(row.device); Spacer(); Text(row.suggested_id) }
                    }
                }
            }
            ForEach(Array(Set(data.links.map(\.net))).sorted(),id:\.self) { net in
                let group = data.links.filter { $0.net == net }
                Divider()
                Button(net.uppercased() + " · " + String(group.count)) { wires(group) }.buttonStyle(.link)
                ForEach(group.indices,id:\.self) { i in
                    let link = group[i]
                    Button { wires([link]) } label: {
                        VStack(alignment:.leading,spacing:3) {
                            Label(link.source + " → " + link.sink,systemImage:"circle.fill").foregroundStyle(Color(nsColor:link.color))
                            Text(link.cable + " · " + measures.length(link.allowance_mm)).font(.caption)
                            if !link.channel.isEmpty { Text("Channel " + link.channel + " · " + link.protection).font(.caption) }
                        }.frame(maxWidth:.infinity,alignment:.leading)
                    }.buttonStyle(.plain)
                }
            }
        } else {
            Text("No wire plan on this model.")
            Button("Draft cable plan in Chat") { ask("Plan wiring on this CAD using named endpoints, assembly coordinates and cable types. Ask for missing inputs before saving.") }.buttonStyle(.link)
        }
    }
}

struct MotorSideView: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    let ground: VendorFitSummary.Ground
    var body: some View {
        Canvas { context,size in
            let base = size.height-19
            let pan = CGFloat(ground.pan_floor_mm)
            let scale = (base-23)/max(pan,1)
            let top = base-pan*scale
            let motor = base-CGFloat(ground.motor_floor_mm)*scale
            func line(_ x: CGFloat,_ y: CGFloat,_ x2: CGFloat,_ y2: CGFloat,_ color:Color) {
                var p = Path()
                p.move(to:CGPoint(x:x,y:y))
                p.addLine(to:CGPoint(x:x2,y:y2))
                context.stroke(p,with:.color(color),lineWidth:1)
            }
            func label(_ title:String,_ x:CGFloat,_ y:CGFloat) {
                context.draw(Text(title).font(.caption2), at: CGPoint(x:x,y:y), anchor:.leading)
            }
            func dimension(_ start:CGFloat,_ end:CGFloat,_ value:Double) {
                line(134,start,134,end,.teal)
                for y in [start,end] { line(129,y,139,y,.teal) }
                label(measures.length(value),143,(start+end)/2)
            }
            let radius:CGFloat = 50.8 * scale
            context.stroke(Path(ellipseIn:CGRect(x:4,y:base-2*radius,width:2*radius,height:2*radius)),with:.color(.secondary),lineWidth:2)
            context.fill(Path(CGRect(x:74,y:top-12,width:40,height:max(motor-top+12,1))),with:.color(Color.orange.opacity(0.7)))
            line(0,top,size.width,top,.secondary)
            line(73,motor,size.width,motor,.orange)
            line(0,base,size.width,base,.primary)
            label("Pan underside",6,top-11)
            label("X60",78,motor-10)
            label("Nominal floor",6,base+10)
            dimension(top,motor,ground.motor_below_pan_mm)
            dimension(motor,base,ground.motor_floor_mm)
        }.frame(height:133).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
        Text("Side view · vertical dimensions from STEP. Horizontal positions schematic.").font(.caption2).foregroundStyle(.secondary)
    }
}
