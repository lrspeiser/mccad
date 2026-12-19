import CryptoKit
import SwiftUI

/// Compare file-scoped evidence, never a global stream of UI clicks or poll times.
struct PanelFeed: Equatable {
    let scope: String
    let panel: String?
    var events: [Event] = []
    struct Event: Equatable {
        let panel, id, label: String
        let run: String?
        let inChat: Bool
    }

    mutating func add(_ destination: WorkspacePanel, _ identity: String, _ message: String,
                      run: String? = nil, inChat: Bool = false) {
        let id = destination.id + "/" + identity
        events.append(Event(panel: destination.id, id: id, label: String(message.prefix(160)),
                            run:run,inChat:inChat))
    }

    mutating func native(_ key: CADProjectKey, history: CADChatHistory, document: WorkflowDocument,
                         items: [ReviewItem], estimate: ProjectEstimate?, checks: EngineeringReview?) {
        for message in history.messages {
            if let turn = message.postTurn {
                add(.topic(message.topicID), "reply-" + turn, "New reply", run:message.cadRun, inChat:true)
            }
        }
        if document.brief_version > 0 {
            add(.environment, "brief-\(document.brief_version)", "Brief updated · version \(document.brief_version)")
        }
        for file in document.attachments { add(.environment, file.id, "Reference added · " + file.filename) }
        for row in document.activity ?? [] where row.kind == "agent" {
            if let tab = row.destination, let panel = WorkspacePanel.allCases.first(where: { $0.workflow == tab }) {
                add(panel, row.id, row.text, inChat:true)
            }
        }
        for option in history.options { add(.options, option.id, option.label, run:option.id) }
        for study in history.flowStudies ?? [] { add(.options, study.id, "New design study") }
        if let revision = history.revision {
            add(.history, revision, "Saved revision " + revision.prefix(8))
            add(.design, revision, "Model updated · " + revision.prefix(8))
        }
        for item in items where item.projectID == key.project && item.branch == key.branch && !item.iteration && !item.sample {
            if let tab = item.validationTab, let panel = WorkspacePanel.allCases.first(where: { $0.workflow == tab }) {
                add(panel, item.id, item.subtitle, run:item.id)
            }
            if item.step != nil || item.drawing != nil {
                add(.make, item.id, (item.drawing == nil ? "STEP available · " : "Drawing available · ") + item.title, run:item.id)
            }
        }
        if let report = checks {
            let failed = report.checks.filter { $0.status != "passed" }.count
            if !report.checks.isEmpty || !report.issues.isEmpty {
                add(.checks, report.run + "/\(report.issues.count)/\(failed)",
                    "\(report.checks.count) checks · \(report.issues.count) reported issues", run:report.run)
            }
            if let circuit = report.electrical {
                add(.electrical, report.run + "/\(circuit.links.count)/\(circuit.warnings.count)",
                    "\(circuit.links.count) connections · \(circuit.warnings.count) warnings", run:report.run)
            }
        }
        if let bill = estimate {
            let fingerprint = bill.items.map { "\($0.id)/\($0.quantity)/\($0.total_minor ?? -1)/\($0.currency ?? "")" }.joined(separator: "|")
            let digest = SHA256.hash(data: Data(fingerprint.utf8)).prefix(12).map { String(format: "%02x", $0) }.joined()
            add(.parts, bill.run + "/" + digest, "Parts updated · \(bill.items.count) lines, \(bill.unassigned_lines) unassigned, \(bill.unpriced_purchase_lines) purchases unpriced", run:bill.run)
        }
    }

    mutating func assembly(_ info: PlacementInfo.Inspection, workspace: OutpaceWorkspace) {
        for wire in info.wires {
            add(.electrical, wire.id, wire.name + " · " + wire.source + " → " + wire.sink)
        }
        for move in info.moves {
            let summary = move.name + String(format: " moved %.2f mm", move.mm)
            add(.history, move.id, summary)
            add(.make, move.id, "Verified STEP · " + summary)
            add(.checks, move.id, "Destination verified · " + move.name)
        }
        if let id = info.token, workspace.preview {
            add(.simulate, "preview/" + id, "Check the proposed move for possible contacts")
            add(.checks, "preview/" + id, "Move preview · endpoint verification pending")
        }
        if let issue = info.failure { add(.checks, "failure/\(workspace.placementRevision)/" + issue, issue) }
        if let result = workspace.sweep, result.token == info.token {
            add(.simulate, result.token, "\(result.contacts.count) possible path contacts")
        }
        if let study = workspace.study, study.revision == workspace.placementRevision, study.target == workspace.selectedID {
            add(.options, "\(study.revision)/\(study.target)/\(study.view)/\(study.range_mm)/\(study.gap_mm)",
                "\(study.qualified) of \(study.options.count) positions meet the gap")
        }
    }
}

/// A badge is transient. Keep the underlying update in that project's conversation
/// even when the result is superseded or the badge has been read.
struct TopicUpdate: Codable, Equatable {
    let id, panel, text: String
    let run: String?
    let date: TimeInterval

    var activity: WorkflowActivityRow {
        WorkflowActivityRow(id:"panel-" + id,text:text,kind:"update",section:nil,run:run,
                            recorded_at:date,panel:panel)
    }
}

struct PanelInbox {
    struct Record: Codable {
        var seen: Set<String> = []
        var pending: [String: [String: String]] = [:]
        var updates: [TopicUpdate]?
    }
    private(set) var scope = ""
    var updates: [TopicUpdate] { record.updates ?? [] }
    private var panel: String?
    private var record = Record()
    private(set) var highlights: [String] = []
    var counts: [String: Int] { record.pending.mapValues(\.count).filter { $0.value > 0 } }

    mutating func receive(_ feed: PanelFeed, root: URL) {
        let name = SHA256.hash(data: Data(feed.scope.utf8)).map { String(format: "%02x", $0) }.joined()
        let file = root.appendingPathComponent(name + ".json")
        var changed = false
        if scope != feed.scope {
            scope = feed.scope
            panel = nil
            highlights = []
            if let data = try? Data(contentsOf: file), let cached = try? JSONDecoder().decode(Record.self, from: data) {
                record = cached
            } else {
                record = Record(seen: Set(feed.events.map(\.id)))
                changed = true
            }
        }
        if panel != feed.panel { panel = feed.panel; highlights = [] }
        // A dismissed preview or undone move must not leave a stale task behind.
        if scope.hasPrefix("step/") {
            let current = Set(feed.events.map(\.id))
            for key in Array(record.pending.keys) {
                let prior = record.pending[key] ?? [:]
                record.pending[key] = prior.filter { current.contains($0.key) }
                if record.pending[key]?.count != prior.count { changed = true }
            }
        }
        let native = !scope.hasPrefix("step/")
        let migrating = native && record.updates == nil
        if migrating {
            // Older indexes stored only the unread labels. Backfill recoverable
            // history without assigning today's date to old results.
            record.updates = []
            let present = Set(feed.events.map(\.id))
            // Earlier versions counted empty engineering reports as results.
            // Preserve the thread once without repeating a badge for each empty run.
            let empty = "0 checks · 0 reported issues"
            if let checks = record.pending["checks"], checks.values.contains(empty) {
                record.pending["checks"] = checks.filter { $0.value != empty }
                record.updates?.append(.init(id:"checks/previous",panel:"checks",
                    text:"Earlier previews had no recorded checks.",run:nil,date:0))
            }
            for (topic,rows) in record.pending.sorted(by:{ $0.key < $1.key }) {
                for (id,text) in rows.sorted(by:{ $0.key < $1.key })
                    where !present.contains(id) && text != "New reply" {
                    record.updates?.append(.init(id:id,panel:topic,text:text,run:nil,date:0))
                }
            }
            changed = true
        }
        let now = Date().timeIntervalSince1970
        var restored = Set(updates.map(\.id))
        for event in feed.events {
            let fresh = record.seen.insert(event.id).inserted
            if fresh {
                record.pending[event.panel, default: [:]][event.id] = event.label
                changed = true
            }
            guard native, !event.inChat, restored.insert(event.id).inserted else { continue }
            changed = true
            record.updates?.append(.init(id:event.id,panel:event.panel,text:event.label,
                                         run:event.run,date:fresh ? now : 0))
        }
        if let panel, let rows = record.pending.removeValue(forKey: panel), !rows.isEmpty {
            highlights = rows.values.sorted() + highlights
            changed = true
        }
        if changed {
            do {
                try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
                try JSONEncoder().encode(record).write(to: file, options: .atomic)
            } catch { NSLog("Outpace could not save the panel read state: %@", error.localizedDescription) }
        }
    }
}

struct PanelHighlights: View {
    @ObservedObject var workspace: OutpaceWorkspace
    var body: some View {
        if !workspace.visibleChanges.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Label("What changed", systemImage: "sparkle").font(.callout.bold())
                    Spacer()
                    Button { workspace.visibleChanges = [] } label: { Image(systemName: "xmark") }
                        .buttonStyle(.plain).help("Dismiss changes")
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(workspace.visibleChanges.indices, id: \.self) { index in
                            Text(workspace.visibleChanges[index]).font(.callout)
                                .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }.frame(height: workspace.visibleChanges.count == 1 ? 40 : 80)
            }.padding(9).background(Color.teal.opacity(0.16), in: RoundedRectangle(cornerRadius: 8)).padding(8)
        }
    }
}
