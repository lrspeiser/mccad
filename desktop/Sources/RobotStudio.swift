import SwiftUI

/// Offers generator-backed suggestions. General CAD mappings remain available in chat and through MCP.
struct RobotStudio: View {
    let project: CADProjectKey
    let revision: String
    let open: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var designs = [JSONObject]()
    @State private var chosen = Set<String>()
    @State private var status = "Reading saved designs…"
    @State private var problem: String?
    @State private var width = ""
    @State private var height = ""
    @State private var sprint = ""
    @State private var distance = "5"
    @State private var friction = "1.05"
    @State private var resistance = "15"
    @State private var extra = "2.2"
    @State private var hybrids = true

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Compare fitted robots").font(.title2.bold())
            Text("Choose two to six saved swerve designs. For other assemblies, use Chat to specify the wheel contacts and module interfaces.").foregroundStyle(.secondary)
            if !designs.isEmpty {
                ScrollView {
                    VStack(alignment: .leading) {
                        ForEach(designs.indices, id: \.self) { i in
                            let row = designs[i]
                            let id = row["revision"] as? String ?? ""
                            let label = row["label"] as? String ?? "Unknown"
                            Toggle(isOn: Binding(get: { chosen.contains(id) }, set: { value in
                                if value { chosen.insert(id) } else { chosen.remove(id) }
                            })) {
                                Text(label + "  ·  " + String(id.prefix(8)))
                            }.disabled(!chosen.contains(id) && chosen.count >= 6)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }.frame(height: min(124, CGFloat(designs.count * 29)))
            }
            Toggle("Try both directions for each compatible cargo swap", isOn: $hybrids)
            Divider()
            Text("Mission").font(.headline)
            Grid(alignment: .leading) {
                GridRow {
                    Text("Max width (mm)"); TextField("Optional", text: $width)
                    Text("Min load top (mm)"); TextField("Optional", text: $height)
                }
                GridRow {
                    Text("Sprint (m)"); TextField("5", text: $distance)
                    Text("Max time (s)"); TextField("Optional", text: $sprint)
                }
                GridRow {
                    Text("Tire friction"); TextField("1.05", text: $friction)
                    Text("Pack (mΩ)"); TextField("15", text: $resistance)
                }
                GridRow {
                    Text("Extra kg / corner"); TextField("2.2", text: $extra)
                }
            }
            Text("Example drive at 12 V · 900 N stall · 600 A stall · 200 A limit · 5 m/s free speed · 10 A accessories. Uses a 12.6 V pack, a separate 90° turn and 75 drive conditions per viable assembly. Adjust individual drivetrains in Chat.").font(.caption).foregroundStyle(.secondary)
            if let problem { ScrollView { Text(problem).textSelection(.enabled).foregroundStyle(.orange) }.frame(maxHeight: 72) }
            HStack {
                if !status.isEmpty { ProgressView().controlSize(.small); Text(status).font(.caption) }
                Spacer()
                Button("Close") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Compare") { run() }.keyboardShortcut(.defaultAction).disabled(chosen.count < 2)
            }
        }.frame(width: 556).padding(24).disabled(!status.isEmpty).interactiveDismissDisabled(!status.isEmpty)
            .task {
                defer { status = "" }
                do {
                    let data = try await DesktopWorkflowCommand.run(["action": "robot_inputs", "project": project.project,
                        "branch": project.branch, "revision": revision, "limit": 24])
                    let page = try JSONSerialization.jsonObject(with: data) as? JSONObject
                    let rows = page?["history"] as? [JSONObject] ?? []
                    designs = rows.filter { $0["suggestion"] is JSONObject }
                    chosen = Set(designs.prefix(2).compactMap { $0["revision"] as? String })
                    if designs.count < 2 { problem = "Found fewer than two native swerve designs in the latest 24 revisions. Use Compare robots in Chat for custom assemblies." }
                } catch { problem = error.localizedDescription }
            }
    }

    private func run() {
        problem = nil
        var mission: JSONObject = [:]
        for (key, value) in [("distance_m", distance), ("friction", friction), ("battery_mohm", resistance),
                             ("max_width_mm", width), ("min_target_top_mm", height), ("max_sprint_s", sprint)] {
            if value.isEmpty && key.hasPrefix("m") { continue }
            guard let n = Double(value), n.isFinite, n > 0 else { problem = "Enter positive numbers without units."; return }
            mission[key] = n
        }
        guard let kg = Double(extra), kg.isFinite, kg >= 0 else { problem = "Enter a nonnegative mass."; return }
        var inputs = [JSONObject]()
        for row in designs where chosen.contains(row["revision"] as? String ?? "") {
            guard var item = row["suggestion"] as? JSONObject else { continue }
            item["drive"] = ["extra_mass_per_corner_kg": kg]
            item["id"] = "robot-\(inputs.count + 1)"
            inputs.append(item)
        }
        status = "Checking STEP and running the trials. This can take several minutes."
        Task {
            defer { status = "" }
            do {
                let data = try await DesktopWorkflowCommand.run(["action": "robot_compare", "project": project.project,
                    "branch": project.branch, "robots": inputs, "mission": mission, "hybrids": hybrids])
                guard let result = try JSONSerialization.jsonObject(with: data) as? JSONObject, let run = result["run"] as? String
                else { throw ReviewError.invalid("The comparison did not return a review.") }
                dismiss()
                open(run)
            } catch { problem = error.localizedDescription }
        }
    }
}
