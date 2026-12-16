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
    struct Comparison: Decodable {
        struct Trial: Decodable { let scipy_s, min_bus_v: Double? }
        struct Candidate: Decodable, Identifiable {
            let id, frame: String
            let module, viewer_file, source_file: String?
            let hybrid, passed: Bool
            let failures: [String]
            let width_mm, target_top_mm, mass_kg, seat_gap_mm, ideal_stop_m: Double?
            let sprint, turn: Trial?
            let drive_passes, drive_trials, collision_count: Int?
            struct Spice: Decodable { let status: String }
            let ngspice: Spice?
            var label: String { hybrid ? frame + " + " + (module ?? "") : frame }
        }
        struct Mission: Decodable {
            let distance_m, turn_deg: Double
            let max_width_mm, min_target_top_mm, max_sprint_s: Double?
        }
        let mission: Mission
        let cases: [Candidate]
        let display: String
        let recommendation: String?
        let drive_trials: Int
        let criteria, scope: String
    }
    let robots: Comparison?
    let picture: PictureCheck?
    let match, frontMatch, rightMatch: NSImage?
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
        robots = try read("robot-comparison.json")
        picture = try read("image-check.json")
        rightMatch = files["right-match.png"] != nil ? NSImage(data: try item.checkedFile(item.folder.appendingPathComponent("right-match.png"))) : nil
        frontMatch = files["front-match.png"] != nil ? NSImage(data: try item.checkedFile(item.folder.appendingPathComponent("front-match.png"))) : nil
        match = files["image-match.png"] != nil ? NSImage(data: try item.checkedFile(item.folder.appendingPathComponent("image-match.png"))) : nil
        guard wiring != nil || machining != nil || checks != nil || robots != nil || picture != nil else { return nil }
        let robotNames = (robots?.cases ?? []).enumerated().compactMap { i, row -> String? in
            let expected = "candidate-\(i+1).glb"
            return i < 36 && row.viewer_file == expected ? expected : nil
        }
        let names = robotNames + [p + "wired.glb", p + "travel-witness.glb"] + (machining?.stations.map(\.scene) ?? [])
        scenes = Set(names.filter { files[$0] != nil })
    }
}

struct ValidationPanel: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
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
                if let picture = evidence.picture {
                    Text("Picture to STEP").font(.headline)
                    result(picture.detail, picture.status == "passed")
                    if picture.status == "unverified" { Text("Supply the missing dimensions in Brief to save.").foregroundStyle(.orange) }
                    ForEach(picture.checks.keys.sorted(), id: \.self) { key in
                        result(key.replacingOccurrences(of: "_", with: " ").capitalized, picture.checks[key] == true)
                    }
                    if let match = evidence.match {
                        Image(nsImage: match).resizable().scaledToFit().frame(maxHeight: 180)
                    }
                    if let front = picture.front, let overlay = evidence.frontMatch {
                        Text(front.detail).font(.callout)
                        Image(nsImage: overlay).resizable().scaledToFit().frame(maxHeight: 150)
                    }
                    if let right = picture.right, let overlay = evidence.rightMatch {
                        Text(right.detail).font(.callout)
                        Image(nsImage: overlay).resizable().scaledToFit().frame(maxHeight: 150)
                    }
                    Text(picture.scope).font(.caption)
                    Text(picture.assumptions.joined(separator: " · ")).font(.callout).foregroundStyle(.secondary)
                }
                if let robots = evidence.robots { RobotResults(review: review, study: robots) }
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
            Text(measures.length(length) + String(format: " conductor · %.3f W loss", loss)).font(.callout)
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
                Text(measures.length(cable.length_mm) + " routed")
                if let row = plan.power?.schedule.first(where: { $0.device == cable.device }) {
                    Text("2 × " + measures.length(row.pair_cut_each_mm) + String(format: " cut · %.2f A · %.2f V", row.current_a, row.voltage_v)).font(.caption)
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
            Text(measures.volume(station.remaining_mm3) + " remaining").font(.callout)
            if let extra = station.uncut_upper_mm3, let gouge = station.gouge_upper_mm3 {
                Text("Uncut ≤ \(measures.volume(extra)) · Gouge ≤ \(measures.volume(gouge))").font(.caption)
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

private struct RobotResults: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var review: ReviewState
    let study: ValidationEvidence.Comparison
    private var showing: String { review.alternateScene ?? (study.display + ".glb") }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Robot comparison").font(.headline)
            let m = study.mission
            Text(String(format: "%.1f m sprint · %.0f° turn · %d drive scenarios", m.distance_m, m.turn_deg, study.drive_trials))
            if let w = m.max_width_mm { Text("Width ≤ " + measures.length(w)) }
            if let h = m.min_target_top_mm { Text("Load top ≥ " + measures.length(h)) }
            if let s = m.max_sprint_s { Text(String(format: "Sprint ≤ %.2f s", s)) }
            if study.recommendation == nil { Text("No candidate passes all gates").foregroundStyle(.orange) }
            ForEach(study.cases) { row in
                Divider()
                Button {
                    if let file = row.viewer_file { review.showReviewScene(file) }
                } label: {
                    HStack {
                        Image(systemName: row.id == study.recommendation ? "star.fill" : "cube")
                        Text(row.label.capitalized).font(.headline)
                        Spacer()
                        Text(showing == row.viewer_file ? "Viewing" : "View")
                    }
                }.buttonStyle(.link).disabled(row.viewer_file == nil)
                if row.id == study.recommendation { Text("Recommended under these assumptions").foregroundStyle(.teal) }
                if let kg = row.mass_kg, let w = row.width_mm {
                    Text("\(measures.mass(kg)) · \(measures.length(w)) wide")
                }
                if let h = row.target_top_mm { Text(measures.length(h) + " load top") }
                if let count = row.collision_count { Text("\(count) interferences") }
                if let gap = row.seat_gap_mm { Text(measures.length(gap) + " mount gap") }
                if let stop = row.ideal_stop_m { Text(String(format: "%.2f m ideal braking distance", stop)) }
                if showing == row.viewer_file {
                    Button("Show this STEP in Finder") { review.showSTEP() }.controlSize(.small)
                }
                if let s = row.sprint?.scipy_s, let t = row.turn?.scipy_s {
                    Text(String(format: "%.3f s sprint · %.3f s turn", s, t))
                }
                if let v = row.sprint?.min_bus_v {
                    Text(String(format: "%.2f V minimum", v) + " · ngspice " + (row.ngspice?.status ?? "unknown"))
                }
                if let n = row.drive_passes, let total = row.drive_trials {
                    Text("\(n) of \(total) drive scenarios passed")
                    ProgressView(value: Double(n), total: Double(total)).tint(n == total ? Color.teal : Color.orange)
                }
                if !row.passed { Text("Blocked · " + row.failures.joined(separator: ", ")).foregroundStyle(.orange) }
            }
            Text(study.criteria).font(.caption)
            Text(study.scope).font(.caption).foregroundStyle(.secondary)
        }.font(.callout).monospacedDigit()
    }
}
