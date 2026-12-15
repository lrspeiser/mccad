import SwiftUI

struct ValidationEvidence {
    struct CheckList: Decodable {
        struct Row: Decodable {
            let passed: Bool
            let detail: String
        }
        let checks: [Row]
    }
    struct Wiring: Decodable {
        struct Summary: Decodable {
            let passed: Bool
            let travel: String
            let conductor_mm, loss_w: Double?
        }
        struct Cable: Decodable {
            let from, to, device: String
            let length_mm: Double
        }
        struct Power: Decodable {
            struct Load: Decodable {
                let device: String
                let current_a, voltage_v, pair_cut_each_mm: Double
            }
            let schedule: [Load]
        }
        struct Failure: Decodable {
            let code: String
            let targets: [String]
        }
        let summary: Summary
        let routes: [String: Cable]
        let issues: [Failure]
        let power: Power?
        let scope: String
    }
    struct Machining: Decodable {
        struct Station: Decodable {
            let station: Int
            let orientation, status: String
            let remaining_mm3: Double
            let gouge_upper_mm3, uncut_upper_mm3: Double?
            var scene: String { "setup-\(station)-assembly.glb" }
        }
        struct Failure: Decodable {
            let code: String
            let station, move: Int?
        }
        let part, status, scope: String
        let planned: Int
        let stations: [Station]
        let issues: [Failure]
    }
    let wiring: Wiring?
    let machining: Machining?
    let checks: CheckList?
    let prefix: String
    let scenes: Set<String>
    let hasCuts: Bool

    init?(_ item: ReviewItem) throws {
        let files = json(item.folder.appendingPathComponent("manifest.json"))["sha256"] as? [String: String] ?? [:]
        func read<T: Decodable>(_ name: String) throws -> T? {
            guard files[name] != nil else { return nil }
            return try JSONDecoder().decode(T.self, from: item.checkedFile(item.folder.appendingPathComponent(name)))
        }
        let p = files["trial-wiring.json"] != nil ? "trial-" : ""
        prefix = p
        hasCuts = files[p + "wire-cut.csv"] != nil
        wiring = try read(p + "wiring.json")
        checks = try read("design-checks.json")
        machining = try read(files["machining-review.json"] != nil ? "machining-review.json" : "cam-sequence.json")
        guard wiring != nil || machining != nil || checks != nil else { return nil }
        let names = [p + "wired.glb", p + "travel-witness.glb"] + (machining?.stations.map(\.scene) ?? [])
        scenes = Set(names.filter { files[$0] != nil })
    }
}

struct ValidationPanel: View {
    @ObservedObject var review: ReviewState
    let electrical: Bool

    var body: some View {
        if let evidence = review.validation {
            if electrical {
                if let wiring = evidence.wiring { wiringPanel(wiring, evidence) }
            } else {
                if let plan = evidence.wiring, !evidence.prefix.isEmpty {
                    result(plan.summary.passed ? "Trial wiring passed" : "Trial wiring blocked · See Electrical", plan.summary.passed)
                }
                if let list = evidence.checks {
                    Text("Saved design checks").font(.headline)
                    ForEach(list.checks.indices, id: \.self) { i in
                        result(list.checks[i].detail, list.checks[i].passed)
                    }
                }
                if let sequence = evidence.machining { stations(sequence, evidence) }
            }
        }
    }

    private func result(_ label: String, _ passed: Bool) -> some View {
        Label(label, systemImage: passed ? "checkmark.circle" : "exclamationmark.triangle.fill")
            .font(.callout).foregroundStyle(passed ? Color.primary : Color.orange)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func wiringPanel(_ plan: ValidationEvidence.Wiring, _ evidence: ValidationEvidence) -> some View {
        Text(evidence.prefix.isEmpty ? "Assembly wiring" : "Trial wiring").font(.headline)
        result(plan.summary.passed ? "Model checks passed" : "Wiring blocked", plan.summary.passed)
        Text("Travel · " + plan.summary.travel.replacingOccurrences(of: "_", with: " "))
        if let length = plan.summary.conductor_mm, let loss = plan.summary.loss_w {
            Text(String(format: "%.1f mm conductor · %.3f W loss", length, loss)).font(.callout)
        }
        let normal = evidence.prefix + "wired.glb"
        let collision = evidence.prefix + "travel-witness.glb"
        if evidence.scenes.contains(collision) {
            HStack {
                Button("Show collision") { review.showReviewScene(collision) }
                if evidence.scenes.contains(normal) { Button("Reset") { review.showReviewScene(normal) } }
            }
        }
        ForEach(plan.issues.indices, id: \.self) { i in
            let issue = plan.issues[i]
            Button { review.highlight(issue.targets) } label: {
                result(issue.code.replacingOccurrences(of: "_", with: " ") + " · " + issue.targets.joined(separator: ", "), false)
            }.buttonStyle(.plain)
        }
        ForEach(plan.routes.keys.sorted(), id: \.self) { key in
            if let cable = plan.routes[key] {
                Divider()
                Button { review.highlight(["wire_" + key]) } label: {
                    Label(key + " · " + cable.from + " → " + cable.to, systemImage: "cable.connector")
                }.buttonStyle(.link)
                Text(String(format: "%.2f mm routed", cable.length_mm))
                if let row = plan.power?.schedule.first(where: { $0.device == cable.device }) {
                    Text(String(format: "2 × %.1f mm cut · %.2f A · %.2f V", row.pair_cut_each_mm, row.current_a, row.voltage_v)).font(.caption)
                }
            }
        }
        if evidence.hasCuts { Button("Show wire cuts") { review.showFabricationFile(evidence.prefix + "wire-cut.csv") } }
        Text(plan.scope).font(.caption).foregroundStyle(.secondary)
    }

    @ViewBuilder private func stations(_ plan: ValidationEvidence.Machining, _ evidence: ValidationEvidence) -> some View {
        Text("Indexed machining · " + plan.part).font(.headline)
        result("\(plan.planned) setups planned · " + plan.status, plan.status == "passed")
        if let original = review.active?.viewer.lastPathComponent, original == "wired.glb" || review.active?.editableProject != nil {
            Button("Return to assembly") { review.showReviewScene(original) }
        }
        ForEach(plan.stations, id: \.station) { station in
            Button("Setup \(station.station) · \(station.orientation) · \(station.status)") {
                review.showReviewScene(station.scene)
            }.disabled(!evidence.scenes.contains(station.scene))
            Text(String(format: "%.2f mm³ remaining", station.remaining_mm3)).font(.callout)
            if let extra = station.uncut_upper_mm3, let gouge = station.gouge_upper_mm3 {
                Text(String(format: "Uncut ≤ %.2f mm³ · Gouge ≤ %.2f mm³", extra, gouge)).font(.caption)
            }
        }
        ForEach(plan.issues.indices, id: \.self) { i in
            let issue = plan.issues[i]
            let whereAt = (issue.station.map { "Setup \($0) · " } ?? "") + (issue.move.map { "Move \($0) · " } ?? "")
            result(whereAt + issue.code.lowercased().replacingOccurrences(of: "_", with: " "), false)
        }
        Text(plan.scope).font(.caption).foregroundStyle(.secondary)
    }
}
