import SwiftUI

struct ProjectTimelineStep: Decodable, Identifiable {
    let id: String
    let kind: String
    let title: String
    let detail: String?
    let run: String?
    let revision: String?
    let phase: String?
    let recorded_at: Double?

    var icon: String {
        switch kind {
        case "revision": "checkmark.seal"
        case "checkpoint": "cube.transparent"
        case "option": "square.on.square"
        case "result": "cube"
        case "brief": "doc.text"
        case "question": "questionmark.bubble"
        case "decision": "checkmark.bubble"
        default: "bubble.left"
        }
    }

    var acceptedRevision: String? { kind == "revision" ? revision : nil }
}

struct ProjectTimelinePage: Decodable {
    let head: String?
    let steps: [ProjectTimelineStep]
    let next_offset: Int?
}

@MainActor
final class ProjectTimelineState: ObservableObject {
    @Published private(set) var page: ProjectTimelinePage?
    @Published private(set) var loading = false
    @Published private(set) var error: String?
    private var key: CADProjectKey?
    private var token = UUID()

    func load(_ project: CADProjectKey, more: Bool = false) async {
        let offset = more && key == project ? (page?.next_offset ?? 0) : 0
        if key != project { page = nil }
        key = project
        let ticket = UUID()
        token = ticket
        loading = true
        error = nil
        defer { if token == ticket { loading = false } }
        do {
            let data = try await DesktopWorkflowCommand.run([
                "action": "timeline", "project": project.project, "branch": project.branch,
                "offset": offset, "limit": 40,
            ])
            let update = try JSONDecoder().decode(ProjectTimelinePage.self, from: data)
            guard token == ticket else { return }
            if offset > 0, let prior = page, prior.head == update.head {
                let ids = Set(prior.steps.map(\.id))
                page = ProjectTimelinePage(head: update.head,
                                           steps: prior.steps + update.steps.filter { !ids.contains($0.id) },
                                           next_offset: update.next_offset)
            } else if offset > 0 {
                await load(project)
            } else {
                page = update
            }
        } catch {
            if token == ticket { self.error = error.localizedDescription }
        }
    }
}

struct HistoryPane: View {
    @ObservedObject var timeline: ProjectTimelineState
    let key: CADProjectKey
    let refreshID: String
    let activeRun: String?
    let reviewingHistory: Bool
    let building: Bool
    let error: String?
    let view: (ProjectTimelineStep) -> Void
    let returnToCurrent: (String) -> Void
    let restore: (String, String) -> Void
    let restoreBrief: (String) -> Void
    let chatBusy: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Project history").font(.headline)
            Text("Reopen a step to inspect it. Ask Chat to restore earlier CAD as a new revision.")
                .font(.caption).foregroundStyle(.secondary)
            if let head = timeline.page?.head, reviewingHistory {
                Button("Return to current CAD", systemImage: "arrow.uturn.backward") {
                    returnToCurrent(head)
                }.disabled(building)
            }
            if let error = error ?? timeline.error { Text(error).foregroundStyle(.orange).font(.caption) }
            if timeline.loading || building { ProgressView().controlSize(.small) }
            if let page = timeline.page {
                if page.steps.isEmpty {
                    Text("Project steps will appear after you start in Chat.").foregroundStyle(.secondary)
                }
                ForEach(page.steps) { step in
                    Divider()
                    row(step, head: page.head)
                }
                if page.next_offset != nil {
                    Button("Load earlier steps") { Task { await timeline.load(key, more: true) } }
                        .disabled(timeline.loading)
                }
            }
        }
        .font(.callout)
        .task(id: refreshID) { await timeline.load(key) }
    }

    private func row(_ step: ProjectTimelineStep, head: String?) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(step.title, systemImage: step.icon).font(.callout.weight(.medium))
            if let timestamp = step.recorded_at {
                Text(Date(timeIntervalSince1970: timestamp), format: .dateTime.month().day().hour().minute())
                    .font(.caption2).foregroundStyle(.secondary)
            }
            if let revision = step.acceptedRevision {
                Text(String(revision.prefix(8)) + (head == revision ? " · Current" : ""))
                    .font(.caption.monospaced()).foregroundStyle(.secondary)
            }
            if let detail = step.detail {
                if detail.count > 180 || detail.contains("\n") {
                    DisclosureGroup("Details") { Text(detail).font(.caption).textSelection(.enabled) }
                } else {
                    Text(detail).font(.caption).foregroundStyle(.secondary)
                }
            }
            if step.run != nil || step.acceptedRevision != nil {
                Button(activeRun != nil && step.run == activeRun ? "Viewing CAD" : "View CAD") {
                    view(step)
                }.disabled(building || (activeRun != nil && step.run == activeRun))
            }
            if step.kind == "brief" && step.title == "Project brief updated" {
                Button("Draft brief restore in Chat") { restoreBrief(step.id) }
                    .buttonStyle(.link).disabled(chatBusy)
            }
            if let head, let revision = step.acceptedRevision, head != revision {
                Button("Draft restore in Chat") { restore(revision, head) }
                    .buttonStyle(.link).disabled(chatBusy)
            }
        }.controlSize(.small)
    }
}
