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
        let work: WorkResult?
        let revision: String?
    }

    mutating func add(_ destination: WorkspacePanel, _ identity: String, _ message: String,
                      run: String? = nil, inChat: Bool = false, work:WorkResult? = nil, revision:String? = nil) {
        let id = destination.id + "/" + identity
        events.append(Event(panel: destination.id, id: id, label: String(message.prefix(160)),
                            run:run,inChat:inChat,work:work,revision:revision))
    }

    mutating func native(_ key: CADProjectKey, history: CADChatHistory, document: WorkflowDocument,
                         items: [ReviewItem], estimate: ProjectEstimate?, checks: EngineeringReview?) {
        for message in history.messages {
            if let turn = message.workTurn, let work = message.work {
                add(.topic(message.topicID), "work-" + turn + "/" + work.tool, work.title, run:message.cadRun,inChat:true)
            }
            if let turn = message.postTurn {
                add(.topic(message.topicID), "reply-" + turn, "New reply", run:message.cadRun, inChat:true)
            }
        }
        if let goals = history.goalBrief, goals.valid {
            let key = SHA256.hash(data:Data((goals.mission + goals.choice + goals.objectives.map {
                $0.outcome + "\n" + $0.test + "\n" + String($0.required)
            }.joined(separator:"\n")).utf8)).prefix(12).map { String(format:"%02x",$0) }.joined()
            let rows = goals.objectives.enumerated().map { number,goal in
                WorkResult.Field("\(number+1) · " + (goal.required ? "Required" : "Preferred"),
                                 goal.outcome + "\n" + goal.test)
            }
            add(.environment,"goals-" + key,"Ranked goals · " + goals.mission,
                work:.init(title:"Ranked goals",summary:goals.mission + "\n" + goals.choice,fields:rows))
        }
        if let choice = history.chosen(in:document), let version = document.review_version {
            add(.options,"chosen-\(version)-" + choice.id,"Selected · " + choice.name,
                work:.init(title:choice.name,summary:choice.approach,fields:[
                    .init("Benefits",choice.benefits.joined(separator:"\n")),
                    .init("Tradeoffs",choice.tradeoffs.joined(separator:"\n"))]))
        }
        if document.brief_version > 0 {
            add(.environment, "brief-\(document.brief_version)", "Brief updated · version \(document.brief_version)",
                work:.init(title:"Brief · version \(document.brief_version)",summary:document.notes))
        }
        for file in document.attachments {
            add(.environment,file.id,"Reference added · " + file.filename,
                work:.init(title:file.filename,summary:file.description,fields:[.init("File type",file.media_type),
                    .init("Size","\(file.bytes) bytes")]))
        }
        if let situation = history.operatingReview {
            let limits = situation.limits.map { WorkResult.Field($0.label,$0.value(.metric) + " · " + $0.source) }
            let choices = situation.choices.map { WorkResult.Field($0.label,$0.consequence) }
            add(.environment,"context-\(situation.brief_version)-" + (situation.answer ?? ""),situation.question,
                work:.init(title:situation.job,summary:situation.decision ?? situation.scene,fields:limits + choices))
        }
        for row in document.activity ?? [] where row.kind == "agent" {
            if let tab = row.destination, let panel = WorkspacePanel.allCases.first(where: { $0.workflow == tab }) {
                add(panel, row.id, row.text, inChat:true)
            }
        }
        for option in history.options {
            add(.options,option.id,option.label,run:option.id,work:.init(tool:"cad",title:option.label,
                summary:"\(option.mass_g.formatted()) g · \(option.issues.count) reported issues"),revision:option.revision)
        }
        for study in history.flowStudies ?? [] {
            let s = study.summary
            let scores = s.finalists.map { WorkResult.Field($0.name,"Holdout mean \($0.holdout.mean) · \($0.holdout.stops_per_run) stops per run") }
            add(.options, study.id, s.title + " · " + s.headline,work:.init(title:s.title,summary:s.scope,
                fields:[.init("Objective",s.objective),.init("Status",s.headline)] + scores))
        }
        if let revision = history.revision {
            let saved = WorkResult(tool:"cad",title:"Saved design",summary:"Revision " + revision.prefix(8))
            add(.history,revision,"Saved revision " + revision.prefix(8),work:saved,revision:revision)
            add(.design,revision,"Model updated · " + revision.prefix(8),work:saved,revision:revision)
        }
        for item in items where item.projectID == key.project && item.branch == key.branch && !item.iteration && !item.sample {
            if let tab = item.validationTab, let panel = WorkspacePanel.allCases.first(where: { $0.workflow == tab }) {
                add(panel,item.id,item.subtitle,run:item.id,
                    work:.init(tool:"validation",title:item.title,summary:item.subtitle),revision:item.revision)
            }
            if item.step != nil || item.drawing != nil {
                add(.make, item.id, (item.drawing == nil ? "STEP available · " : "Drawing available · ") + item.title, run:item.id,
                    work:.init(tool:"exports", title:item.title,summary:item.subtitle), revision:item.revision)
            }
        }
        if let report = checks {
            var all = report.brief?.checks ?? []
            for check in report.checks where !all.contains(where:{$0.label == check.label && $0.detail == check.detail}) { all.append(check) }
            let failed = all.filter { $0.status == "failed" }.count
            let unknown = all.filter { $0.status == "unverified" }.count
            let priorPairs = report.repaired_pairs ?? []
            let removed = report.removed_occurrences ?? []
            if !all.isEmpty || !report.issues.isEmpty || !priorPairs.isEmpty || !removed.isEmpty {
                let summary = "\(all.count) checks · \(failed) failed · \(unknown) unverified · \(report.issues.count) static issues"
                let rows = all.map { WorkResult.Field($0.label,$0.status + " · " + $0.detail) }
                var issues = report.issues.map { WorkResult.Field("Interference",$0.summary()) }
                issues += priorPairs.map { WorkResult.Field("Previous pair",$0.summary()) }
                if !removed.isEmpty { issues.append(WorkResult.Field("Review removals", removed.joined(separator:", "))) }
                add(.checks,report.run + "/\(report.issues.count)/\(failed)",summary,run:report.run,
                    work:.init(title:"Engineering checks",summary:summary,fields:rows + issues))
            }
            if let circuit = report.electrical {
                add(.electrical, report.run + "/\(circuit.links.count)/\(circuit.warnings.count)",
                    "\(circuit.links.count) connections · \(circuit.warnings.count) warnings", run:report.run,
                    work:.init(title:"Wiring",summary:circuit.scope,
                        fields:circuit.warnings.map { .init("Warning",$0) } + circuit.links.map {
                            .init($0.source + " → " + $0.sink,$0.net + " · " + $0.cable + " · " + $0.protection)
                        }))
            }
        }
        if let bill = estimate {
            let fingerprint = bill.items.map { item in
                [item.id,String(item.quantity),item.method,item.vendor ?? "",item.sku ?? "",
                 String(item.total_minor ?? -1),item.currency ?? "",item.note ?? ""].joined(separator:"/")
            }.joined(separator: "|")
            let digest = SHA256.hash(data: Data(fingerprint.utf8)).prefix(12).map { String(format: "%02x", $0) }.joined()
            let lines = bill.items.map { item in
                WorkResult.Field(item.item,["× \(item.quantity)",item.method,item.vendor,item.sku,
                    item.money(item.total_minor) ?? "Unpriced",item.note].compactMap{$0}.joined(separator:" · "))
            }
            let purchases = zip(bill.items,lines).filter { $0.0.method == "buy" || $0.0.vendor != nil }.map { $0.1 }
            if !purchases.isEmpty {
                add(.purchasing,bill.run + "/" + digest,"\(purchases.count) purchase lines · \(bill.unpriced_purchase_lines) unpriced",
                    run:bill.run,work:.init(title:"Sourcing",summary:bill.scope,fields:purchases))
            }
            add(.parts, bill.run + "/" + digest, "Parts updated · \(bill.items.count) lines, \(bill.unassigned_lines) unassigned, \(bill.unpriced_purchase_lines) purchases unpriced", run:bill.run,work:.init(title:"Parts & costs",summary:bill.scope,fields:lines))
        }
    }

    mutating func assembly(_ info: PlacementInfo.Inspection, workspace: OutpaceWorkspace) {
        for wire in info.wires {
            add(.electrical, wire.id, wire.name + " · " + wire.source + " → " + wire.sink,work:.init(title:wire.name,summary:wire.source + " → " + wire.sink + " · " + DisplayUnits.preferred.length(wire.mm)))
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
            add(.simulate, result.token, "\(result.contacts.count) possible path contacts",
                work:.init(title:"Path contacts",summary:"\(result.tested) tested · \(result.distance) mm",
                    fields:result.contacts.map { .init($0.id,"\($0.enter) – \($0.leave)") }))
        }
        if let study = workspace.study, study.revision == workspace.placementRevision, study.target == workspace.selectedID {
            add(.options, "\(study.revision)/\(study.target)/\(study.view)/\(study.range_mm)/\(study.gap_mm)",
                "\(study.qualified) of \(study.options.count) positions meet the gap",
                work:.init(title:"Placement options",summary:study.target + " · " + study.view,
                    fields:study.options.map { .init("\($0.delta) mm",$0.detail) }))
        }
    }
}

/// A badge is transient. Keep the underlying update in that project's conversation
/// even when the result is superseded or the badge has been read.
struct TopicUpdate: Codable, Equatable {
    let id, panel, text: String
    let run: String?
    let date: TimeInterval
    var work: WorkResult?
    var revision: String?
    var origin: String?

    var activity: WorkflowActivityRow {
        WorkflowActivityRow(id:"panel-" + id,text:text,kind:"update",section:nil,run:run,
                            recorded_at:date,panel:panel,work:work,revision:revision,origin:origin)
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
        let migrating = record.updates == nil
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
        var restored = Dictionary(updates.enumerated().map { ($1.id,$0) },uniquingKeysWith:{ first,_ in first })
        for event in feed.events {
            let fresh = record.seen.insert(event.id).inserted
            if fresh {
                record.pending[event.panel, default: [:]][event.id] = event.label
                changed = true
            }
            guard !event.inChat else { continue }
            if let index = restored[event.id] {
                // Fill old labels only from the same identified result, never a newer run.
                if record.updates?[index].work == nil, let body = event.work {
                    record.updates?[index].work = body
                    record.updates?[index].revision = event.revision
                    changed = true
                }
                continue
            }
            restored[event.id] = record.updates?.count
            changed = true
            record.updates?.append(.init(id:event.id,panel:event.panel,text:event.label,
                                         run:event.run,date:fresh ? now : 0,work:event.work,
                                         revision:event.revision,origin:fresh && panel != event.panel && event.work?.tool != "inspector" ? panel : nil))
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

extension PanelFeed {
    /// Index each available report once per immutable run. A single run can
    /// expose several tabs, so the run alone cannot be the destination.
    @MainActor mutating func inspections(_ state:ReviewState,run:String) {
        func note(_ panel:WorkspacePanel,_ tab:Inspector,_ detail:String) -> Event {
            let title = tab.rawValue + " · " + detail
            let work = WorkResult(tool:"inspector",title:tab.rawValue,summary:detail,inspector:tab.rawValue)
            return Event(panel:panel.id,id:panel.id + "/report/" + run + "/" + tab.rawValue,
                         label:title,run:run,inChat:false,work:work,revision:state.active?.revision)
        }
        if let review = state.comparison?.report, review.candidate.asset.run == run,
           state.options.contains(where:{$0.id == review.baseline.asset.run && $0.projectID == state.active?.projectID && $0.branch == state.active?.branch}) {
            let detail = "\(review.difference.total ?? review.difference.changes.count) differences"
            add(.history,review.baseline.asset.run + "/" + run,"CAD comparison · " + detail,run:run,
                work:.init(title:"CAD comparison",summary:detail,fields:review.difference.changes.map {
                    .init($0.occurrence,$0.changes.joined(separator:", "))
                },comparison:review))
        }
        if let mass = state.mass {
            let text = mass.mass_g.map { "\($0.formatted()) g modeled" } ?? "\(mass.missing_mass_count) unresolved"
            events.append(note(.parts,.mass,text))
        }
        if let joint = state.joint { events.append(note(.checks,.joint,JointReview.title(joint.status))) }
        if let harness = state.harness { events.append(note(.electrical,.harness,"\(harness.candidates.count) routes")) }
        if state.pcb != nil { events.append(note(.electrical,.electronics,"Board review")) }
        if state.shop != nil { events.append(note(.make,.delivery,"Shop review")) }
        if let motion = state.motion { events.append(note(.simulate,.motion,motion.status)) }
        if let structure = state.structural { events.append(note(.simulate,.analysis,StructuralReview.status(structure.summary.status))) }
        if let thermal = state.thermal { events.append(note(.simulate,.thermal,"\(thermal.summary.max_temperature_c.formatted()) °C peak")) }
        if state.bom != nil || !state.evidence.purchase.isEmpty { events.append(note(.purchasing,.order,"Hardware and quantities")) }
        if !state.evidence.mates.isEmpty { events.append(note(.assembly,.mates,"\(state.evidence.mates.count) assembly mates")) }
        if !state.evidence.features.isEmpty { events.append(note(.design,.features,"\(state.evidence.features.count) features")) }
        if !state.evidence.checks.isEmpty || state.geometry != nil || state.tolerances != nil || state.searchTrial != nil {
            let detail = state.geometry.map { "\($0.measurements.count) measurements" } ??
                (state.tolerances != nil ? "Tolerance analysis" : "\(state.evidence.checks.filter { !$0.passed }.count) of \(state.evidence.checks.count) checks flagged")
            events.append(note(.checks,.issues,detail))
        }
    }

    @MainActor mutating func production(_ parts:ProjectPartsState,run:String) {
        guard let plan = parts.plan, plan.run == run else { return }
        if let r = parts.bedResult, r.run == run {
            let summary = "\(r.parts.count) pieces · \(r.total_time) · \(r.grams.formatted()) g"
            let work = WorkResult(tool:"slicer",title:"Shared print bed",summary:summary,
                fields:[.init("Printer",r.printer + " · " + r.bed),.init("Filament",r.filament),
                    .init("Home prototyping",dollars(r.cost.home_minor)),.init("Commercial manufacturing",dollars(r.cost.commercial_minor)),
                    .init("Process","\(r.layer_mm) mm · \(r.infill) infill · \(r.walls) walls"),
                    .init("Parts",r.parts.joined(separator:", "))],bed:r,bedMode:parts.bedMode.rawValue)
            add(.parts,"bed/" + run + "/" + (parts.savedBedID ?? parts.bedTicket.uuidString),"Sliced · " + summary,run:run,work:work)
        }
        if let selection = parts.comparisonResult, selection.run == run {
            add(.parts,"cost/" + run + "/" + selection.id,selection.work.summary,run:run,work:selection.work)
        }
    }
}
