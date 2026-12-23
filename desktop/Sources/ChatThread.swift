import SwiftUI

/// The previous two streams shared a project but were rendered in two blocks.
/// Older, undated agent activity belongs above the local conversation.
enum ChatEntry: Identifiable {
    case local(CADChatMessage)
    case activity(WorkflowActivityRow)

    var id: String {
        switch self {
        case .local(let message): "chat-" + message.id
        case .activity(let row): "activity-" + row.id
        }
    }

    private var date: TimeInterval {
        switch self {
        case .local(let message): message.recorded_at ?? 0
        case .activity(let row): row.recorded_at ?? 0
        }
    }

    static func thread(_ messages: [CADChatMessage], _ events: [WorkflowActivityRow]) -> [Self] {
        // The local save and the MCP activity feed both report a Make export.
        // Prefer the local receipt with the user's setup, retaining activity-only files.
        let folders = Set(messages.compactMap { $0.manufacturing?.folder })
        let additional = events.filter { event in
            guard let folder = event.manufacturing?.folder, !folder.isEmpty else { return true }
            return !folders.contains(folder)
        }
        return (additional.map(Self.activity) + messages.map(Self.local)).sorted { $0.date < $1.date }
    }
}

/// Pinned above the composer, independent of scroll position and text streaming.
struct ChatProgress: View {
    let status: String
    let progress: ChatTurnProgress
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 9) {
            TimelineView(.periodic(from: progress.started, by: 0.28)) { tick in
                let index = Int(max(0, tick.date.timeIntervalSince(progress.started)) / 0.28) % 3
                HStack(spacing: 3) {
                    ForEach(0..<3) { dot in
                        Circle().fill(Color.accentColor)
                            .frame(width: 6, height: 6)
                            .opacity(reduceMotion || index == dot ? 1 : 0.3)
                    }
                }
            }
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(status).font(.callout.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                if let detail = progress.detail {
                    Text(detail).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 2)
            Text(progress.started, style: .timer)
                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                .multilineTextAlignment(.trailing).frame(width: 47)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Outpace working. " + status + ". " + (progress.detail ?? ""))
        .accessibilityIdentifier("cad-chat-progress")
        .padding(.horizontal, 13).padding(.vertical, 9)
        .background(Color.accentColor.opacity(0.08))
    }
}

struct ChatQueueBar: View {
    @ObservedObject var chat: CADChatState
    @State private var expanded = false

    init(chat: CADChatState, expanded: Bool = false) {
        self.chat = chat
        _expanded = State(initialValue: expanded)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Button {
                    expanded.toggle()
                } label: {
                    Label("\(chat.history.queue.count) queued", systemImage: expanded ? "chevron.down" : "chevron.right")
                }.buttonStyle(.plain)
                Spacer()
                if chat.queuePaused {
                    Button("Resume") { chat.resumeQueue() }
                } else {
                    Button("Pause queue") { chat.pauseQueue() }
                }
            }
            if expanded {
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(chat.history.queue) { row in
                            HStack {
                                Text(WorkspacePanel.topic(row.topic).threadTitle + " · " + row.text).lineLimit(2).help(row.text)
                                    .textSelection(.enabled)
                                Spacer()
                                Button("Edit") { chat.removeQueued(row.id, edit: true) }.disabled(chat.steering == row.id || !chat.draft.isEmpty || row.topicID != chat.topic)
                                    .help("Edit in the " + WorkspacePanel.topic(row.topic).threadTitle + " thread")
                                Button("Remove", systemImage: "xmark") { chat.removeQueued(row.id) }.disabled(chat.steering == row.id)
                                    .labelStyle(.iconOnly).help("Remove from queue")
                            }
                        }
                    }
                }.frame(height: min(102, CGFloat(chat.history.queue.count) * 42))
            } else if let next = chat.history.queue.first {
                Text(WorkspacePanel.topic(next.topic).threadTitle + " · " + next.text).lineLimit(1).foregroundStyle(.secondary).help(next.text)
            }
        }.font(.caption).controlSize(.small).padding(.horizontal, 12).padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading).background(.quaternary)
    }
}
