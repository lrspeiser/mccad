import SwiftUI

/// Compact index for the Options tab. Opening CAD rechecks the selected bundle.
struct StudyRow: Identifiable, Equatable {
    let id: String
    let study: String
    let candidate: String
    let architecture: String
    let passed: Bool
    let mass: Double?
    let score: Double?
    let summary: String
    let dimension: Double?

    init?(run: String, manifest: JSONObject) {
        guard let trial = manifest["search_trial"] as? JSONObject,
              let reference = trial["definition"] as? JSONObject,
              let key = reference["run"] as? String,
              let identifier = trial["candidate"] as? String else { return nil }
        id = run
        study = key
        candidate = identifier
        architecture = (trial["architecture"] as? String ?? "Design")
            .replacingOccurrences(of: "_", with: " ").capitalized
        passed = trial["state"] as? String == "passed"
        mass = manifest["mass_g"] as? Double
        score = (trial["objectives"] as? JSONObject)?["target_error"] as? Double
        let checks = trial["checks"] as? [JSONObject] ?? []
        let rows = checks.filter { ($0["metric"] as? String)?.hasPrefix("gap_mm.") == true }
        if let gap = rows.compactMap({ $0["actual"] as? Double }).min() {
            dimension = gap
            summary = "gap"
        } else if let lift = (trial["objectives"] as? JSONObject)?["lift_mm"] as? Double {
            dimension = lift
            summary = "lift"
        } else {
            dimension = nil
            summary = "\(checks.count) checks"
        }
    }
}

struct StudyBrowser: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    let rows: [StudyRow]
    let current: String?
    let view: (String) -> Void
    @State private var study = ""
    @State private var filter = 0
    @State private var sortByMass = false
    @State private var prefix = ""
    @State private var page = 0
    private let size = 6

    var body: some View {
        let ids = rows.map(\.study).reduce(into: [String]()) { result, key in
            if !result.contains(key) { result.append(key) }
        }
        let key = ids.contains(study) ? study : (ids.first ?? "")
        let all = rows.filter { $0.study == key }
        let count = all.filter(\.passed).count
        let matches = all.filter { row in
            (filter == 0 || row.passed == (filter == 1)) &&
            (prefix.isEmpty || row.candidate.localizedCaseInsensitiveContains(prefix) ||
             row.architecture.localizedCaseInsensitiveContains(prefix))
        }.sorted { a,b in
            if !sortByMass && a.passed != b.passed { return a.passed }
            if !sortByMass && a.score != b.score { return (a.score ?? .infinity) < (b.score ?? .infinity) }
            if a.mass != b.mass { return (a.mass ?? .infinity) < (b.mass ?? .infinity) }
            return a.candidate < b.candidate
        }
        let last = max(0, (matches.count - 1) / size)
        let number = min(page, last)
        VStack(alignment: .leading, spacing: 9) {
            Text("CAD trials").font(.subheadline.weight(.semibold))
            if ids.count > 1 {
                Picker("Study", selection: Binding(get: { key }, set: { study = $0; page = 0 })) {
                    ForEach(ids, id: \.self) { id in Text(String(id.prefix(8))).tag(id) }
                }
            }
            Text("\(count) passed · \(all.count - count) rejected").font(.caption.monospacedDigit())
            Picker("Checks", selection: $filter) {
                Text("All").tag(0)
                Text("Passed").tag(1)
                Text("Rejected").tag(2)
            }.pickerStyle(.segmented).labelsHidden()
            TextField("Shape or candidate ID", text: $prefix)
            Toggle("Lightest first", isOn: $sortByMass).controlSize(.small)
            ForEach(Array(matches.dropFirst(number * size).prefix(size))) { row in
                Button { view(row.id) } label: {
                    HStack {
                        Image(systemName: row.passed ? "checkmark.circle" : "exclamationmark.triangle")
                            .foregroundStyle(row.passed ? Color.accentColor : .orange)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(row.architecture + " · " + row.candidate.prefix(6)).font(.caption.bold())
                            HStack {
                                if let mass = row.mass { Text(measures.mass(mass / 1000)) }
                                Text((row.dimension.map { measures.length($0) + " " } ?? "") + row.summary)
                            }.font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        }
                        Spacer(minLength: 2)
                        Image(systemName: row.id == current ? "eye.fill" : "cube")
                    }
                    .padding(7)
                    .background(Color.accentColor.opacity(row.id == current ? 0.16 : 0.04), in: RoundedRectangle(cornerRadius: 7))
                }.buttonStyle(.plain).help("Open checked CAD " + row.candidate)
            }
            if matches.isEmpty {
                Text("No matching trials").font(.caption)
            } else {
                HStack {
                    Button("Previous") { page = number - 1 }.disabled(number == 0)
                    Spacer()
                    Text("\(number + 1) / \(last + 1)").monospacedDigit()
                    Spacer()
                    Button("Next") { page = number + 1 }.disabled(number == last)
                }.controlSize(.small).font(.caption)
            }
        }
        .onChange(of: filter) { _,_ in page = 0 }
        .onChange(of: sortByMass) { _,_ in page = 0 }
        .onChange(of: prefix) { _,_ in page = 0 }
    }
}
