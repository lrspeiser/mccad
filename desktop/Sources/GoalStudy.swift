import SwiftUI

/// Persisted alongside the project conversation. The handle stays local to Outpace.
struct GoalStudy: Codable, Identifiable {
    struct Score: Codable {
        let mean, lower_decile, zero_fraction, stops_per_run: Double
    }
    struct Row: Codable, Identifiable {
        let id, name: String
        let totals: [String: Double]
        let screen, holdout: Score
        let half_step_mean: Double
    }
    struct Revision: Codable {
        let reason, previous_mode, previous_objective: String
        let previous_finalist: Row?
    }
    struct Change: Codable {
        let change: String
        let delta_per_s: Double
    }
    struct Diagnosis: Codable {
        let next_test, `protocol`: String
        let changes: [Change]
    }
    struct Mission: Codable {
        let collect_s, travel_s, deliver_s, supply_per_s, speed_spread, yield_fraction: Double
        let preload, staging_slots: Int
        let sphere_diameter_mm: Double?
    }
    struct Summary: Codable {
        let title, mode, objective, item, status, scope: String
        let duration_s, step_s: Double
        let target_per_s: Double?
        let target_met: Bool?
        let mission: Mission
        let assumptions: [String]
        let limits: [String: Double]
        let violations: [String: Int]
        let generated, eligible, simulated, trial_count: Int
        let trials_per_design: Int?
        let step_warning: Bool
        let finalists: [Row]
        let diagnosis: Diagnosis?
        let revision: Revision?
        let holdout_leaders: [String]?
        var headline: String {
            switch status {
            case "ranking_changed": return "Leader changed on retest"
            case "infeasible": return "No layout meets the limits"
            case "no_output": return "No output on retest"
            default: return step_warning ? "Sensitive to time step" : "Provisional result"
            }
        }
    }
    let summary: Summary
    let checkpoint: CADIteration?
    let run, handle: String
    let base, layout_error: String?
    var id: String { run }
}

private func goalNumber(_ n: Double) -> String {
    n.formatted(.number.precision(.fractionLength(0...3)))
}

struct GoalStudyCard: View {
    let studies: [GoalStudy]
    let base: String?
    let select: (String, CADIteration?) -> Void
    let ask: (String) -> Void
    @State private var showing: GoalStudy?
    var body: some View {
        if let latest = studies.last {
            let s = latest.summary
            VStack(alignment: .leading, spacing: 7) {
                Label("Flow study · " + s.mode, systemImage: "point.3.connected.trianglepath.dotted")
                    .font(.headline)
                Text(latest.base != base ? "Earlier CAD revision" : s.headline)
                    .font(.callout.weight(.medium))
                Text("\(s.generated) layouts · \(s.eligible) eligible · \(s.simulated) simulated")
                    .foregroundStyle(.secondary)
                if let r = s.finalists.first {
                    Text(r.name)
                    Text("Retest mean \(goalNumber(r.holdout.mean)) \(s.item)/s · estimated")
                }
                Button("Simulation results & assumptions…") { showing = latest }
                    .controlSize(.small)
            }
            .font(.caption).textSelection(.enabled)
            .padding(11).frame(maxWidth:.infinity,alignment:.leading)
            .background(.quaternary, in: RoundedRectangle(cornerRadius: 10))
            .sheet(item:$showing) { study in
                GoalStudyReview(studies:studies, selected:study, base:base,
                                open:{ step in showing=nil; select(step.id, step) },
                                ask:{ text in showing=nil; ask(text) })
            }
        }
    }
}

struct GoalStudyReview: View {
    let studies: [GoalStudy]
    @State var selected: GoalStudy
    let base: String?
    let open: (CADIteration) -> Void
    let ask: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var filming = false
    @State private var filmError: String?
    @State private var movies: [String: URL] = [:]

    @MainActor private func play() async {
        let study=selected
        filmError=nil
        filming=true
        defer { filming=false }
        do {
            if let cached=movies[study.id], NSWorkspace.shared.open(cached) { return }
            let bytes=try await DesktopWorkflowCommand.run(["action":"goal_video","handle":study.handle])
            guard let data=try JSONSerialization.jsonObject(with:bytes) as? JSONObject,
                  let run=data["run"] as? String, run.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil
            else { throw ReviewError.invalid("Missing movie receipt.") }
            let file=AppPaths.workspace.appendingPathComponent("v2").appendingPathComponent(run).appendingPathComponent("flow.mp4")
            movies[study.id]=file
            if !NSWorkspace.shared.open(file) { throw ReviewError.invalid("Could not open the rendered movie.") }
        } catch { filmError=error.localizedDescription }
    }

    private var s: GoalStudy.Summary { selected.summary }
    private var current: Bool { selected.run == studies.last?.run && selected.base == base }
    private var units: String { s.item + "/s" }
    private var timing: String {
        let m=s.mission
        switch s.mode {
        case "burst": return "\(m.preload) preloaded · \(goalNumber(m.deliver_s)) s discharge"
        case "continuous": return "\(goalNumber(m.deliver_s)) s simultaneous input and output"
        default: return "Collect \(goalNumber(m.collect_s)) s → travel \(goalNumber(m.travel_s)) s → unload \(goalNumber(m.deliver_s)) s"
        }
    }
    private func rates(_ r: GoalStudy.Row) -> some View {
        HStack(spacing:18) {
            Text("Search \(goalNumber(r.screen.mean))")
            Text("Retest \(goalNumber(r.holdout.mean))").fontWeight(.medium)
            Text("Low 10% \(goalNumber(r.holdout.lower_decile))")
            Text("Finer step \(goalNumber(r.half_step_mean))")
        }.monospacedDigit().font(.callout)
    }
    private func row(_ r: GoalStudy.Row) -> some View {
        VStack(alignment:.leading,spacing:5) {
            HStack {
                if r.id==s.finalists.first?.id { Text("Proposed").foregroundStyle(Color.accentColor) }
                if s.holdout_leaders?.contains(r.id)==true { Text("Retest leader").foregroundStyle(.secondary) }
                Spacer()
                if r.id==s.finalists.first?.id, let step=selected.checkpoint {
                    Button("View layout"){ open(step) }
                } else if current {
                    Button("Ask to view"){ ask("Show the flow layout for candidate "+r.id+" in this study.") }
                }
            }.font(.caption.weight(.medium)).controlSize(.small)
            Text(r.name).font(.body.weight(.medium))
            rates(r)
            Text(["length_mm","width_mm","height_mm"].compactMap { r.totals[$0].map(goalNumber) }.joined(separator:" × ")
                 + " mm   ·   \(goalNumber(r.totals["mass_kg"] ?? 0)) kg   ·   \(goalNumber(r.totals["watts"] ?? 0)) W   ·   Cost \(goalNumber(r.totals["cost"] ?? 0))   ·   \(r.id)")
                .font(.caption).foregroundStyle(.secondary)
        }.padding(10).background(Color.secondary.opacity(0.07),in:RoundedRectangle(cornerRadius:8))
    }
    private var mission: some View {
        VStack(alignment:.leading,spacing:6) {
            Text(s.headline).font(.headline)
            Text(timing)
            Text("\(s.generated) combinations · \(s.eligible) eligible · \(s.simulated) simulated · \(s.trial_count) search and retest runs")
            Text("Ranked by \(s.objective == "mean" ? "average" : "lower decile") \(units). Rates are estimates over the entire interval.")
            if let t=s.target_per_s {
                Text("Retest target \(goalNumber(t)) \(units) · " + (s.target_met == true ? "met in model" : "not established"))
            }
            if s.step_warning { Label("Mean changed by more than 5% at the finer step.",systemImage:"exclamationmark.triangle") }
            if selected.base != base { Text("This study refers to an earlier CAD revision.") }
            if let failure=selected.layout_error { Text(failure).foregroundStyle(.red) }
            if let previous=s.revision {
                Text("Change · "+previous.reason).fontWeight(.medium)
                if let r=previous.previous_finalist {
                    Text("Earlier \(previous.previous_mode) · \(r.name) · mean \(goalNumber(r.holdout.mean)) \(units)")
                }
            }
        }
    }
    private var evidence: some View {
        VStack(alignment:.leading,spacing:8) {
            if let d=s.diagnosis {
                Text("What limits the proposed layout?").font(.headline)
                Text(d.protocol)
                ForEach(d.changes,id:\.change) { change in
                    HStack {
                        Text(change.change=="no_stops" ? "Eliminate stops" : "Increase "+change.change)
                        Spacer()
                        Text((change.delta_per_s>0 ? "+" : "") + goalNumber(change.delta_per_s)+" "+units).monospacedDigit()
                    }
                }
                Text(d.next_test).fontWeight(.medium)
                Divider()
            }
            Text("Inputs and limits").font(.headline)
            Text("Supply \(goalNumber(s.mission.supply_per_s))/s · \(s.mission.staging_slots) staging slots · yield \(goalNumber(100*s.mission.yield_fraction))% · speed loss up to \(goalNumber(100*s.mission.speed_spread))%")
            if let d=s.mission.sphere_diameter_mm { Text("Assumed sphere diameter \(goalNumber(d)) mm") }
            ForEach(s.limits.keys.sorted(),id:\.self) { k in
                Text(k.replacingOccurrences(of:"_",with:" ")+" ≤ "+goalNumber(s.limits[k] ?? 0)+" · \(s.violations[k] ?? 0) rejected")
            }
            ForEach(s.violations.keys.filter{ s.limits[$0]==nil }.sorted(),id:\.self) { k in
                Text(k.replacingOccurrences(of:"_",with:" ")+" · \(s.violations[k] ?? 0) rejected")
            }
            ForEach(s.assumptions.indices,id:\.self) { i in Text(s.assumptions[i]) }
            Text(s.scope).foregroundStyle(.secondary)
            Text("Layout blocks reserve space. Physical hardware, wiring and fit remain open.").foregroundStyle(.secondary)
        }
    }
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text(s.title).font(.title2.weight(.semibold))
                Spacer()
                if studies.count>1 {
                    Picker("Run",selection:Binding(get:{selected.run},set:{ key in
                        if let study=studies.first(where:{$0.run==key}) { selected=study }
                    })) {
                        ForEach(Array(studies.enumerated()),id:\.element.id) { i, study in
                            Text("\(i+1) · "+study.summary.mode).tag(study.run)
                        }
                    }.fixedSize()
                }
                if !s.finalists.isEmpty {
                    Button(filming ? "Rendering…" : "Watch replay") { Task { await play() } }.disabled(filming)
                }
                Button("Done"){ dismiss() }.keyboardShortcut(.cancelAction)
            }
            Divider()
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    if let problem=filmError { Text(problem).foregroundStyle(.red) }
                    mission
                    ForEach(s.finalists) { candidate in row(candidate) }
                    evidence
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,8).textSelection(.enabled)
            }
        }.padding(20).frame(width:700,height:620).background(Color(nsColor:.windowBackgroundColor))
    }
}
