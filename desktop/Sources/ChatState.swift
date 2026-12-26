import AppKit
import Combine
import Foundation

struct CADChatMessage: Codable, Identifiable {
    let id = UUID().uuidString
    let role: String
    var text: String
    var sketch: String?
    var decision: CADDesignQuestion?
    var intake: String?
    var visual: String?
    var research: ResearchFinding?
    var manufacturing: ManufacturingReceipt?
    var makePlan: MakePlan?
    var suggestedMachines: [SuggestedMachine]?
    var materialReview: Bool?
    var guideReady: Bool?
    var guidePosition: GuidePosition?
    var equipmentSaved: Bool?
    var cadRun: String?
    var topic: String?
    // Older builds recorded a single conversation. Keep it intact in Design.
    var topicID: String { topic ?? "design" }
    var postedFrom: String?
    var postTurn: String?
    var threadTitle: String?
    var purpose: String?
    var work: WorkResult?
    var workTurn: String?
    var progressUpdate: Bool?
    var quickModel: String?
    var resultTitle: String?
    var comparison: [ChatConcept]?
    var isComparison: Bool { resultTitle == "Design options" }

    var excerpt: String {
        let plain = text.replacingOccurrences(of:#"\[([^\]]+)\]\(https?://[^)]+\)"#,with:"$1",options:.regularExpression)
            .replacingOccurrences(of:#"(?m)^#{1,6} +"#,with:"",options:.regularExpression)
            .trimmingCharacters(in:.whitespacesAndNewlines)
        let lines = plain.split(whereSeparator:\.isNewline)
        // Leave room for both alternatives even when the first one is long.
        let limit = lines.count > 1 ? 135 : 210
        return lines.prefix(2).map { line in
            guard line.count > limit else { return String(line) }
            let piece = line.prefix(limit)
            return String(piece[..<(piece.lastIndex(of:" ") ?? piece.endIndex)]) + "…"
        }.joined(separator:"\n")
    }
    var isUpdate: Bool { progressUpdate == true }
    // Progress belongs to the transcript, not the dialogue used to infer a decision.
    var isDialogue: Bool { !isUpdate && iteration == nil && intake == nil && equipmentSaved != true && manufacturing == nil && work == nil }
    static func export(_ receipt:ManufacturingReceipt, from source:String) -> Self {
        Self(role:"assistant",text:receipt.summary,manufacturing:receipt,cadRun:receipt.run,
             topic:"make",postedFrom:source == "make" ? nil : source)
    }
    var author: String {
        if role == "user" { return "You" }
        if let resultTitle { return "Outpace · " + resultTitle }
        if quickModel != nil { return "Luna · Quick take · Preliminary" }
        return isUpdate ? "Outpace · Update" : "Outpace"
    }
    var iteration: CADIteration? = nil
    var recorded_at: Double? = Date().timeIntervalSince1970

    enum CodingKeys: String, CodingKey { case role, text, sketch, decision, intake, visual, threadTitle, purpose, research, manufacturing, makePlan, suggestedMachines, materialReview, guideReady, guidePosition, equipmentSaved, cadRun, topic, postedFrom, postTurn, work, workTurn, progressUpdate, quickModel, resultTitle, comparison, iteration, recorded_at }
}

struct CADIteration: Codable, Identifiable {
    struct Change: Codable {
        let occurrence: String
        let translation_mm: [Double]
        let rotated: Bool
    }

    let id: String
    let label: String
    let phase: String
    let solids: Int
    let interference_count: Int
    let changes: [Change]
    let highlights: [String]
    let brief_checks: CADChatOption.BriefReview?
    let exact_wireframe: Bool
    var issues: [EngineeringReview.Issue]? = nil
    var repaired_pairs: [EngineeringReview.Issue]? = nil
    var removed_occurrences: [String]? = nil

    var text: String {
        let solidLabel = solids == 1 ? "solid" : "solids"
        var result = ["\(solids) STEP \(solidLabel)"]
        if phase == "wireframe" {
            result.append(exact_wireframe ? "STEP-edge wireframe" : "Mesh wireframe")
        }
        if phase == "fit" || interference_count > 0 {
            result.append(interference_count == 0 ? "No solid overlaps measured"
                          : "\(interference_count) solid overlap(s)")
        }
        let pairs = (issues ?? []) + (repaired_pairs ?? [])
        result += pairs.prefix(3).map { $0.summary() }
        if pairs.count > 3 { result.append("More pairs in Engineering checks") }
        if let removed = removed_occurrences, !removed.isEmpty {
            result.append("Review removed parts · " + removed.prefix(3).joined(separator:", ") +
                          (removed.count > 3 ? " (+\(removed.count - 3))" : ""))
        }
        if let check = brief_checks?.checks.first(where: { $0.status == "failed" }) {
            result.append(check.label + " · " + check.detail)
        }
        result += changes.prefix(4).map { move in
            let vector = move.translation_mm.map { $0.formatted(.number.precision(.fractionLength(0...3))) }
            return move.occurrence + " Δ (" + vector.joined(separator: ", ") + ") mm"
                + (move.rotated ? " · rotated" : "")
        }
        return result.joined(separator: "\n")
    }
}

struct CADChatPresentation: Identifiable {
    let id: String
    let iteration: CADIteration?
}

struct AssemblyCheck: Codable {
    let status: String
    let headline: String
}

struct CADChatOption: Codable, Identifiable {
    struct Tradeoffs: Codable {
        let pros: [String]
        let cons: [String]
    }
    struct Issue: Codable { let code: String }
    struct BriefReview: Codable {
        struct Check: Codable {
            let label: String
            let status: String
            let detail: String
        }
        let status: String
        let checks: [Check]
    }
    let id: String
    let label: String
    let revision: String
    var ranked_goals: GoalBrief? = nil
    var goal_evidence: [GoalEvidence]? = nil
    var geometry_review: GoalReview? = nil
    var assembly_check: AssemblyCheck? = nil
    var review_unavailable: String? = nil
    let mass_g: Double
    let issues: [Issue]
    let ready: Bool
    let kind: String?
    let design_title: String?
    let tradeoffs: Tradeoffs?
    let review_mode: String?
    let brief_checks: BriefReview?
    let brief_version: Int?

    var canApply: Bool {
        ready && (brief_checks?.status == "passed" || review_mode == "geometry")
    }
}

struct CADDesignQuestion: Codable, Equatable {
    let prompt: String
    let suggestion: String
    let alternatives: [String]
    var concept_ids: [String]? = nil
    var principles: [String]? = nil
    struct Mark: Codable, Equatable {
        let shape, tone, label: String
        let xyxy: [Int]
    }
    var views: [UseScene]? = nil
    var diagrams: [[Mark]]? = nil

    var alternative: String? {
        alternatives.first {
            let option = $0.trimmingCharacters(in: .whitespacesAndNewlines)
            return !option.isEmpty && option.caseInsensitiveCompare(
                suggestion.trimmingCharacters(in: .whitespacesAndNewlines)) != .orderedSame
        }
    }

    var text: String {
        var lines = [prompt, "Suggested answer — " + suggestion]
        if !alternatives.isEmpty { lines.append("Other options — " + alternatives.joined(separator: " · ")) }
        return lines.joined(separator: "\n")
    }
}

struct CADQuestionAnswer: Codable, Equatable {
    enum Choice: String, Codable { case suggested, alternative, custom }
    var choice: Choice?
    var custom = ""

    func value(for question: CADDesignQuestion) -> String? {
        let text: String?
        switch choice {
        case .suggested: text = question.suggestion
        case .alternative: text = question.alternative
        case .custom: text = custom
        case nil: return nil
        }
        guard let answer = text?.trimmingCharacters(in: .whitespacesAndNewlines), !answer.isEmpty else { return nil }
        return answer
    }
}

enum ChatQuality: String, CaseIterable {
    case auto, economy, includedMax, fast, balanced, best, client
    static var key: String { ChatDestination.providerKey + ".quality" }
    static var current: Self {
        Self(rawValue: UserDefaults.standard.string(forKey:key) ?? "") ?? .auto
    }
    var title: String {
        switch self {
        case .economy: return "Optimize for plan"
        case .includedMax: return "Max · $20 plan"
        case .auto: return "Auto · Best for CAD"
        case .fast: return "Fast"
        case .balanced: return "Balanced"
        case .best: return "Best"
        case .client: return "Provider default"
        }
    }

    func detail(_ provider: CADChatProvider) -> String {
        if self == .client {
            return provider == .codex ? "Uses your manual Codex model choice." : "Uses the model and effort configured in your provider’s app."
        }
        let name = provider == .claude ? "Fable on Max/Ultra, Opus on Pro" : provider == .gemini ? "Gemini Neon" : "Astra 6.3"
        let maximum = provider == .gemini ? "Extra high" : "Max"
        switch self {
        case .economy:
            let route = provider == .claude ? "Sonnet for routine work, Opus for CAD" : provider == .gemini ? "Helium for routine work, Neon for CAD" : "Sol for routine work, Astra for CAD"
            return route + ". Skips parallel work and quick replies. Your account limits and billing still apply."
        case .includedMax:
            return (provider == .claude ? "Opus" : name) + " · " + maximum + " every turn. A single agent uses the entry plan model. Your account limits and billing still apply."
        case .auto: return "CAD and verification use " + name + " · " + maximum + ". Research and comparisons use Balanced. Simple navigation uses Fast."
        case .fast: return (provider == .codex ? "Terra 6.1" : provider == .claude ? "Fable on Max/Ultra, Sonnet on Pro" : name) + " · Low"
        case .balanced: return name + " · High"
        case .best: return name + " · " + maximum + " for every request. May take longer and use more of your plan."
        case .client: return ""
        }
    }
}

struct QueuedPrompt: Codable, Identifiable {
    var id = UUID()
    let text: String
    let provider: String
    let model: String
    var quality: String?
    var topic: String?
    var topicID: String { topic ?? "design" }
}

enum ConversationMode: String, Codable {
    case agent, guided
}

struct SubsystemIdea: Codable, Equatable {
    let name, purpose: String

    static func validated(_ value: Any?) -> [Self]? {
        guard let rows = value as? [[String:String]], (2...4).contains(rows.count) else { return nil }
        var seen = Set<String>(), ideas = [Self]()
        for row in rows {
            guard let name = row["name"]?.trimmingCharacters(in:.whitespacesAndNewlines),
                  let purpose = row["purpose"]?.trimmingCharacters(in:.whitespacesAndNewlines),
                  (1...60).contains(name.count), (1...100).contains(purpose.count),
                  !(name + purpose).contains(where:{ $0.isNewline }),
                  seen.insert(name.lowercased()).inserted else { return nil }
            ideas.append(Self(name:name,purpose:purpose))
        }
        return ideas
    }
}

struct CADChatHistory: Codable {
    var handoff: ChatHandoff?
    // nil allows a first offer. An empty list remembers “Keep together”.
    var subsystemIdeas: [SubsystemIdea]?
    var maySuggestSubsystems: Bool { designLink == nil && subsystemIdeas == nil }
    func remainingIdeas(_ titles:Set<String>) -> [SubsystemIdea] {
        guard designLink == nil else { return [] }
        let taken = Set(titles.map { $0.lowercased() })
        return (subsystemIdeas ?? []).filter { !taken.contains($0.name.lowercased()) }
    }
    var designLink: DesignLink?
    var assemblyRecord: AssemblyRecord?
    var conversationMode: ConversationMode?
    var parallelDesign: Bool?
    var permitsTeam: Bool { parallelDesign ?? false }
    var agentLink: String?
    var providerLinks: [String:String]?
    func sessionLink(_ provider: CADChatProvider) -> String? {
        provider == .codex ? agentLink : providerLinks?[provider.rawValue]
    }
    var mode: ConversationMode { conversationMode ?? .agent }

    var goalBrief: GoalBrief?
    var proposedGoals: GoalBrief?
    struct ChosenConcept: Codable, Equatable {
        let id: String
        let reviewVersion: Int
    }
    var chosenConcept: ChosenConcept?
    func chosen(in document: WorkflowDocument) -> WorkflowConcept? {
        guard let chosenConcept, !document.reviewNeedsUpdate,
              chosenConcept.reviewVersion == document.review_version else { return nil }
        return document.review?.concepts.first { $0.id == chosenConcept.id }
    }
    var operatingReview: OperatingReview?
    var lastReview: GoalReview?
    // A sketch lives on its original message. Old project-wide "sketch" fields
    // were implicit attachments and must not migrate to explicit pins.
    var pinnedSketches: [String:String]?
    func sketchForTurn(_ newSketch:String?, in topic:String) -> String? {
        newSketch ?? pinnedSketches?[topic]
    }
    mutating func setSketchPin(_ handle:String?, in topic:String) {
        var pins = pinnedSketches ?? [:]
        pins[topic] = handle
        pinnedSketches = pins.isEmpty ? nil : pins
    }
    var flowStudies: [GoalStudy]?
    var pending: [QueuedPrompt]?
    var queue: [QueuedPrompt] { pending ?? [] }

    var project = "design-" + UUID().uuidString.prefix(12).lowercased()
    var title: String?
    var isDraft: Bool?
    var traceID: String?
    var revision: String? {
        // Sketch handles are valid only against their original base revision.
        // Switching between previews of that base should preserve explicit pins.
        didSet { if revision != oldValue { pinnedSketches = nil } }
    }
    var branch: String?
    var selection: String?
    var topology: CADTopologyReference?
    var turn: String?
    var messages: [CADChatMessage] = []
    var options: [CADChatOption] = []
    var optionsTurn: String?
    var viewedRun: String?

    func pendingOption(viewing run: String?) -> CADChatOption? {
        guard applied == nil else { return nil }
        if let run { return options.first { $0.id == run } }
        return options.count == 1 ? options.first : nil
    }

    func restoredPreview(in items: [ReviewItem]) -> ReviewItem? {
        guard let option = pendingOption(viewing: viewedRun),
              let item = items.first(where: { $0.id == option.id }),
              !item.sample, !item.iteration, item.projectID == project, item.branch == key.branch,
              item.revision == option.revision else { return nil }
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["status"] as? String == "preview",
              manifest["base"] as? String == revision else { return nil }
        return item
    }

    var proposalTurn: String? { optionsTurn ?? turn }
    var applied: String?
    var needsExport: Bool?
    var questions: [CADDesignQuestion]?
    var questionAnswers: [Int: CADQuestionAnswer]?
    var brief: String?
    var composerText: String?
    var topicDrafts: [String:String]?
    var lastTopic: String?
    var sourceHelpTopic: String?
    var customChats: [ProjectConversation]?

    func singleDestination(run: String?) -> WorkspacePanel? {
        guard let turn, queue.isEmpty, questions?.isEmpty != false else { return nil }
        let updates = messages.filter { $0.postTurn == turn }
        guard updates.count == 1, let post = updates.first, post.postedFrom == "design",
              post.cadRun == run, draft(in:post.topicID).isEmpty,
              let destination = WorkspacePanel.threads.dropFirst().first(where:{ $0.id == post.topicID })
        else { return nil }
        return destination
    }

    // Preserve the source for copying when a model repeats a long list in Main.
    var postedReplies: [String:[WorkspacePanel]] {
        var result = [String:[WorkspacePanel]]()
        var posts = [CADChatMessage]()
        for message in messages {
            if message.role == "user" { posts.removeAll() }
            else if message.postTurn != nil { posts.append(message) }
            else if !posts.isEmpty, message.isDialogue, message.visual == nil, message.manufacturing == nil,
                    message.topicID == posts.first?.postedFrom {
                if message.text.count > 450 && !posts.contains(where:{ProjectConversation.validID($0.topicID)}) { result[message.id] = posts.map { .topic($0.topicID) } }
                posts.removeAll()
            }
        }
        return result
    }

    func draft(in topic: String) -> String {
        (topic == "design" ? composerText : topicDrafts?[topic]) ?? ""
    }

    mutating func saveDraft(_ text: String, in topic: String) {
        let value = text.isEmpty ? nil : text
        if topic == "design" { composerText = value }
        else {
            var drafts = topicDrafts ?? [:]
            drafts[topic] = value
            topicDrafts = drafts.isEmpty ? nil : drafts
        }
    }

    // Match both ways. Never infer an answer from card order or a single shared keyword.
    func conceptAnswers(in doc: WorkflowDocument) -> [String:String]? {
        guard let q = questions?.first, q == doc.decision, !doc.reviewNeedsUpdate,
              let concepts = doc.review?.concepts, concepts.count == 2, q.alternatives.count == 1 else {return nil}
        let values = [q.suggestion] + q.alternatives
        guard Set(values).count == 2 else {return nil}
        let ids: [String]
        if let explicit = q.concept_ids {
            ids = explicit
        } else {
            // Legacy reviews have neither IDs nor a guaranteed sort order.
            ids = values.enumerated().compactMap { i,value in
                let title = ChatDecisions.Choice(value).title.lowercased()
                let matches = concepts.filter { c in
                    if let views = q.views, views.indices.contains(i), c.diagram?.view == views[i] {return true}
                    return c.name.lowercased() == title || c.id.replacingOccurrences(of:"_",with:" ") == title
                }
                return matches.count == 1 ? matches[0].id : nil
            }
        }
        guard ids.count == 2, Set(ids).count == 2, Set(ids) == Set(concepts.map(\.id)) else {return nil}
        return Dictionary(uniqueKeysWithValues:zip(ids,values))
    }

    var questionText: String? {
        questions.map { $0.map(\.text).joined(separator: "\n\n") }
    }

    var designAnswers: String? {
        guard let question = questions?.first,
              let answer = questionAnswers?[0]?.value(for: question) else { return nil }
        return answer
    }

    var transcript: String {
        var entries = messages.map { $0.author + "\n" + $0.text }
        if let questionText { entries.append("Design questions\n" + questionText) }
        return entries.joined(separator: "\n\n")
    }

    var key: CADProjectKey { .init(project: project, branch: branch ?? "main") }
    var draftProject: String? { isDraft == true && revision == nil ? project : nil }
    var displayName: String { title ?? (draftProject != nil ? "New Project" : project) }
}

enum CADChatProvider: String, CaseIterable, Identifiable {
    case codex, claude, gemini, chatgpt
    var id: String { rawValue }
    var title: String {
        switch self {
        case .codex: return "ChatGPT via Codex"
        case .claude: return "Claude via Claude Code"
        case .gemini: return "Gemini via Antigravity"
        case .chatgpt: return "ChatGPT plan"
        }
    }

    static var available: [CADChatProvider] {
        ProcessInfo.processInfo.environment["MCCAD_CHATGPT_LOCAL_PILOT"] == "1"
            ? allCases : [.codex, .claude, .gemini]
    }
}

struct CADChatPlanModel: Decodable, Identifiable {
    let id: String
    let title: String
}

struct CADChatPlanAccount: Decodable {
    let connected: Bool
    let has_session: Bool
    let email: String?
    let models: [CADChatPlanModel]
}

struct ChatTurnProgress {
    var activity: ChatActivity?
    let started = Date()
    var completed = 0
    var failed = 0
    var savedBrief = false
    var milestone: String?
    var hasPreview = false
    var detail: String? {
        var lines: [String] = []
        if savedBrief { lines.append("Brief saved") }
        if hasPreview { lines.append("Preview created") }
        if failed > 0 { lines.append("\(failed) failed") }
        else if completed > 0 { lines.append("\(completed) step" + (completed == 1 ? "" : "s") + " done") }
        return lines.isEmpty ? nil : lines.joined(separator: " · ")
    }
}

final class CADChatState: ObservableObject {
    @Published private(set) var history: CADChatHistory
    @Published private(set) var noSelection = false
    @Published private(set) var projects: [CADChatProject]
    @Published private(set) var presentation: CADChatPresentation?
    let previewRequests = PassthroughSubject<CADChatPresentation,Never>()

    @discardableResult
    func viewChatPreview(_ run:String) -> Bool {
        let step=history.messages.compactMap(\.iteration).first(where:{$0.id == run})
        guard step != nil || history.options.contains(where:{$0.id == run}) else {return false}
        previewRequests.send(CADChatPresentation(id:run,iteration:step))
        return true
    }

    @Published private(set) var reviewedEstimate: ProjectEstimate?
    // Current device only. Never write account quotas into the project or its messages.
    @Published private(set) var allowance = [String:PlanReading]()
    @Published private(set) var status: String?
    @Published private(set) var engineeringRefresh = ""
    @Published private(set) var progress = ChatTurnProgress()
    @Published private(set) var queuePaused = true
    private var livePipe: FileHandle?
    @Published private(set) var liveReady = false
    @Published private(set) var steering: UUID?
    var canSteer: Bool {
        running && liveReady && turnTopic == topic && !stopRequested && history.queue.isEmpty
    }

    private func offerLiveReply(_ row: QueuedPrompt) {
        guard liveReady, let pipe = livePipe, steering == nil,
              let bytes = try? JSONSerialization.data(withJSONObject: ["id":row.id.uuidString,"text":row.text]) else { return }
        steering = row.id
        do { try pipe.write(contentsOf: bytes + Data([10])) }
        catch { steering = nil; liveReady = false }
    }

    func prefer(_ key:String, label:String, provider:CADChatProvider, model:String, viewing:String?) {
        guard let index = history.messages.firstIndex(where: { $0.research?.key == key && $0.topicID == topic }),
              let card = history.messages[index].research, card.choices.contains(where: { $0.label == label }),
              card.selected != label, !stopRequested || !running else { return }
        let answer = "I prefer “" + label + "”."
        let prior = history.messages.count + history.queue.count
        if running || !history.queue.isEmpty {
            queueReply(answer, provider:provider, model:model, clearDraft:false)
        } else {
            send(answer, provider:provider, model:model, clearDraft:false, viewing:viewing)
        }
        if history.messages.count + history.queue.count > prior {
            history.messages[index].research?.selected = label
            persist()
        }
    }

    private var stopRequested = false
    private var receivedDone = false
    private var leftOrigin = false
    func finishedGuide(for run:String?) -> Bool {
        guard let run, !running, !leftOrigin, !stopRequested, receivedDone, error == nil,
              topic == turnTopic, history.queue.isEmpty, history.draft(in:"assembly").isEmpty else { return false }
        return history.messages.dropFirst(turnStart).contains { $0.guideReady == true && $0.cadRun == run }
    }
    func pendingDestination(run:String?) -> WorkspacePanel? {
        guard !running, !leftOrigin, !stopRequested, receivedDone, error == nil, draft.isEmpty,
              turnTopic == "design", topic == turnTopic, !progress.hasPreview else { return nil }
        return history.singleDestination(run:run)
    }
    @Published private(set) var error: String?
    @Published private(set) var intakeTask: IntakeTask?
    @Published private(set) var buildingChoice: WorkflowConcept?
    private var turnRun: String?
    private var turnStart = 0
    var turnHasInlineDesign: Bool {
        history.messages.dropFirst(turnStart).contains {
            $0.topicID == turnTopic && ($0.isComparison || $0.research != nil || $0.visual != nil)
        }
    }
    @Published private(set) var running = false
    @Published private(set) var canStop = false
    @Published private(set) var planAccount: CADChatPlanAccount?
    @Published var planModel = ""
    @Published var draft = ""
    @Published private(set) var topic = "design"
    private(set) var turnTopic = "design"

    // Files is a temporary project picker. It must not change the destination of a draft.
    func selectTopic(_ panel: WorkspacePanel?, customID:String? = nil) {
        let next = panel ?? .design
        let destination = customID.flatMap { history.customName($0) != nil ? $0 : nil } ?? next.id
        if running && destination != turnTopic { leftOrigin = true }
        guard next != .files, !noSelection, topic != destination else { return }
        history.saveDraft(draft, in: topic)
        topic = destination
        history.lastTopic = topic
        draft = history.draft(in: topic)
        persist()
    }

    var customID:String? { history.customName(topic) == nil ? nil : topic }

    func addConversation(_ name:String) -> String? {
        guard !noSelection else {return nil}
        let id="custom-"+UUID().uuidString.lowercased().replacingOccurrences(of:"-",with:"")
        let previous=history.customChats
        guard history.registerChat(id:id,name:name) else {return nil}
        guard persist() else { history.customChats=previous; return nil }
        return id
    }

    var currentTopic: WorkspacePanel { WorkspacePanel.topic(topic) }

    func hasDraft(in panel: WorkspacePanel) -> Bool {
        !(topic == panel.id ? draft : history.draft(in: panel.id)).isEmpty
    }
    @Published var placement: JSONObject?
    var canvasContext: ((CADProjectKey) -> JSONObject?)?

    private var process: Process?
    private var suggestion: Process?
    private let desktopDirectory: URL
    private let library: CADChatLibrary
    private var lastSaved: TimeInterval = 0

    init(workspace: URL = AppPaths.workspace) {
        desktopDirectory = workspace.appendingPathComponent("desktop", isDirectory: true)
        let library = CADChatLibrary(workspace: workspace)
        self.library = library
        // A closed workspace is distinct from an intentional new, empty project.
        let closed = FileManager.default.fileExists(atPath: desktopDirectory.appendingPathComponent("no-selection").path)
        let active = closed ? nil : library.active
        history = active ?? CADChatHistory(isDraft: true)
        projects = library.projects
        topic = history.restoredTopic
        turnTopic = history.messages.last?.topicID ?? "design"
        draft = history.draft(in: topic)
        noSelection = closed
        // Migrate the last conversation from older versions and register an empty new workspace.
        persist()
    }

    private var lastAgentArrival: Date?
    func refreshLibrary() { projects = library.projects }

    func discoverAgentProjects() {
        let marker = desktopDirectory.appendingPathComponent("agent-arrival")
        guard let stamp = try? marker.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate,
              lastAgentArrival != stamp else { return }
        lastAgentArrival = stamp
        let known = Set(projects.map(\.id))
        let arrivals = library.projects.filter { !known.contains($0.id) }
        if !arrivals.isEmpty { projects.insert(contentsOf: arrivals, at: 0) }
    }

    func setHandoff(_ item: ChatHandoff?, for key: CADProjectKey, topic source: String) -> Bool {
        guard !running, !noSelection, history.key == key, topic == source else { return false }
        let previous = history.handoff
        let original = draft
        history.handoff = item
        if let item, item.task == draft.trimmingCharacters(in:.whitespacesAndNewlines) {
            draft = ""
        } else if item == nil, let previous, previous.topic == topic, draft.isEmpty {
            draft = previous.task
        }
        guard persist() else { history.handoff = previous; draft = original; return false }
        return true
    }

    func saveDraft() -> Bool { !running && persist() }

    private var closedMarker: URL { desktopDirectory.appendingPathComponent("no-selection") }

    func closeProject() throws {
        guard !running, persist() else { throw ReviewError.invalid("Could not save the current chat.") }
        try Data().write(to: closedMarker, options: .atomic)
        noSelection = true
        switchHistory(to: CADChatHistory(isDraft:true))
    }

    // Capture the originating project and thread before starting work. A late
    // result belongs there even if the user has moved to another conversation.
    func exportRecorder(from topic:String) -> (ManufacturingReceipt,CADProjectKey) throws -> Void {
        let owner = history.key
        return { [self] receipt,key in
            guard key == owner, !receipt.files.isEmpty else { throw ReviewError.invalid("Wrong export project.") }
            if history.key == owner && !noSelection {
                try saveExport(receipt, for:owner, origin:topic)
            } else if var prior = library.history(owner),
                      projects.contains(where:{$0.id == owner}), !noSelection || history.key != owner {
                guard !prior.messages.contains(where:{$0.manufacturing?.folder == receipt.folder}) else { return }
                prior.messages.append(.export(receipt, from:topic))
                try library.save(prior,activate:false)
            } else { throw ReviewError.invalid("The original project is no longer available.") }
        }
    }

    func saveExport(_ receipt: ManufacturingReceipt, for key:CADProjectKey, origin:String? = nil) throws {
        guard history.key == key, !noSelection, !receipt.files.isEmpty else {
            throw ReviewError.invalid("Return to the original project to save these files.")
        }
        if history.messages.contains(where:{ $0.manufacturing?.folder == receipt.folder }) { return }
        history.messages.append(.export(receipt, from:origin ?? topic))
        if !persist() {
            history.messages.removeLast()
            throw ReviewError.invalid("Couldn’t save the files in chat. Save a copy here.")
        }
    }

    func savedEquipment(_ value: ShopInventory) {
        guard !noSelection else { return }
        let label = value.active.map { " · " + $0.name + " preferred" } ?? ""
        let message = CADChatMessage(role:"assistant",text:"Equipment saved on this Mac" + label,
            equipmentSaved:true,cadRun:history.viewedRun,topic:topic)
        history.messages.append(message)
        if !persist() { history.messages.removeLast() }
    }

    func resumeGuide(_ position:GuidePosition, run:String) {
        guard !noSelection, topic == "assembly", !running else { return }
        if let i = history.messages.lastIndex(where:{$0.guideReady == true && $0.cadRun == run}) {
            guard history.messages[i].guidePosition != position else { return }
            history.messages[i].guidePosition = position
        } else {
            history.messages.append(CADChatMessage(role:"assistant",text:"Assembly guide",
                guideReady:true,guidePosition:position,cadRun:run,topic:topic))
        }
        persist()
    }

    func dismissSubsystems() {
        guard !running, topic == "design", let previous = history.subsystemIdeas else { return }
        history.subsystemIdeas = []
        if !persist() { history.subsystemIdeas = previous }
    }

    func submitSubsystem(owner: CADProjectKey, run:String, goals:AssemblyGoals?) throws {
        guard history.key == owner, !running, var link = history.designLink,
              link.kind == .subsystem || link.submittedRuns != nil else {
            throw ReviewError.invalid("Return to the subsystem draft first.")
        }
        let old = history
        link.submittedRuns = goals == nil ? [] : [run]
        link.submissionID = UUID()
        if let goals { link.reviewGoals = goals }
        history.designLink = link
        let text = goals.map { "**Submitted for assembly review**\n\n" + $0.goal } ?? "Withdrew this version from assembly review."
        history.messages.append(CADChatMessage(role:"assistant",text:text,cadRun:run,topic:"design",progressUpdate:true))
        guard persist() else { history = old; throw ReviewError.invalid("Could not save the submission.") }
    }

    func recordDecision(_ review:CandidateReview,action:String,title:String,note:String) throws {
        guard history.assemblyRecord?.review?.candidate == review.candidate else { return }
        let old = history
        history.assemblyRecord?.review = review
        let label = action == "hold" ? "On hold" : "Accepted"
        let text = action == "approve" ? "**Approved assembly**\n\nSnapshot " + String(review.revision.prefix(10)) + " · source designs unchanged." :
            "**" + title + " · " + label + "**\n\n" + note
        history.messages.append(CADChatMessage(role:"assistant",text:text,cadRun:review.run,topic:"design",progressUpdate:true))
        guard persist() else {
            history = old
            throw ReviewError.invalid("The decision was recorded. Refresh the review to see it.")
        }
    }

    func recordAssemblyCheck(_ plan: AssemblyPlan, report: AssemblyReport) throws {
        guard history.key == plan.owner, topic == "design", !running, !noSelection else {
            throw ReviewError.invalid("Return to the design you checked.")
        }
        let text = plan.message(report)
        if let last = history.messages.last, last.cadRun == plan.start.run,
           last.isUpdate, last.text == text { return }
        history.messages.append(CADChatMessage(role:"assistant",text:text,
            cadRun:plan.start.run,topic:"design",progressUpdate:true))
        if !persist() {
            history.messages.removeLast()
            throw ReviewError.invalid("Couldn’t save the assembly check. Try again.")
        }
    }

    func addDesign(_ kind: DesignLink.Kind, title:String, run:String?, focus:String?, seed:DesignSeed?,
                   productFrame:String? = nil) throws {
        guard !running, !noSelection, history.queue.isEmpty, persist() else {
            throw ReviewError.invalid("Finish pending work before creating another design.")
        }
        var child = CADChatHistory()
        child.designLink = DesignLink(kind:kind, project:history.project, branch:history.key.branch,run:run,focus:focus,parentTitle:history.displayName)
        if let productFrame, kind != .final {
            child.designLink?.purpose = "Develop the product group " + productFrame +
                " and its child frames. Preserve its interfaces and the other groups."
        } else if kind == .subsystem {
            child.designLink?.purpose = history.subsystemIdeas?.first { $0.name == title }?.purpose
        }
        if kind == .subsystem || (kind == .prototype && history.designLink?.submittedRuns != nil) {
            child.designLink?.submittedRuns = []
        }
        child.title = title
        child.conversationMode = history.mode
        child.isDraft = false
        // Inherit context as a snapshot. Avoid copying decisions, chat turns or approvals.
        let parent = [history.displayName,history.goalBrief?.summary,history.brief,
                      history.openingRequest].compactMap { $0 }.joined(separator:"\n")
        child.brief = String(parent.prefix(2400))
        child.selection = run == nil ? nil : focus
        if let seed {
            child.project = seed.project
            child.options = [seed.option]
            child.optionsTurn = seed.turn
            child.viewedRun = seed.option.id
            if let record = seed.assembly {
                child.assemblyRecord = record
                let summary = ([record.summary] + record.choices).joined(separator:"\n\n")
                child.messages = [
                    CADChatMessage(role:"assistant",text:"**Final candidate**\n\n" + summary,
                        cadRun:seed.option.id,topic:"design",progressUpdate:true),
                    CADChatMessage(role:"assistant",text:([summary] + record.details + [AssemblyRecord.scope]).joined(separator:"\n\n"),
                        cadRun:seed.option.id,topic:"checks",progressUpdate:true)
                ]
            }
        }
        guard library.history(child.key) == nil else { throw ReviewError.invalid("Choose a new thread.") }
        try library.save(child)
        switchHistory(to:child)
        refreshLibrary()
    }

    func newChat() {
        guard !running, persist() else { return }
        noSelection = false
        switchHistory(to: CADChatHistory(isDraft: true))
        persist()
    }

    func openProject(_ key: CADProjectKey, revision: String? = nil, title: String? = nil,
                     selected: String? = nil, topology: CADTopologyReference? = nil) {
        guard !running else { return }
        if history.key != key {
            guard persist() else { return }
            let saved = library.history(key) ?? CADChatHistory(
                project: key.project, title: title, isDraft: revision == nil, revision: revision,
                branch: key.branch, brief: readBrief(project: key.project, branch: key.branch))
            noSelection = false
            switchHistory(to: saved)
        }
        if let revision, history.revision != revision {
            history.revision = revision
            history.options = []
            history.optionsTurn = nil
            history.applied = nil
            history.needsExport = nil
            history.questions = nil
            history.questionAnswers = nil
            history.selection = nil
            history.topology = nil
        }
        if let title, history.title == nil { history.title = title }
        history.selection = selected
        history.topology = topology
        persist()
    }

    func rememberView(_ item: ReviewItem?) {
        guard let item, item.projectID == history.project, item.branch == history.key.branch,
              !history.options.isEmpty, history.applied == nil, history.viewedRun != item.id,
              history.pendingOption(viewing: item.id) != nil ||
              (item.editableProject != nil && item.revision == history.revision) else { return }
        history.viewedRun = item.id
        persist()
    }

    func adoptedPicture(revision: String, label: String, detail: String) {
        openProject(history.key, revision: revision)
        if history.isDraft == true || history.title == nil { history.title = label }
        history.isDraft = false
        history.messages.append(CADChatMessage(role: "assistant", text: detail, topic: topic))
        persist()
    }

    func attach(project: String, revision: String, branch: String = "main", selected: String?,
                title: String? = nil, topology: CADTopologyReference? = nil) {
        openProject(.init(project: project, branch: branch), revision: revision,
                    title: title, selected: selected, topology: topology)
    }

    private func switchHistory(to saved: CADChatHistory) {
        history = saved
        progress = ChatTurnProgress()
        queuePaused = true
        topic = saved.restoredTopic
        turnTopic = saved.messages.last?.topicID ?? "design"
        draft = saved.draft(in: topic)
        presentation = nil
        error = nil
    }

    func syncDecision(_ question: CADDesignQuestion?) {
        guard history.questions?.first != question else { return }
        history.questions = question.map { [$0] }
        history.questionAnswers = nil
        persist()
    }

    func setQuestionAnswer(_ answer: CADQuestionAnswer, at index: Int) {
        guard !running, history.questions?.indices.contains(index) == true else { return }
        var answers = history.questionAnswers ?? [:]
        guard answers[index] != answer else { return }
        answers[index] = answer
        history.questionAnswers = answers
        persist()
    }

    @discardableResult
    func setMode(_ mode:ConversationMode, reset:Bool = false, provider:CADChatProvider = .codex) -> Bool {
        guard !running, history.queue.isEmpty, placement == nil else {return false}
        let before=history
        history.conversationMode=mode
        if reset {
            if provider == .codex { history.agentLink=nil }
            else { history.providerLinks?[provider.rawValue] = nil }
        }
        if !persist() {history=before;return false}
        return true
    }

    @discardableResult
    func setParallelDesign(_ enabled: Bool) -> Bool {
        guard !running, history.queue.isEmpty, placement == nil, history.mode == .agent else { return false }
        let previous = history
        history.parallelDesign = enabled
        if !persist() { history = previous; return false }
        return true
    }

    func saveGoals(_ plan:GoalBrief?) -> Bool {
        guard !running,history.queue.isEmpty,plan?.valid != false else {return false}
        let original=history
        if history.goalBrief != plan { history.operatingReview = nil }
        history.goalBrief=plan
        if let plan,history.proposedGoals==plan {history.proposedGoals=nil}
        guard persist() else {history=original;return false}
        return true
    }
    @discardableResult
    func confirmOperatingChoice(_ report: OperatingReview, answer: String, version: Int) -> Bool {
        guard !running, history.queue.isEmpty, report.brief_version == version,
              !answer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, answer.utf8.count <= 2600 else {return false}
        let previous = history
        var confirmed = report
        confirmed.answer = answer
        history.operatingReview = confirmed
        if !persist() { history = previous; return false }
        return true
    }

    // A local choice does not run the model. Leave a paused queue and draft untouched.
    func buildChoice(_ concept: WorkflowConcept, answer: String?, provider: CADChatProvider, model: String) {
        guard !running, history.queue.isEmpty, draft.isEmpty else { return }
        let text = (answer ?? concept.name) + "\nBuild this as an editable CAD preview. Keep it unapplied. Label assumptions, check the fit and link the preview to the selected option."
        send(text, provider: provider, model: model, clearDraft: false, viewing: nil, answering: answer != nil)
    }

    var canChooseConcept: Bool { !running && !noSelection && (queuePaused || history.queue.isEmpty) }

    @discardableResult
    func chooseConcept(_ concept:WorkflowConcept?, in document:WorkflowDocument) -> Bool {
        guard canChooseConcept else { return false }
        let previous = history.chosenConcept
        if let concept {
            guard !document.reviewNeedsUpdate, let version=document.review_version,
                  document.review?.concepts.contains(where:{ $0.id == concept.id }) == true else {return false}
            history.chosenConcept = .init(id:concept.id, reviewVersion:version)
        } else {
            history.chosenConcept = nil
        }
        if persist() { return true }
        history.chosenConcept = previous
        return false
    }

    func clearGoalProposal(){ history.proposedGoals=nil;persist() }

    func reviewImage(turn:String?,run:String,overlay:Bool=false)->URL?{
        guard let turn,[turn,run].allSatisfy({ $0.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil }) else {return nil}
        return desktopDirectory.appendingPathComponent("chats/"+turn+"/"+(overlay ? "overlay-":"review-")+run+".png")
    }
    func goalTurn(_ task:GoalTask,text:String,provider:CADChatProvider,model:String,viewing:String?)->Bool{
        guard !running,history.queue.isEmpty,placement==nil else{return false}
        guard CADChatProvider.available.contains(provider),
              provider != .chatgpt || (planAccount?.connected == true &&
              planAccount?.models.contains(where: { $0.id == model }) == true) else {
            error = "Connect a chat account and select a model."
            return false
        }
        send(text,provider:provider,model:model,clearDraft:false,viewing:viewing,goalTask:task)
        return running
    }

    @discardableResult
    func advance(_ task:IntakeTask, provider:CADChatProvider, model:String, version:Int? = nil,
                 command:String? = nil) -> Bool {
        guard !running, history.queue.isEmpty, !noSelection, placement==nil,
              draft.isEmpty || command==draft else { return false }
        let doc=WorkflowState.currentDocument(history.key) ?? WorkflowDocument()
        guard history.canAdvance(doc), version == nil || version==doc.version,
              task != .concepts || doc.review == nil else {
            error="The design review changed. Check the current project before continuing."
            return false
        }
        guard CADChatProvider.available.contains(provider),
              provider != .chatgpt || (planAccount?.connected == true &&
              planAccount?.models.contains(where: { $0.id == model }) == true) else {
            error="Connect a chat account and select a model."
            return false
        }
        send(command ?? task.request,provider:provider,model:model,clearDraft:command != nil,
             advance:task,review:doc)
        return running
    }

    var pinnedSketch: String? { history.pinnedSketches?[topic] }

    func canPinSketch(_ message: CADChatMessage) -> Bool {
        guard message.topicID == topic, let handle = message.sketch,
              history.messages.contains(where: { $0.sketch == handle && $0.topicID == topic }),
              let url = sketchImage(handle)?.deletingLastPathComponent().appendingPathComponent("ink.json"),
              let data = try? Data(contentsOf:url),
              let ink = try? JSONSerialization.jsonObject(with:data) as? JSONObject else { return false }
        return ink["project"] as? String == history.project &&
               ink["branch"] as? String == history.key.branch &&
               ink["base"] as? String == history.revision
    }

    func changeSketchPin(_ message: CADChatMessage?) {
        guard history.queue.isEmpty else { return }
        if let message, !canPinSketch(message) { return }
        let prior = pinnedSketch
        history.setSketchPin(message?.sketch, in:topic)
        if !persist() { history.setSketchPin(prior, in:topic) }
    }

    func sketchImage(_ handle: String) -> URL? {
        guard handle.range(of: #"^[a-f0-9]{32}\.[a-f0-9]{64}$"#, options: .regularExpression) != nil else { return nil }
        return desktopDirectory.appendingPathComponent("sketches/" + handle.prefix(32) + "/view.png")
    }

    func sendSketch(_ handle: String, text: String, pin: Bool = false, provider: CADChatProvider, model: String,
                    viewing: String?, selected: String?, edge: CADTopologyReference?) -> Bool {
        guard !running, history.queue.isEmpty, placement == nil else { return false }
        send(text, provider: provider, model: model, clearDraft: true, viewing: viewing, selected: selected,
             edge: edge, newSketch: handle, pinSketch: pin)
        return running
    }

    func resumeSourceReview(_ review: SourceReview, provider: CADChatProvider, model: String, viewing:String?) {
        guard review.current(history,topic:topic,draft:draft), !running, history.queue.isEmpty else {return}
        send(review.prompt,provider:provider,model:model,clearDraft:review.fromComposer,viewing:viewing,
             answering:review.question != nil,sourceReview:true)
    }

    func submitDesignAnswers(provider: CADChatProvider, model: String) {
        guard let answers = history.designAnswers else { return }
        if let doc = WorkflowState.currentDocument(history.key),
           let links = history.conceptAnswers(in: doc),
           let selected = links.first(where: { $0.value == answers }),
           let concept = doc.review?.concepts.first(where: { $0.id == selected.key }) {
            guard chooseConcept(concept, in: doc) else { return }
        }
        send(answers, provider: provider, model: model, clearDraft: false, viewing: history.viewedRun, answering: true)
    }

    func send(provider: CADChatProvider, model: String, viewing: String?,
              selected: String? = nil, edge: CADTopologyReference? = nil) {
        if running || !history.queue.isEmpty {
            enqueue(provider: provider, model: model)
            return
        }
        if (provider == .chatgpt || history.mode == .guided), IntakeTask.isDone(draft), placement==nil, viewing==nil {
            let doc=WorkflowState.currentDocument(history.key) ?? WorkflowDocument()
            if doc.review == nil && history.canAdvance(doc) {
                advance(.concepts,provider:provider,model:model,version:doc.version,command:draft)
                return
            }
        }
        send(draft, provider: provider, model: model, clearDraft: true, viewing: viewing,
             selected: selected, edge: edge)
    }

    func enqueue(provider: CADChatProvider, model: String) {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, text.utf8.count <= ChatComposer.maxBytes else { return }
        queueReply(text, provider:provider, model:model, clearDraft:true)
    }

    private func queueReply(_ text:String, provider:CADChatProvider, model:String, clearDraft:Bool) {
        let live = canSteer && provider == .codex
        if history.queue.isEmpty { queuePaused = !running || stopRequested }
        let row = QueuedPrompt(text: text, provider: provider.rawValue, model: model, quality: ChatQuality.current.rawValue, topic: topic)
        history.pending = history.queue + [row]
        if clearDraft { draft = "" }
        if !persist() { queuePaused = true }
        else if live { offerLiveReply(row) }
    }

    func removeQueued(_ id: UUID, edit: Bool = false) {
        guard steering != id, let row = history.queue.first(where: { $0.id == id }) else { return }
        if edit {
            guard draft.isEmpty, row.topicID == topic else { return }
            draft = row.text
        }
        history.pending = history.queue.filter { $0.id != id }
        persist()
    }

    func pauseQueue() { queuePaused = true }

    func resumeQueue() {
        guard !history.queue.isEmpty else { return }
        queuePaused = false
        if !running { dispatchNext() }
    }

    private func dispatchNext() {
        guard !running, !queuePaused, let row = history.queue.first else { return }
        guard let provider = CADChatProvider(rawValue: row.provider),
              CADChatProvider.available.contains(provider) else {
            error = "The queued chat provider is unavailable. Edit and resend the message."
            queuePaused = true
            return
        }
        // Resolve the new candidate after the preceding turn. Never re-use a transient part pick.
        let prior = history.pending
        history.pending = Array(history.queue.dropFirst())
        send(row.text, provider: provider, model: row.model, clearDraft: false, viewing: history.viewedRun, queuedTopic: row.topicID, queuedQuality: row.quality)
        if !running {
            history.pending = prior
            queuePaused = true
            if error == nil { error = "Check the selected chat account before resuming." }
            persist()
        }
    }

    private func send(_ message: String, provider: CADChatProvider, model: String, clearDraft: Bool,
                      viewing: String? = nil, selected: String? = nil, edge: CADTopologyReference? = nil,
                      answering: Bool = false, sourceReview:Bool = false, newSketch: String? = nil, pinSketch: Bool = false, goalTask: GoalTask? = nil,
                      advance: IntakeTask? = nil, review: WorkflowDocument? = nil, queuedTopic: String? = nil, queuedQuality: String? = nil) {
        let text = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !running, !text.isEmpty, CADChatProvider.available.contains(provider) else { return }
        if provider == .chatgpt {
            guard planAccount?.connected == true,
                  planAccount?.models.contains(where: { $0.id == model }) == true else { return }
        }
        guard text.utf8.count <= ChatComposer.maxBytes else { error = "Use a shorter design request."; return }

        let turn = UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "")
        var context: JSONObject = ["project": history.project, "branch": history.branch ?? "main"]
        let origin = queuedTopic ?? topic
        context["discussion_topic"] = origin
        if sourceReview {context["source_review"] = true}
        if let name=history.customName(origin) {context["chat_name"] = name}
        if UserDefaults.standard.bool(forKey:"outpaceAutomaticSimulators") {
            context["allow_simulator_download"] = true
        }
        if placement == nil {
            context["offer_subsystems"] = origin == "design" && history.maySuggestSubsystems
        }
        if let goals=history.goalBrief, placement==nil {context["design_goals"]=goals.packet}
        // Dedicated review actions retain their scoped tools. Free chat is never
        // redirected into a questionnaire just because a brief was saved.
        let agent = provider != .chatgpt && placement == nil && history.mode == .agent &&
            goalTask != .discover && advance == nil
        let needsDecision = !agent && placement == nil && history.goalBrief != nil && history.revision == nil &&
            history.options.isEmpty && history.flowStudies?.isEmpty != false && history.operatingReview?.decision == nil
        let discover = goalTask == .discover || (!sourceReview && advance == nil && needsDecision && !answering && newSketch == nil &&
            (goalTask == nil || goalTask == .compare || goalTask == .build))
        if let advance, let review {
            context["goal_task"]=advance.rawValue
            context["intake_version"]=review.version
        } else if discover { context["goal_task"] = "discover" }
        else if let goalTask { context["goal_task"]=goalTask.rawValue }
        if !discover, let report = history.operatingReview, let decision = report.decision,
           (WorkflowState.briefVersion(history.key) ?? 0) == report.brief_version {
            context["operating_choice"] = decision
        }
        if !discover, placement == nil, goalTask != .compare, history.chosenConcept != nil,
           let document=WorkflowState.currentDocument(history.key), let concept=history.chosen(in:document) {
            context["chosen_concept"] = concept.id
        }
        if let sketch = history.sketchForTurn(newSketch, in:origin) { context["sketch"] = sketch }
        let canvas = canvasContext?(history.key)
        if let canvas { context["canvas"] = canvas }
        if let placement { context["placement"] = placement }
        if let prior=history.flowStudies?.last { context["goal_handle"]=prior.handle }
        if let base = history.revision { context["base"] = base }
        if let viewing { context["viewed_run"] = viewing }
        if let part = selected ?? (canvas == nil ? history.selection : nil) { context["selection"] = part }
        if let topology = edge ?? (selected == nil && canvas == nil ? history.topology : nil) {
            context["topology"] = topology.context
        }
        var messages = history.messages
        if answering, let questionText = history.questionText {
            messages.append(CADChatMessage(role: "assistant", text: questionText, decision: history.questions?.first, topic: origin))
        }
        // Keep the shared brief and project agent, but resolve short follow-ups in this topic.
        let recent = messages.filter { $0.isDialogue && $0.topicID == origin }.suffix(advance == nil ? 6 : 8).map {
            ["role": $0.role, "content": String($0.text.prefix(800))]
        }
        let quality = queuedQuality.flatMap(ChatQuality.init(rawValue:)) ?? ChatQuality.current
        var packet: JSONObject = ["action": "prompt", "turn": turn, "text": text, "context": context,
                                   "provider": provider.rawValue, "history": recent]
        if agent {
            packet["agent_mode"]=true
            packet["research"] = !sourceReview && UserDefaults.standard.object(forKey:"outpaceResearch") as? Bool != false
            packet["live_input"] = provider == .codex && goalTask == nil && !answering && newSketch == nil
            packet["parallel_design"] = !sourceReview && provider == .codex && quality != .economy && quality != .includedMax && history.permitsTeam
            if provider == .codex, !sourceReview, newSketch == nil, !answering, goalTask == nil, !discover,
               quality != .economy, quality != .includedMax, quality != .fast, quality != .client || model.isEmpty || model == "gpt-6.3-astra",
               UserDefaults.standard.object(forKey:"outpaceQuickAnswers") as? Bool != false {
                let visible = history.options.first { $0.id == viewing }
                let subject = [history.displayName, visible?.design_title, visible?.label].compactMap { $0 }
                packet["quick_subject"] = String(subject.joined(separator: " · ").unicodeScalars.prefix(340))
            }
            let link=history.sessionLink(provider)
            packet["continued_turn"]=link != nil && link == history.turn
            packet["agent_link"]=link
            packet["personal_context"]=provider == .codex && UserDefaults.standard.bool(forKey:"outpaceAgentPersonalContext")
        }
        if let link = history.designLink {
            let focus = link.focus.map { " Focus on occurrence " + $0 + "." } ?? ""
            let purpose = link.purpose.map { " " + $0 } ?? ""
            let scope = link.kind.label + " · " + history.displayName + "." + purpose + focus
            packet["brief"] = String((scope + " Work only in this independent design. Preserve interfaces with the parent. Parent context at creation:\n" + (history.brief ?? "")).prefix(3000))
        } else if let brief = history.brief { packet["brief"] = String(brief.prefix(3000)) }
        if answering, let question = history.questions?.first { packet["answer_question"] = question.prompt }
        if provider != .chatgpt { packet["quality"] = quality.rawValue }
        if (provider == .chatgpt || (provider == .codex && quality == .client)) && !model.isEmpty {
            packet["model"] = model.trimmingCharacters(in: .whitespaces)
        }
        if history.applied == nil, let previous = history.proposalTurn {
            if let choice = history.pendingOption(viewing: viewing ?? history.viewedRun),
               choice.kind != "electromechanical", choice.kind != "restore" {
                packet["candidate"] = ["turn": previous, "option": choice.id, "revision": choice.revision]
            }
        }
        // A single owner for the preliminary reply. Only this tiny packet goes to Luna.
        let subject = packet.removeValue(forKey: "quick_subject") as? String
        guard launch(packet, stoppable: true, initialStatus: "Starting " + provider.title) else { return }
        if let subject, text.count <= 700 {
            requestSuggestion(["turn":turn, "text":text, "quick_subject":subject,
                               "selection":context["selection"] as? String ?? "",
                               "brief":String((packet["brief"] as? String ?? "").unicodeScalars.prefix(280))])
        }

        turnTopic = origin
        turnStart = history.messages.count
        turnRun = viewing
        if let chosen = context["chosen_concept"] as? String {
            buildingChoice = WorkflowState.currentDocument(history.key)?.review?.concepts.first { $0.id == chosen }
        }
        intakeTask=advance
        if !history.options.isEmpty && history.optionsTurn == nil { history.optionsTurn = history.turn }
        history.turn = turn
        if pinSketch, let newSketch { history.setSketchPin(newSketch, in:origin) }
        messages.append(CADChatMessage(role: "user", text: text, sketch: newSketch, intake:advance?.rawValue, cadRun:viewing, topic:origin))
        history.messages = messages
        if clearDraft { draft = "" }
        persist()
    }

    func previewDrawing(_ edit: JSONObject, run: String?, title: String) {
        guard !running, history.queue.isEmpty else { return }
        var context: JSONObject = ["project":history.key.project, "branch":history.key.branch]
        if let base = history.revision { context["base"] = base }
        if let run { context["viewed_run"] = run }
        if let sketch = edit["sketch"] { context["sketch"] = sketch }
        let turn = UUID().uuidString.lowercased().replacingOccurrences(of:"-",with:"")
        history.turn = turn
        history.options = []
        history.optionsTurn = nil
        history.applied = nil
        history.needsExport = nil
        persist()
        launch(["action":"drawing", "turn":turn, "context":context, "edit":edit, "label":title],
               stoppable:true, initialStatus:"Solving whiteboard dimensions")
    }

    func previewDimension(project: String, revision: String, branch: String, feature: String,
                          dimension: SketchDimensionRow, value: Double) {
        var edit: JSONObject = ["op": dimension.formed ? "feature.dimension" : "sketch.dimension",
                                "id": feature, "dimension": dimension.name,
                                "value": ["value": value, "unit": dimension.unit]]
        if let section = dimension.section { edit["section"] = section }
        previewEdit(project: project, revision: revision, branch: branch, feature: feature, edit: edit, label: nil)
    }

    func previewFeature(project: String, revision: String, branch: String, feature: String, edit: JSONObject, label: String) {
        previewEdit(project: project, revision: revision, branch: branch, feature: feature, edit: edit, label: label)
    }

    private func previewEdit(project: String, revision: String, branch: String, feature: String, edit: JSONObject, label: String?) {
        guard !running else { return }
        attach(project: project, revision: revision, branch: branch, selected: feature)
        let turn = UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "")
        history.turn = turn
        history.options = []
        history.optionsTurn = nil
        history.applied = nil
        history.needsExport = nil
        persist()
        var packet: JSONObject = [
            "action": label == nil ? "dimension" : "feature", "turn": turn,
            "context": ["project": project, "branch": branch, "base": revision, "selection": feature],
            "edit": edit,
        ]
        if let label { packet["label"] = label }
        launch(packet, stoppable: true, initialStatus: "Building feature preview")
    }

    func checkChatGPT() {
        guard !running, CADChatProvider.available.contains(.chatgpt) else { return }
        launch(["action": "chatgpt_status"], stoppable: false, initialStatus: "Checking ChatGPT plan")
    }

    func connectChatGPT() {
        guard !running, CADChatProvider.available.contains(.chatgpt) else { return }
        launch(["action": "chatgpt_connect"], stoppable: true, initialStatus: "Opening ChatGPT sign-in")
    }

    func disconnectChatGPT() {
        guard !running, CADChatProvider.available.contains(.chatgpt) else { return }
        launch(["action": "chatgpt_disconnect"], stoppable: false, initialStatus: "Signing out of ChatGPT")
    }

    func apply(_ option: CADChatOption) {
        if history.applied==nil && option.kind != "restore" && option.ranked_goals != history.goalBrief {
            error="Your priorities changed. Recheck this option before applying it."
            return
        }
        guard !running,
              option.canApply || (history.applied == option.id && history.needsExport == true),
              history.applied == nil || (history.applied == option.id && history.needsExport == true),
              history.options.contains(where: { $0.id == option.id }),
              let turn = history.proposalTurn else { return }
        launch(["action": "apply", "turn": turn, "option": option.id], stoppable: false)
    }

    // The MCP request suspends. Resume on the UI actor before reading the active
    // thread or publishing progress to the review window.
    @MainActor func restoreActivity() async {
        guard !running, !noSelection, placement == nil, progress.activity == nil,
              let trace = history.traceID else { return }
        let key = history.key
        guard let activity = try? await GoalMCP().chatProgress(key),
              !Task.isCancelled, !running, !noSelection, placement == nil, progress.activity == nil,
              history.key == key, history.traceID == trace else { return }
        progress.activity = activity
    }

    func showTrace() {
        guard let id = history.traceID,
              id.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else { return }
        let traces = placement == nil ? desktopDirectory : AppPaths.workspace.appendingPathComponent("desktop")
        let file = traces.appendingPathComponent("traces/" + id + ".jsonl")
        NSWorkspace.shared.activateFileViewerSelecting([file])
    }

    func stop() {
        guard running, canStop, let process, process.isRunning else { return }
        stopRequested = true
        queuePaused = true
        status = "Stopping"
        canStop = false
        cancelSuggestion()
        process.terminate()
    }

    // Keep concrete outputs beside the discussion. Activity telemetry is separate,
    // and progress messages never become dialogue or answer a design question.
    private func appendResult(_ title:String, lines:[String], comparison:[ChatConcept]? = nil) {
        let text = lines.joined(separator:"\n").trimmingCharacters(in:.whitespacesAndNewlines)
        guard !history.messages.isEmpty, !text.isEmpty, text.count <= 16_000 else { return }
        history.messages.append(CADChatMessage(role:"assistant", text:text, cadRun:turnRun, topic:turnTopic,
                                               progressUpdate:true, resultTitle:title, comparison:comparison))
    }

    private func updateBrief(_ markdown: String) {
        guard markdown.count <= 16_000, history.brief != markdown else { return }
        func lines(_ text:String) -> [String] {
            text.split(whereSeparator:\.isNewline).map { $0.trimmingCharacters(in:.whitespaces) }
                .filter { !$0.isEmpty && !$0.hasPrefix("#") }
        }
        let old = lines(history.brief ?? ""), new = lines(markdown)
        let previous = Set(old), current = Set(new)
        let added = new.filter { !previous.contains($0) }
        let removed = old.filter { !current.contains($0) }
        history.brief = markdown
        if !added.isEmpty {
            appendResult("Brief updated", lines:added)
        } else if !removed.isEmpty {
            appendResult("Removed from brief", lines:removed)
        }
        persist()
    }

    private func briefFile(project: String, branch: String) -> URL? {
        guard [project, branch].allSatisfy({
            $0.range(of: "^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$", options: .regularExpression) != nil
        }) else { return nil }
        return desktopDirectory
            .appendingPathComponent("briefs", isDirectory: true)
            .appendingPathComponent(project, isDirectory: true)
            .appendingPathComponent(branch + ".md")
    }

    private func readBrief(project: String, branch: String) -> String? {
        guard let file = briefFile(project: project, branch: branch),
              let value = try? String(contentsOf: file, encoding: .utf8), value.count <= 16_000 else { return nil }
        return value
    }

    @discardableResult
    private func persist() -> Bool {
        guard !noSelection else { return true }
        do {
            var snapshot = history
            snapshot.saveDraft(draft, in: topic)
            try library.save(snapshot)
            if FileManager.default.fileExists(atPath: closedMarker.path) {
                try FileManager.default.removeItem(at: closedMarker)
            }
            let project = CADChatProject(snapshot)
            if let index = projects.firstIndex(where: { $0.id == project.id }) {
                if projects[index] != project { projects[index] = project }
            } else {
                projects.insert(project, at: 0)
            }
            if let brief = history.brief, let file = briefFile(project: history.project, branch: history.key.branch) {
                try FileManager.default.createDirectory(at: file.deletingLastPathComponent(),
                    withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                try Data(brief.utf8).write(to: file, options: .atomic)
            }
            lastSaved = Date.timeIntervalSinceReferenceDate
            return true
        } catch {
            self.error = "Could not save the local conversation."
            return false
        }
    }

    // Start alongside --chat so the small model does not wait for CAD, MCP or sketch loading.
    private func requestSuggestion(_ subject: JSONObject) {
        guard let executable = Bundle.main.executableURL,
              let bytes = try? JSONSerialization.data(withJSONObject:subject) else { return }
        let child = Process(), input = Pipe(), output = Pipe()
        child.executableURL = executable
        child.arguments = ["--quick-answer"]
        child.standardInput = input
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        do {
            try child.run()
            suggestion = child
            try input.fileHandleForWriting.write(contentsOf: bytes)
            try input.fileHandleForWriting.close()
        } catch {
            cancelSuggestion()
            return
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let reply = output.fileHandleForReading.readDataToEndOfFile()
            child.waitUntilExit()
            DispatchQueue.main.async {
                guard let self, self.suggestion === child else { return }
                self.suggestion = nil
                guard child.terminationStatus == 0,
                      let message = try? JSONSerialization.jsonObject(with:reply) as? JSONObject,
                      message["event"] as? String == "quick_answer" else { return }
                self.receive(message)
            }
        }
    }

    private func cancelSuggestion() {
        if let suggestion, suggestion.isRunning { suggestion.terminate() }
        suggestion = nil
    }

    @discardableResult
    private func launch(_ request: JSONObject, stoppable: Bool, initialStatus: String? = nil) -> Bool {
        guard let executable = Bundle.main.executableURL else { return false }
        let child = Process()
        child.executableURL = executable
        child.arguments = ["--chat"]
        var environment = ChatDestination.clientEnvironment()
        if placement != nil {
            environment["MCCAD_STUDIO_DIR"] = DesignStudio.Bridge.storageLocation.path
        }
        child.environment = environment
        let input = Pipe()
        let output = Pipe()
        child.standardInput = input
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        do {
            let bytes = try JSONSerialization.data(withJSONObject: request) + Data([10])
            try child.run()
            try input.fileHandleForWriting.write(contentsOf: bytes)
            if request["live_input"] as? Bool == true {
                let pipe = input.fileHandleForWriting
                _ = fcntl(pipe.fileDescriptor, F_SETNOSIGPIPE, 1)
                livePipe = pipe
            } else { try input.fileHandleForWriting.close() }
        } catch {
            if child.isRunning { child.terminate() }
            self.error = error.localizedDescription
            return false
        }
        turnTopic = topic
        process = child
        progress = ChatTurnProgress()
        receivedDone = false
        stopRequested = false
        leftOrigin = false
        running = true
        canStop = stoppable
        error = nil
        status = initialStatus ?? (stoppable ? "Starting CAD chat" : "Applying preview")
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            var buffer = Data()
            let stream = output.fileHandleForReading
            while true {
                let bytes = stream.availableData
                if bytes.isEmpty { break }
                buffer.append(bytes)
                while let newline = buffer.firstIndex(of: 10) {
                    let line = Data(buffer[..<newline])
                    buffer.removeSubrange(...newline)
                    guard let message = try? JSONSerialization.jsonObject(with: line) as? JSONObject
                    else { continue }
                    DispatchQueue.main.async { self?.receive(message) }
                }
            }
            child.waitUntilExit()
            DispatchQueue.main.async {
                guard let self else { return }
                self.cancelSuggestion()
                for index in self.history.messages.indices where
                    self.history.messages[index].research?.image.isEmpty == false &&
                    self.history.messages[index].research?.jpeg == nil &&
                    self.history.messages[index].research?.unavailable == nil {
                    self.history.messages[index].research?.unavailable = true
                }
                self.process = nil
                try? self.livePipe?.close()
                self.livePipe = nil
                self.liveReady = false
                self.steering = nil
                self.running = false
                self.intakeTask = nil
                self.buildingChoice = nil
                self.turnRun = nil
                self.canStop = false
                self.status = nil
                if self.stopRequested {
                    let detail = self.progress.savedBrief ? " The brief was saved." : ""
                    self.history.messages.append(CADChatMessage(role: "assistant", text: "Stopped." + detail, topic:self.turnTopic))
                } else if self.error == nil && (!self.receivedDone || child.terminationReason != .exit || child.terminationStatus != 0) {
                    self.error = "Outpace stopped before finishing. Open Show trace for details."
                }
                if var activity = self.progress.activity, activity.state == "running" {
                    activity.state = self.stopRequested ? "stopped" : "interrupted"
                    activity.finished = Date().timeIntervalSince1970
                    self.progress.activity = activity
                }
                if self.stopRequested || self.error != nil || self.progress.failed > 0 ||
                   (self.progress.hasPreview && self.history.options.count > 1) {
                    self.queuePaused = true
                }
                if self.persist() { self.dispatchNext() } else { self.queuePaused = true }
            }
        }
        return true
    }

    // Only the native turn owning the tool can post. Keep the composer, selection
    // and normal assistant response in the conversation that started the work.
    static func threadPost(_ event: JSONObject, history: CADChatHistory, origin: String,
                           run: String?) -> CADChatMessage? {
        guard let turn = history.turn, event["turn"] as? String == turn,
              event["project"] as? String == history.project,
              event["branch"] as? String == history.key.branch,
              let topic = event["topic"] as? String, topic != origin,
              (WorkspacePanel.threads.dropFirst().contains(where: { $0.id == topic }) ||
               ProjectConversation.validID(topic) && event["thread_title"] is String),
              let body = event["text"] as? String,
              !body.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty, body.count <= 16000,
              !history.messages.contains(where:{ $0.postTurn == turn && $0.topicID == topic })
        else { return nil }
        let name=ProjectConversation.validID(topic) ? event["thread_title"] as? String :
            ProjectThreads.title(event["thread_title"] as? String,for:.topic(topic))
        return CADChatMessage(role:"assistant",text:body,cadRun:run,topic:topic,postedFrom:origin,postTurn:turn,threadTitle:name,purpose:(event["purpose"] as? String).map {String($0.prefix(200))})
    }

    func receive(_ message: JSONObject) {
        switch message["event"] as? String {
        case "work_result":
            guard running,
                  let post = WorkResult.receive(message,history:history,origin:turnTopic,run:turnRun),
                  placement == nil || post.work?.tool == "placement_wiring" || post.work?.tool == "run_simulator" else { return }
            history.messages.append(post)
            if !persist() { history.messages.removeLast() }
        case "thread_post":
            guard running, let post = Self.threadPost(message,history:history,origin:turnTopic,run:turnRun) else { return }
            let previous=history.customChats
            if ProjectConversation.validID(post.topicID) {
                guard let name=post.threadTitle, history.registerChat(id:post.topicID,name:name) else {return}
            } else if placement != nil {return}
            history.messages.append(post)
            if !persist() { history.messages.removeLast(); history.customChats=previous }
        case "subsystem_suggestions":
            guard history.maySuggestSubsystems, turnTopic == "design",
                  let ideas = SubsystemIdea.validated(message["suggestions"]) else { return }
            history.subsystemIdeas = ideas
            if !persist() { history.subsystemIdeas = nil }
        case "operating_choice_saved":
            guard let previous = message["previous"] as? Int,
                  let current = message["version"] as? Int,
                  current > previous, current - previous == 1,
                  history.operatingReview?.brief_version == previous,
                  history.operatingReview?.answer != nil else { return }
            history.operatingReview?.brief_version = current
            persist()
        case "operating_context":
            guard let value = message["report"], let bytes = try? JSONSerialization.data(withJSONObject:value),
                  let report = try? JSONDecoder().decode(OperatingReview.self,from:bytes),
                  report.steps.count == 3, report.choices.count >= 2 else {
                error = "Could not read the decision card. Please retry."
                return
            }
            history.operatingReview = report
            persist()
        case "goal_proposal":
            guard let value=message["goals"], let bytes=try? JSONSerialization.data(withJSONObject:value),
                  let plan=try? JSONDecoder().decode(GoalBrief.self,from:bytes),plan.valid else {return}
            history.proposedGoals=plan
            persist()
        case "geometry_review":
            guard let value=message["review"],let bytes=try? JSONSerialization.data(withJSONObject:value),
                  var review=try? JSONDecoder().decode(GoalReview.self,from:bytes) else {return}
            review.turn=history.turn
            history.lastReview=review
            persist()
        case "goal":
            guard let value=message["study"], let data=try? JSONSerialization.data(withJSONObject:value),
                  let study=try? JSONDecoder().decode(GoalStudy.self,from:data) else {
                error="The study could not be displayed. Open the chat trace for the study ID."
                return
            }
            if !(history.flowStudies ?? []).contains(where: { $0.id == study.run }) {
                history.flowStudies=(history.flowStudies ?? []) + [study]
                if history.title == nil { history.title=study.summary.title }
                persist()
            }
        case "engineering":
            if message["recorded"] as? Bool == true { engineeringRefresh = UUID().uuidString }
        case "activity":
            if let value = message["activity"], let bytes = try? JSONSerialization.data(withJSONObject: value),
               let activity = try? JSONDecoder().decode(ChatActivity.self, from: bytes) {
                progress.activity = activity
            }
        case "plan_usage":
            if let reading = PlanReading(message) { allowance[reading.provider] = reading }
        case "trace":
            history.traceID = message["id"] as? String
            persist()
        case "agent_session":
            if let token=message["link"] as? String, token == history.turn {
                if let name=message["provider"] as? String, ["claude","gemini"].contains(name) {
                    var links=history.providerLinks ?? [:]
                    links[name]=token
                    history.providerLinks=links
                } else {
                    history.agentLink=token
                }
                persist()
            }
        case "equipment_proposal":
            if let value = message["machines"], let data = try? JSONSerialization.data(withJSONObject:value),
               let rows = try? JSONDecoder().decode([SuggestedMachine].self,from:data), !rows.isEmpty {
                history.messages.append(CADChatMessage(role:"assistant",text:rows.map(\.label).joined(separator:"   •   "),
                    suggestedMachines:rows,cadRun:turnRun,topic:turnTopic))
                persist()
            }
        case "material_review":
            if let run = message["run"] as? String, run == turnRun, let count = message["count"] as? Int {
                history.messages.append(CADChatMessage(role:"assistant",text:"Material suggestions for \(count) part types · See why and what to check.",
                    materialReview:true,cadRun:run,topic:"make",postedFrom:turnTopic == "make" ? nil : turnTopic))
                persist()
            }
        case "make_plan":
            if let value = message["plan"], let data = try? JSONSerialization.data(withJSONObject:value),
               let plan = try? JSONDecoder().decode(MakePlan.self, from:data), plan.run == turnRun,
               !plan.parts.isEmpty, !plan.parts.contains(where:{$0.copies.isEmpty}) {
                history.messages.append(CADChatMessage(role:"assistant",text:plan.summary,makePlan:plan,
                    cadRun:plan.run,topic:"make",postedFrom:turnTopic == "make" ? nil : turnTopic))
                persist()
            }
        case "make_guide_ready":
            if let run = message["run"] as? String, run == turnRun, let text = message["text"] as? String {
                history.messages.append(CADChatMessage(role:"assistant",text:text,guideReady:true,
                    cadRun:run,topic:"assembly",postedFrom:turnTopic == "assembly" ? nil : turnTopic))
                persist()
            }
        case "manufacturing_files":
            if let value = message["receipt"], let data = try? JSONSerialization.data(withJSONObject:value),
               let receipt = try? JSONDecoder().decode(ManufacturingReceipt.self, from:data),
               receipt.run == turnRun, !receipt.files.isEmpty {
                if !history.messages.contains(where:{$0.manufacturing?.folder == receipt.folder}) {
                    history.messages.append(.export(receipt,from:turnTopic))
                    persist()
                }
            }
        case "steer_ready":
            liveReady = livePipe != nil && running && !stopRequested
            if history.queue.count == 1, !queuePaused, let row = history.queue.first,
               row.topicID == turnTopic, row.provider == "codex" { offerLiveReply(row) }
        case "steer_reply":
            guard let value = message["id"] as? String, let id = UUID(uuidString:value), id == steering,
                  let row = history.queue.first, row.id == id else { return }
            steering = nil
            guard message["accepted"] as? Bool == true else { liveReady = false; return }
            history.pending = Array(history.queue.dropFirst())
            history.messages.append(CADChatMessage(role:"user", text:row.text, cadRun:turnRun, topic:turnTopic))
            if !persist() { queuePaused = true }
            else if !queuePaused, !stopRequested, let next = history.queue.first,
                    next.topicID == turnTopic, next.provider == "codex" { offerLiveReply(next) }
        case "steer_closed":
            liveReady = false
        case "research_finding":
            guard !stopRequested, let key = message["key"] as? String,
                  !history.messages.contains(where:{ $0.research?.key == key }),
                  let value = message["card"], let data = try? JSONSerialization.data(withJSONObject:value),
                  var card = try? JSONDecoder().decode(ResearchFinding.self, from:data),
                  ResearchFinding.link(card.source) != nil, card.choices.isEmpty || card.choices.count == 2 else { return }
            card.key = key
            history.messages.append(CADChatMessage(role:"assistant",text:card.transcript,research:card,cadRun:turnRun,
                                                    topic:turnTopic,progressUpdate:true))
            persist()
        case "research_image":
            guard let key = message["key"] as? String,
                  let i = history.messages.lastIndex(where:{ $0.research?.key == key }) else { return }
            if let jpeg = message["jpeg"] as? String, let bytes = Data(base64Encoded:jpeg), bytes.count <= 256000 {
                history.messages[i].research?.jpeg = bytes
            } else { history.messages[i].research?.unavailable = true }
            persist()
        case "agent_visual":
            if let html=message["html"] as? String, html.utf8.count<=65536,
               let title=message["title"] as? String, !title.isEmpty {
                history.messages.append(CADChatMessage(role:"assistant",text:title,visual:html,cadRun:turnRun,topic:turnTopic))
                persist()
            }
        case "attached":
            guard history.revision == nil, history.options.isEmpty,
                  message["project"] as? String == history.project,
                  message["branch"] as? String == history.key.branch,
                  let revision = message["revision"] as? String else { return }
            history.revision = revision
            history.isDraft = false
            persist()
        case "quick_answer":
            guard running, !stopRequested, let turn = history.turn, message["turn"] as? String == turn,
                  let model = message["model"] as? String, model == "gpt-6-luna",
                  let text = message["text"] as? String, !text.isEmpty, text.count <= 360,
                  let user = history.messages.lastIndex(where: { $0.role == "user" }),
                  history.messages[user...].allSatisfy({ $0.role == "user" || ($0.isUpdate && $0.quickModel == nil) })
            else { return }
            history.messages.append(CADChatMessage(role: "assistant", text: text, cadRun: turnRun,
                                                    topic: turnTopic, progressUpdate: true, quickModel: model))
            persist()
        case "agent_update":
            guard !stopRequested, let text = message["text"] as? String,
                  !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
            history.messages.append(CADChatMessage(role: "assistant", text: text, cadRun: turnRun, topic: turnTopic, progressUpdate: true))
            persist()
        case "status":
            if !stopRequested { status = message["text"] as? String }
        case "tool_finish":
            if message["outcome"] as? String == "failed" { progress.failed += 1 }
            else if message["outcome"] as? String == "completed" {
                progress.completed += 1
                switch message["tool"] as? String {
                case "read_project_workflow": progress.milestone="I’ve read the project brief."
                case "search_project_pdf": progress.milestone="I’ve searched the project references."
                case "set_workflow_review": progress.milestone="I’ve saved the comparison in Options."
                case "set_brief_checks": progress.milestone="I’ve recorded what the preview needs to pass."
                case "design_schema": progress.milestone="I’ve checked the available CAD features."
                case "geometry_measure": progress.milestone="I’ve measured the model."
                case "change_preview","plate_preview": progress.milestone="I’ve created a CAD preview."
                default: break
                }
            }
        case "done":
            receivedDone = true
        case "delta":
            guard let text = message["text"] as? String else { return }
            if let last = history.messages.indices.last, history.messages[last].role == "assistant",
               history.messages[last].topicID == turnTopic, !history.messages[last].isUpdate, history.messages[last].iteration == nil, history.messages[last].visual == nil, history.messages[last].manufacturing == nil, history.messages[last].makePlan == nil, history.messages[last].suggestedMachines == nil, history.messages[last].materialReview != true, history.messages[last].equipmentSaved != true, history.messages[last].guideReady != true, history.messages[last].work == nil {
                history.messages[last].text += text
            } else {
                history.messages.append(CADChatMessage(role: "assistant", text: text, cadRun: turnRun, topic: turnTopic))
            }
            if Date.timeIntervalSinceReferenceDate - lastSaved > 0.5 { persist() }
        case "auth_url":
            guard let address = message["url"] as? String, let url = URL(string: address),
                  url.scheme == "https", url.host == "auth.openai.com", url.port == nil,
                  url.user == nil, url.password == nil, url.path == "/api/accounts/authorize",
                  NSWorkspace.shared.open(url) else {
                stop()
                error = "Could not open the official ChatGPT sign-in page."
                return
            }
        case "account":
            guard let data = try? JSONSerialization.data(withJSONObject: message),
                  let account = try? JSONDecoder().decode(CADChatPlanAccount.self, from: data)
            else { return }
            planAccount = account
            if !account.models.isEmpty && !account.models.contains(where: { $0.id == planModel }) {
                planModel = account.models[0].id
            }
        case "parts_estimate":
            if let value = message["estimate"], let bytes = try? JSONSerialization.data(withJSONObject: value) {
                reviewedEstimate = try? JSONDecoder().decode(ProjectEstimate.self, from: bytes)
            }
        case "workflow_review":
            guard let options = message["directions"] as? [String], !options.isEmpty else { return }
            let snapshot = ChatConcept.snapshot(WorkflowState.currentDocument(history.key),
                                                version:message["version"] as? Int,lines:options)
            appendResult("Design options", lines:options, comparison:snapshot)
            persist()
        case "brief_checks":
            guard let checks = message["labels"] as? [String], !checks.isEmpty else { return }
            appendResult("Checks to run", lines:checks.map { "• " + $0 })
            persist()
        case "brief":
            if let markdown = message["text"] as? String {
                progress.savedBrief = true
                progress.milestone = "I’ve saved the updated brief."
                updateBrief(markdown)
            }
        case "questions":
            guard let data = message["questions"],
                  let encoded = try? JSONSerialization.data(withJSONObject: data),
                  let questions = try? JSONDecoder().decode([CADDesignQuestion].self, from: encoded)
            else { return }
            syncDecision(questions.first)
        case "source_help":
            history.sourceHelpTopic = message["missing"] as? Bool == true ? turnTopic : nil
        case "question_resolved":
            if history.questions?.first?.prompt == message["prompt"] as? String {
                syncDecision(nil)
            }
        case "iteration":
            guard let row = message["checkpoint"],
                  let data = try? JSONSerialization.data(withJSONObject: row),
                  let step = try? JSONDecoder().decode(CADIteration.self, from: data),
                  !history.messages.contains(where: { $0.iteration?.id == step.id })
            else { return }
            history.messages.append(CADChatMessage(role: "assistant", text: step.label + "\n" + step.text,
                                                  cadRun: turnRun, topic: turnTopic, iteration: step))
            presentation = CADChatPresentation(id: step.id, iteration: step)
            persist()
        case "option":
            guard let data = message["option"],
                  let encoded = try? JSONSerialization.data(withJSONObject: data),
                  let option = try? JSONDecoder().decode(CADChatOption.self, from: encoded),
                  !history.options.contains(where: { $0.id == option.id })
            else { return }
            if history.optionsTurn != history.turn {
                history.options = []
                history.optionsTurn = history.turn
                history.viewedRun = nil
                history.applied = nil
                history.needsExport = nil
            }
            // Pin messages from this turn, including drawings sent before the preview.
            // Later options in the same turn get their own subsequent updates.
            if !progress.hasPreview, turnStart < history.messages.count {
                for i in turnStart..<history.messages.count where history.messages[i].work == nil && history.messages[i].manufacturing == nil {
                    history.messages[i].cadRun = option.id
                }
            }
            turnRun = option.id
            progress.hasPreview = true
            history.options.append(option)
            presentation = CADChatPresentation(id: option.id, iteration: nil)
            if history.revision == nil && history.title == nil {
                history.title = option.design_title ?? option.label
            }
            persist()
        case "accepted":
            history.revision = message["revision"] as? String
            history.topology = nil
            history.applied = message["option"] as? String
            history.needsExport = true
            persist()
        case "published":
            history.needsExport = false
            history.messages.append(CADChatMessage(role: "assistant", text: "Revision saved with STEP and GLB files.", topic: turnTopic))
            if let run = message["run"] as? String {
                presentation = CADChatPresentation(id: run, iteration: nil)
            }
            persist()
        case "cancelled":
            stopRequested = true
            status = "Stopped"
        case "error":
            error = message["text"] as? String
        default:
            break
        }
    }
}

struct PlanReading {
    let provider: String
    let summary: String
    let detail: String
    let when = Date()
    var shortLabel: String {
        if Date().timeIntervalSince(when) > 900 { return "Last reading in settings" }
        return summary.contains("%") ? summary + " left" : summary
    }
    init?(_ message: JSONObject) {
        guard let name=message["provider"] as? String, let text=message["summary"] as? String,
              let more=message["detail"] as? String, !text.isEmpty else { return nil }
        provider = name
        summary = text
        detail = more
    }
}
