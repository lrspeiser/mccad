import SwiftUI

struct ChatActivity: Decodable {
    struct Step: Decodable, Identifiable {
        let id: Int
        let label, state: String
        let started: Double
        let finished: Double?
    }
    let started, updated: Double
    var finished: Double?
    var state: String
    let phase: String
    let count: Int
    let steps: [Step]
    struct Usage: Decodable {
        let input, cached, output: Int
    }
    var usage: [String:Usage]? = nil
}

extension ChatActivity {
    // Public tool milestones only. The live row is a presentation of the
    // current turn and never becomes instructions for the model.
    var transcript: TranscriptEntry {
        // Repeated searches should not push the decision off the screen.
        // Keep every individual call in the activity details.
        var shown = [(step: Step, repeats: Int)]()
        for step in steps {
            if step.label == "Researching sources", step.state == "done",
               let last = shown.last, last.step.label == step.label, last.step.state == "done" {
                shown[shown.count - 1].repeats += 1
            } else { shown.append((step, 1)) }
        }
        var lines = shown.map { step, repeats in
            if repeats > 1 { return "✓  Checked sources · " + String(repeats) + " searches" }
            let icon = switch step.state {
            case "done": "✓"
            case "running": "◷"
            case "stopped": "–"
            default: "!"
            }
            let seconds = step.finished.map { "   " + ChatActivityView.duration($0 - step.started) } ?? ""
            return icon + "  " + step.label + seconds
        }
        if count > steps.count { lines.insert("Latest \(steps.count) of \(count) steps",at:0) }
        return TranscriptEntry(id:"live-activity",author:"Outpace  ·  Working",
                               text:lines.joined(separator:"\n"), literal:true)
    }
}

struct ChatActivityView: View {
    let activity: ChatActivity
    let live: Bool
    var stopping = false
    @State private var details = false

    fileprivate static func duration(_ seconds: Double) -> String {
        let n = max(0, Int(seconds))
        if n >= 60 { return "\(n / 60)m \(n % 60)s" }
        return n == 0 ? "<1s" : "\(n)s"
    }

    private var title: String {
        if stopping { return "Stopping" }
        if live && activity.state == "running" { return activity.phase }
        switch activity.state {
        case "done": return "Last run"
        case "failed": return "Run failed"
        case "stopped": return "Stopped"
        default: return "Interrupted"
        }
    }

    private func row(_ step: ChatActivity.Step, now: Double) -> some View {
        let running = live && step.state == "running" && activity.state == "running"
        let done = step.state == "done"
        let end = step.finished ?? activity.finished ?? (live ? now : activity.updated)
        return HStack(alignment: .firstTextBaseline, spacing: 7) {
            Image(systemName: done ? "checkmark.circle.fill" : running ? "clock" : "exclamationmark.circle")
                .foregroundStyle(done || running ? OutpacePalette.teal : Color.orange)
                .accessibilityLabel(running ? "In progress" : step.state)
            Text(step.label).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 2)
            Text(Self.duration(end - step.started)).monospacedDigit().foregroundStyle(.secondary)
        }
    }

    private func summary(_ now: Double) -> some View {
        let total = Self.duration((activity.finished ?? now) - activity.started)
        let count = "\(activity.count) " + (activity.count == 1 ? "step" : "steps")
        return Button { details.toggle() } label: {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 6) {
                    Image(systemName: "list.bullet").foregroundStyle(OutpacePalette.teal)
                    Text(title).fontWeight(.medium).fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 2)
                    Text((live ? "" : count + " · ") + total).monospacedDigit().foregroundStyle(.secondary)
                    Image(systemName: "chevron.right").foregroundStyle(.secondary)
                }
            }.font(.callout).padding(.horizontal, 12).padding(.vertical, 8)
                .background(OutpacePalette.teal.opacity(live ? 0.08 : 0.035))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityIdentifier("cad-chat-activity")
            .popover(isPresented: $details, arrowEdge: .top) {
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Text("Chat activity").font(.headline)
                        Spacer()
                        Text(total).monospacedDigit()
                        CopyControl("Copy activity", text: activity.steps.map {
                            "+\(Self.duration($0.started - activity.started))  \($0.label) · \($0.state)"
                        }.joined(separator: "\n"))
                    }
                    if live { Text(title).foregroundStyle(OutpacePalette.teal) }
                    if activity.count > activity.steps.count {
                        Text("Showing the latest \(activity.steps.count) of \(count)").font(.caption)
                    }
                    if let usage = activity.usage, !usage.isEmpty {
                        ForEach(usage.keys.sorted(), id: \.self) { name in
                            if let item = usage[name] {
                                Text("\(name) · \(item.input) in (\(item.cached) cached) · \(item.output) out")
                                    .font(.caption).monospacedDigit().textSelection(.enabled)
                            }
                        }
                    }
                    if activity.steps.isEmpty {
                        Text("No tools called yet.").foregroundStyle(.secondary)
                    } else {
                        ScrollView {
                            VStack(alignment: .leading, spacing: 10) {
                                ForEach(activity.steps.reversed()) { step in row(step, now: now) }
                            }.textSelection(.enabled)
                        }.frame(height: min(300, CGFloat(activity.steps.count) * 38))
                    }
                    Text("Newest first · Times show step duration. Steps can overlap.")
                        .font(.caption).foregroundStyle(.secondary)
                }.frame(width: 340).padding()
            }
    }

    var body: some View {
        if live {
            TimelineView(.periodic(from: .now, by: 1)) { tick in
                let now = tick.date.timeIntervalSince1970
                HStack(spacing:8) {
                    ProgressView().controlSize(.small)
                    Text(title).lineLimit(2)
                    Spacer(minLength:4)
                    Text(Self.duration(now-activity.started)).monospacedDigit()
                }.font(.callout).foregroundStyle(.secondary)
                    .padding(.horizontal,14).padding(.vertical,5)
                    .accessibilityIdentifier("cad-chat-activity")
            }
        } else {
            summary(activity.finished ?? activity.updated)
        }
    }
}
