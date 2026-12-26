import AppKit
import SwiftUI
import SceneKit
import CryptoKit

private let accent = OutpacePalette.teal

enum Inspector: String, CaseIterable, Identifiable {
    case issues = "Checks", features = "Features", mates = "Mates", motion = "Motion", joint = "Fasteners", analysis = "Analysis", thermal = "Thermal", mass = "Mass", delivery = "Delivery", electronics = "Electronics", harness = "Harness", order = "Buy list"
    var id: String { rawValue }
}

private struct SidebarProject: Identifiable {
    let id: CADProjectKey
    let title: String
    let item: ReviewItem?

}

final class OutpaceWorkspace: StudioWorkspace {
    var startupFile: URL?
    @Published var sketchPad: SketchPad?
    @Published var drawingMode = false
    var nextFeature = ""
    func leaveDrawing() {
        drawingMode = false
        sketchPad = nil
    }
    weak var sketchReview: ReviewState?
    weak var sketchChat: CADChatState?

    @MainActor func startSketch(_ chat: CADChatState, readOnly:Bool = false, refreshing:Bool = false) {
        guard let state = sketchReview, refreshing || (!chat.running && chat.history.queue.isEmpty) else { return }
        if let pad=sketchPad, pad.run==state.active?.id, pad.key==chat.history.key,
           pad.base==chat.history.revision, pad.viewOnly==readOnly, page == .design {
            drawingMode=true
            return
        }
        if page == .assembly, let id=assemblyID {
            if let old=sketchPad?.placement, old.thread==id && old.revision==placementRevision {
                drawingMode=true
                return
            }
            let pad = SketchPad(key:placementKey(id),thread:id,revision:placementRevision)
            sketchPad=pad
            drawingMode=true
            Task { await pad.loadStep() }
        } else if page == .design {
            do {
                let pad = try SketchPad(chat:chat,state:state,readOnly:readOnly)
                sketchPad=pad
                drawingMode=true
                let feature = nextFeature
                nextFeature = ""
                Task { await pad.inspect(preferred:feature) }
            } catch { state.problem = error.localizedDescription; leaveDrawing() }
        }
    }

    @MainActor func rebuild(_ chat:CADChatState) async {
        guard let pad=sketchPad, let state=sketchReview, page == .design else { return }
        nextFeature=pad.feature
        await pad.rebuild(chat:chat,state:state)
    }

    @MainActor func modelSketch(_ chat: CADChatState, provider: CADChatProvider, model: String) async {
        guard let pad = sketchPad, let state = sketchReview, page == .design else { return }
        if await pad.submit(chat: chat, state: state, provider: provider, model: model) {
            leaveDrawing()
        }
    }

    let placementChat = CADChatState(workspace: AppPaths.workspace.appendingPathComponent("placement-chats"))
    @Published var removal: TrashRemoval?
    @Published var showLibraries = false
    @Published var showSharing = false
    var joinShared = false
    @Published var fileTrash = (try? FileTrash.read()) ?? FileTrash()
    // A nil destination is the conversation, never an invisible Files selection.
    @Published private(set) var panel: WorkspacePanel?
    @Published private(set) var details = false
    @Published var inspectingSTEP = false
    @Published var canvasPage: CanvasPage = .topic
    var visibleResult:ResultLink? { canvasPage == .detail ? result : nil }
    var visibleIllustration:Bool { canvasPage == .detail && enlargedVisual != nil }
    var canvasTopic:String?
    @Published var enlargedVisual: ExpandedVisual? {
        didSet { if enlargedVisual != nil { result = nil; canvasPage = .detail } }
    }
    @Published var result: ResultLink? {
        didSet { if result != nil { canvasPage = .detail } }
    }
    func show(_ link:ResultLink) {
        enlargedVisual = nil
        result = link
    }
    enum ChatView { case topic, all, files }
    @Published var chatView: ChatView = .topic {
        didSet { if chatView != oldValue { enlargedVisual = nil; result = nil } }
    }
    var allMessages: Bool { chatView != .topic }
    @Published var versionOnly = false
    @Published var guideOpen = true
    func navigate(_ destination: WorkspacePanel?, details: Bool = false, customID:String? = nil) {
        enlargedVisual = nil
        result = nil
        canvasPage = .topic
        // Hide the drawing overlay, but keep its pad when returning to this run.
        if drawingMode { drawingMode = false }
        chatView = .topic
        if destination != panel || customID != nil || sketchChat?.customID != nil { versionOnly = false }
        if destination == .make || destination == .assembly { guideOpen = true }
        if page == .design, let chat = sketchChat {
            let current = sketchReview?.active
            if current == nil || (current?.projectID == chat.history.project && current?.branch == chat.history.key.branch) {
                chat.selectTopic(destination,customID:customID)
            }
        }
        if page == .assembly, placementChat.placement != nil || assemblyID != nil {
            placementChat.selectTopic(destination,customID:customID)
        }
        self.details = details
        panel = destination
    }
    @Published var placementParts: [PlacementInfo.Part] = []
    @Published var inspection: PlacementInfo.Inspection?
    @Published var study: PlacementInfo.Study?
    @Published var sweep: PlacementInfo.Sweep?
    @Published var wireSource: String?
    var stepView: JSONObject = [:]
    @Published var unread: [String: Int] = [:]
    @Published var visibleChanges: [String] = []
    private var inbox = PanelInbox()
    @Published private(set) var topicUpdates: [TopicUpdate] = []
    func updates(for key:CADProjectKey) -> [WorkflowActivityRow] {
        guard inbox.scope == key.project + "/" + key.branch else { return [] }
        return topicUpdates.map(\.activity)
    }
    func placementUpdates(_ id:String) -> [WorkflowActivityRow] {
        guard inbox.scope == "step/" + id else { return [] }
        return topicUpdates.map(\.activity)
    }
    func receiveChanges(_ feed: PanelFeed) {
        inbox.receive(feed, root: AppPaths.workspace.appendingPathComponent("desktop/panel-activity"))
        if topicUpdates != inbox.updates { topicUpdates = inbox.updates }
        if unread != inbox.counts { unread = inbox.counts }
        if visibleChanges != inbox.highlights { visibleChanges = inbox.highlights }
    }

    override func receiveSidebar(_ packet: [String: Any]) {
        if let view = packet["canvas"] as? JSONObject { stepView = view }
        if let report = packet["study"], let data = try? JSONSerialization.data(withJSONObject: report) {
            study = try? JSONDecoder().decode(PlacementInfo.Study.self, from: data)
        }
        if let report = packet["sweep"], let data = try? JSONSerialization.data(withJSONObject: report) {
            sweep = try? JSONDecoder().decode(PlacementInfo.Sweep.self, from: data)
        }
        if let list = packet["parts"], let data = try? JSONSerialization.data(withJSONObject: list) {
            placementParts = (try? JSONDecoder().decode([PlacementInfo.Part].self, from: data)) ?? []
        }
        if let summary = packet["inspection"], let data = try? JSONSerialization.data(withJSONObject: summary) {
            inspection = try? JSONDecoder().decode(PlacementInfo.Inspection.self, from: data)
        }
    }

    override var chatRunning: Bool { placementChat.running }

    func placementKey(_ thread: String) -> CADProjectKey {
        let identity = DesignStudio.Bridge.storageLocation.path + "/" + thread
        let digest = SHA256.hash(data: Data(identity.utf8)).prefix(16).map { String(format: "%02x", $0) }
        return CADProjectKey(project: "step-" + digest.joined())
    }

    var requestedThread:(id:String,panel:WorkspacePanel,customID:String?)?
    override func openConversation(_ thread: String, title: String) {
        result = nil
        placementParts = []
        inspection = nil
        study = nil
        sweep = nil
        wireSource = nil
        stepView = [:]
        placementChat.placement = nil
        placementChat.openProject(placementKey(thread), title: title)
        let target=requestedThread?.id == thread ? requestedThread : nil
        requestedThread=nil
        if page == .assembly {
            let id = target == nil ? placementChat.customID : target?.customID
            navigate(target?.panel ?? .design,customID:id)
        }
    }

    override func selectionChanged(_ thread: String, reference: JSONObject) {
        guard placementChat.history.key == placementKey(thread) else { return }
        placementChat.placement = reference
    }
}

struct ReviewWindow: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @StateObject private var state = ReviewState()
    @ObservedObject var chat: CADChatState
    @ObservedObject var workspace: OutpaceWorkspace
    @State private var nextSharedCheck = Date.distantPast
    @State private var syncingProject = false
    @State private var syncNotice = ""
    @AppStorage(ChatDestination.providerKey) private var sketchProvider: CADChatProvider = .codex
    @AppStorage("codexModelChoice") private var sketchModel = ""
    @State private var inspector = Inspector.issues
    @State private var filter = ""
    @State private var jointIndex = 0
    @State private var harnessRouteID = ""
    @State private var structuralIndex = 0
    private struct TrashPrompt: Identifiable {
        let id = UUID()
        let row: LibraryEntry?
        let version: String
        let count: Int
    }
    @State private var purging = false
    @State private var progressText: String?
    @State private var showingTrash = false
    @State private var projectsExpanded = true
    @State private var blockView: String?
    @State private var requestedStudy: String?
    @State private var showSituation: Bool?
    @State private var discovering = false
    @State private var comparing = false
    @State private var rememberedChoice: String?
    @State private var operatingPick: String?
    @State private var operatingCustom = ""
    @State private var fieldOverview = false
    @State private var routePair: RouteExamples?
    @State private var pendingTrash: TrashPrompt?
    private var trash: FileTrash {
        get { workspace.fileTrash }
        nonmutating set { workspace.fileTrash = newValue }
    }
    @State private var connection = false
    @State private var projectSources = false
    @StateObject private var workflow = WorkflowState()
    private var workflowTab: WorkflowTab { workspace.panel?.workflow ?? .brief }
    private var panels: [WorkspacePanel] {
        switch workspace.page {
        case .design: return standaloneResult == nil ? WorkspacePanel.allCases : [.files, .design, .checks, .make]
        case .assembly: return WorkspacePanel.placementPanels
        default: return [.files]
        }
    }
    @StateObject private var placementWorkflow = WorkflowState()
    @StateObject private var timeline = ProjectTimelineState()
    @State private var reviewingHistory = false
    @State private var assemblyStep: GuideStepView?
    private var showsAssemblyBook: Bool {
        workspace.panel == .assembly && workspace.guideOpen && !workspace.details && !workspace.drawingMode
            && state.comparison == nil && !showInspector && guideItem != nil
    }
    @State private var historyBuild: UUID?
    @State private var historyError: String?

    @StateObject private var engineering = EngineeringState()
    @StateObject private var parts = ProjectPartsState()
    @State private var vendorFit: VendorFitSummary?
    @State private var stepBusy = false
    @State private var showInspector = false
    @State private var itemTab: PartTab = .overview
    @State private var addingDesign: DesignLink.Kind?
    @State private var copyingGroup: SceneContents.Group?
    @State private var topicTool: GoalArea?
    @State private var partCardOpen = true
    @State private var materialFocus = 0
    @State private var trialRun: String?
    @State private var chosenPlan: MakePlan?
    @State private var returningFile: ManufacturingReceipt?
    @State private var returnID = UUID()
    @State private var guideVisit = UUID()
    private var chatWorkspace: Bool {
        workspace.page == .design && standaloneResult == nil && !chat.noSelection && !purging
    }
    @State private var dimensionEdit: SketchDimensionEdit?
    @State private var mateEdit: MatePositionEdit?
    @State private var pathEdit: CADPathAction?
    private let tick = Timer.publish(every: 1.4, on: .main, in: .common).autoconnect()

    @ViewBuilder private func panelContents(_ panel: WorkspacePanel) -> some View {
        if workspace.page == .assembly {
            PlacementPanel(workspace: workspace, panel: panel).id(workspace.assemblyID)
        } else if panel == .simulate {
            VStack(alignment:.leading,spacing:6) {
                if !reviewingHistory, let studies = chat.history.flowStudies, !studies.isEmpty {
                    GoalStudyCard(studies:studies,base:chat.history.revision,select:{ run, step in
                        state.openRun(run,iteration:step)
                        workspace.navigate(.design)
                    },ask:{ text in
                        let provider = CADChatProvider.available.contains(sketchProvider) ? sketchProvider : .codex
                        _ = chat.goalTurn(.compare,text:text,provider:provider,
                            model:provider == .codex ? sketchModel : chat.planModel,viewing:state.active?.id)
                    })
                }
                SimulationPane(ask: prepareChat, available: chat.history.revision != nil,
                               motions: motionOptions.map(\.name), openOptions:showOptions)
            }
        } else if standaloneResult != nil { reviewPanel(panel) }
        else { projectDrawer }
    }

    private var changeFeed: PanelFeed? {
        let reading = workspace.panel?.id ?? (chatWorkspace ? chat.topic : nil)
        var feed = PanelFeed(scope:selectedFile,panel:workspace.chatView == .files ? nil : reading)
        if workspace.page == .assembly {
            guard workspace.openingTitle == nil, let info = workspace.inspection else { return nil }
            feed.assembly(info, workspace: workspace)
        } else if workspace.page == .design && standaloneResult == nil {
            guard workflow.key == chat.history.key else { return nil }
            let sameProject = state.active?.projectID == chat.history.project && state.active?.branch == chat.history.key.branch
            let run = sameProject ? state.active?.id : nil
            feed.native(chat.history.key, history: chat.history, document: workflow.document, items: state.options,
                        estimate: parts.estimate?.run == run ? parts.estimate : nil,
                        checks: engineering.review?.run == run ? engineering.review : nil)
            for row in workflow.externalResults {
                feed.add(row.topic,row.id,row.text,run:row.run,inChat:true)
            }
            if !chat.running, let turn = chat.history.turn, let message = chat.history.messages.last,
               message.role == "assistant", message.topic != nil {
                feed.add(.topic(message.topic), "reply-" + turn, "New reply", inChat:true)
            }
            if let run, state.active?.iteration == false {
                feed.inspections(state,run:run)
                feed.production(parts,run:run)
            }
        }
        return feed
    }

    // Keep the large conditional view types out of the root layout's stack
    // frame. Stable boundaries preserve editor and panel identity on updates.
    @inline(never) private func editorRegion() -> AnyView { AnyView(editors) }
    @inline(never) private func panelRegion(_ panel: WorkspacePanel) -> AnyView { AnyView(panelContents(panel)) }
    @inline(never) private func viewportRegion() -> AnyView { AnyView(viewport) }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                sidebar
                if let panel = workspace.panel, panels.contains(panel), !chatWorkspace, panel != .files,
                   !(workspace.page == .assembly && panel == .design),
                   !(workspace.page == .design && panel == .design && standaloneResult?.hasCableReview == true) {
                    VStack(spacing: 0) {
                        PanelHighlights(workspace: workspace)
                        panelRegion(panel)
                    }.frame(width: workspace.page == .assembly || standaloneResult != nil ? 256 : 268)
                    Divider()
                }
                editorRegion()
            }
            .onChange(of: workspace.visibleResult?.id) { _,_ in state.publishContext() }
            .onChange(of: changeFeed, initial: true) { _, feed in
                if let feed { workspace.receiveChanges(feed) }
                else { workspace.unread = [:]; workspace.visibleChanges = [] }
                state.publishContext()
            }
            .onChange(of: workspace.details) { _, open in
                if open { partCardOpen = false }
                state.publishContext()
            }
            .onChange(of: state.part) { _, selection in
                partCardOpen = selection != nil
                if selection != nil { showInspector = false }
                itemTab = workspace.panel == .parts ? .cost : .overview
            }
            .onChange(of: workspace.panel) { _, panel in
                if panel != .environment { state.endPlacement() }
                if workspace.page == .design {
                    partCardOpen = panel != .make && panel != .assembly && !workspace.details
                    if panel != .make { chosenPlan = nil; materialFocus = 0; returningFile = nil }
                    itemTab = panel == .parts ? .cost : .overview
                    showSituation = panel == .environment
                    if panel != .design { showInspector = false }
                    if panel != .options { requestedStudy = nil; blockView = nil }
                    if panel != .files { showingTrash = false }
                    if panel == .options {
                        showSituation = false
                        if comparableStudy != nil { compareLatest() }
                    }
                    if panel == .design {
                        showSituation = false
                        requestedStudy = nil
                        if let study=comparableStudy {blockView = study.run}
                    }
                }
                state.publishContext()
            }
            .onChange(of: panels) { _, available in
                if let panel = workspace.panel, !available.contains(panel) { workspace.navigate(.files) }
            }
            .onChange(of: workspace.newFile) { _, _ in newDesign() }
            .onChange(of: state.openedFileID) { _, id in
                if let item = state.options.first(where: { $0.id == id }) { openResult(item) }
            }
            .onChange(of:workspace.page) { _, _ in
                workspace.enlargedVisual = nil
                workspace.result = nil
                workspace.leaveDrawing()
                // A cached STEP can switch directly to a saved conversation.
                if workspace.page == .assembly, workspace.openingTitle != nil { workspace.navigate(.design) }
                NSApp.keyWindow?.makeFirstResponder(nil)
                state.publishContext()
            }
            .onChange(of: workspace.assemblyID) { _, _ in workspace.leaveDrawing(); state.publishContext() }
            .onChange(of: workspace.openingTitle) { _, _ in state.publishContext() }
            .onChange(of: workspace.placementRevision) { _, _ in if workspace.sketchPad?.placement != nil { workspace.leaveDrawing() }; state.publishContext() }
            .onChange(of: workspace.selectedID) { _, _ in state.publishContext() }
            .onChange(of:workspace.openFile) { _, _ in chooseCAD() }
            .onChange(of:workspace.problem) { _, problem in
                if let problem {state.problem=problem;workspace.problem=nil}
            }
        }
        .background(MoveUndoKeys {
            if workspace.drawingMode { return workspace.sketchPad?.undo() ?? false }
            switch workspace.page {
            case .assembly: return workspace.undoPlacement()
            case .design: return state.undoOffset()
            default: return false
            }
        })
        .disabled(purging)
        .navigationTitle(currentTitle)
        .textSelection(.enabled)
        .background(Color(nsColor: .windowBackgroundColor))
        .frame(minWidth: 1040, minHeight: 690)
        .task(id: (state.active?.id ?? "") + chat.engineeringRefresh) {
            await engineering.load(state.active?.sample == false ? state.active?.id : nil)
        }
        .task(id: pricingRun) {
            state.productionContext = { [weak parts] run, key in parts?.snapshot(run,key) }
            await parts.open(pricingRun)
        }
        .onChange(of: chat.reviewedEstimate) { _, estimate in
            if let estimate, estimate.run == pricingRun { parts.show(estimate) }
        }
        .onReceive(tick) { _ in
            progressText = LibraryManager.status
            guard !purging else { return }
            if let saved = try? FileTrash.read(), saved != trash { trash = saved }
            state.refresh(files: handleFiles,preview:handleDesignPreview)
            workflow.refresh()
            if let id = workspace.assemblyID {
                placementWorkflow.open(workspace.placementKey(id))
            }
            chat.discoverAgentProjects()
            checkSharedUpdates()
        }
        .onChange(of: fileSnapshot, initial: true) { _, snapshot in
            do { try snapshot.publish() } catch { state.problem = error.localizedDescription }
        }
        .onAppear {
            state.workspace = workspace
            workspace.sketchReview = state
            workspace.sketchChat = chat
            chat.canvasContext = { [weak state] key in state?.chatCanvas(key) }
            workspace.placementChat.canvasContext = chat.canvasContext
            state.refresh(followResults: false)
            do {
                trash = try FileTrash.read()
                let hidden = Set(trash.entries.map(\.id))
                if hidden.contains(LibraryEntry.design(chat.history.key)) { try chat.closeProject() }
                if let board = workspace.pending?["id"], hidden.contains(LibraryEntry.board(workspace.placementKey(board))) {
                    workspace.pending = nil
                    workspace.openingTitle = nil
                    workspace.page = .design
                }
            } catch { state.problem = "Could not read Outpace Trash. " + error.localizedDescription }
            showChatProject()
            if chatWorkspace, chat.history.lastTopic != nil { workspace.navigate(chat.currentTopic,customID:chat.customID) }
            else if let tab = state.active?.validationTab { openProjectSection(tab) }
            if let file = workspace.startupFile {
                workspace.startupFile = nil
                routeCAD(file)
            }
        }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.willTerminateNotification)) { _ in
            _ = chat.saveDraft()
            if !workspace.placementChat.draft.isEmpty { _ = workspace.placementChat.saveDraft() }
        }
        .onChange(of: workspace.drawingMode) { _, active in
            if active { state.endPlacement() }
            state.publishContext()
        }
        .task(id: routeStudy?.run) {
            routePair = nil
            guard let study = routeStudy else {return}
            let pair = try? await GoalMCP().routeExamples(study:study,project:chat.history.key)
            if !Task.isCancelled { routePair = pair }
        }
        .onChange(of: chat.history.operatingReview) { _, value in
            if let value, value.answer == nil, chat.turnTopic == chat.topic,
               workspace.panel != .files, chat.draft.isEmpty {
                fieldOverview = false
                operatingPick = value.choices.first { $0.label == rememberedChoice }?.label
                operatingCustom = ""
                showEnvironment()
            }
        }
        .onChange(of: chat.intakeTask) { _, task in
            guard let task else {return}
            discovering=false
            if task == .concepts {showOptions()}
            else {showSituation=false;workspace.navigate(.design)}
        }
        .onChange(of: chat.running) { _, running in
            if running, chat.turnTopic == chat.topic, chat.buildingChoice != nil, state.active == nil, !workspace.drawingMode {
                workspace.navigate(.design)
            }
            if !running {
                workflow.refresh()
                defer { discovering = false; comparing = false }
                guard chat.turnTopic == chat.topic, chat.draft.isEmpty, workspace.visibleResult == nil else { return }
                if chatWorkspace, workspace.chatView == .topic, !workspace.details, !workspace.drawingMode,
                   !workspace.visibleIllustration, !workspace.inspectingSTEP, !reviewingHistory,
                   chat.finishedGuide(for:guideItem?.id) {
                    partCardOpen = false
                    workspace.navigate(.assembly)
                    return
                }
                // Keep the live discussion in view when a comparison is ready.
                // The inline result opens Options when the reader chooses to.
                if chatWorkspace, !discovering, !comparing, chat.turnHasInlineDesign { return }
                // Follow a single answer only if the user is still in Main design.
                // Multiple topics keep their shortcuts together in the original chat.
                if chatWorkspace, workspace.chatView == .topic, !workspace.details, !reviewingHistory,
                   workspace.panel == nil || workspace.panel == .design,
                   !discovering, !comparing, !workspace.drawingMode, !workspace.inspectingSTEP,
                   let destination = chat.pendingDestination(run:state.active?.id) {
                    workspace.navigate(destination)
                    return
                }
                if !discovering && workflow.document.review != nil && !workflow.document.reviewNeedsUpdate &&
                   chat.history.revision == nil && chat.history.options.isEmpty && state.active == nil &&
                   !workspace.drawingMode && workspace.panel == nil {
                    showOptions()
                } else if comparing && !discovering && workspace.panel == .options && chat.history.operatingReview?.answer != nil {
                    showOptions()
                } else if earlyDecisions?.current != nil, !workspace.drawingMode,
                          workspace.panel == nil {
                    showEnvironment()
                }
            }
        }
        .onChange(of: chat.history.key) { _, _ in
            workspace.enlargedVisual = nil
            workspace.result = nil
            workspace.inspectingSTEP = false
            showInspector = false
            showSituation = nil
            rememberedChoice = nil
            operatingPick = nil
            fieldOverview = false
            operatingCustom = ""
            routePair = nil
            discovering = false
            comparing = false
            requestedStudy = nil
            blockView = nil
            workspace.leaveDrawing()
            showChatProject()
        }
        .onChange(of: workflow.document.decision) { _, decision in
            chat.syncDecision(decision)
        }
        .onChange(of: chat.presentation?.id) { _, _ in
            guard let view = chat.presentation, state.followAgent, chatWorkspace, workspace.panel != .files else { return }
            // Reading a sibling chat during a build must not strand the viewport
            // on a temporary checkpoint. Keep the selected thread and its draft.
            let finishPreview = view.iteration == nil && chat.history.options.count == 1 &&
                chat.history.options.first?.id == view.id && !reviewingHistory && workspace.visibleResult == nil &&
                !workspace.drawingMode && !workspace.inspectingSTEP && !workspace.visibleIllustration &&
                (state.active == nil || state.active?.iteration == true && state.active?.projectID == chat.history.project &&
                    state.active?.branch == chat.history.key.branch)
            if chat.turnTopic == chat.topic || finishPreview {
                comparing = false
                showSituation = false
                reviewingHistory = false
                state.openRun(view.id, iteration: view.iteration)
                if (workspace.panel == .options || workspace.panel == .environment) &&
                   chat.history.mode == .guided && chat.draft.isEmpty && chat.turnTopic == chat.topic {
                    workspace.navigate(state.active?.isFlowLayout == true ? .options : .design)
                }
            }
        }
        .onOpenURL { url in
            guard url.isFileURL else { return }
            routeCAD(url)
        }
        .onChange(of: state.active?.id) { _, _ in
            requestedStudy = nil
            if state.validation?.robots != nil || state.validation?.picture != nil { openProjectSection(.cad) }
            if workspace.page == .design, workspace.sketchPad?.run != state.active?.id {
                let keep = workspace.drawingMode && state.active != nil && state.active?.iteration == false
                workspace.leaveDrawing()
                if keep {
                    Task { @MainActor in
                        await Task.yield()
                        if workspace.page == .design && state.active != nil {
                            workspace.startSketch(chat, readOnly:standaloneResult != nil || reviewingHistory, refreshing:true)
                        }
                    }
                }
            }
            chat.rememberView(state.active)
            vendorFit = state.active.flatMap { item in
                let file = item.folder.appendingPathComponent("vendor-fit.json")
                guard let bytes = try? item.checkedFile(file) else { return nil }
                return try? JSONDecoder().decode(VendorFitSummary.self, from: bytes)
            }
            jointIndex = 0
            structuralIndex = 0
            if let analysis = state.structural {
                inspector = .analysis
                state.showStructuralField(analysis.loads.first?.fine.views.first)
            }
            else if state.thermal != nil {
                inspector = .thermal
                state.showThermalField(true)
            }
            else if state.motion != nil { inspector = .motion }
            else if state.joint != nil { inspector = .joint }
            else if let harness = state.harness {
                inspector = .harness
                harnessRouteID = harness.selected ?? harness.candidates.first?.id ?? ""
            }
            else if state.pcb != nil { inspector = .electronics }
            else if state.shop != nil { inspector = .delivery }
            else if state.bom != nil { inspector = .order }
            else if state.mass != nil { inspector = .mass }
            else if state.searchTrial != nil || state.geometry != nil || state.tolerances != nil { inspector = .issues }
            else if inspector == .motion || inspector == .joint || inspector == .analysis || inspector == .thermal || inspector == .mass || inspector == .delivery || inspector == .electronics || inspector == .harness || (inspector == .mates && state.evidence.mates.isEmpty) {
                inspector = .issues
            }
        }
        .sheet(isPresented: $workspace.showSharing) {
            ProjectSharing(key:chat.history.key,
                revision: workspace.page == .design && standaloneResult == nil && !reviewingHistory ? chat.history.revision : nil,
                title:currentTitle, received:showSharedResult, joining:workspace.joinShared)
        }
        .sheet(isPresented: $workspace.showLibraries) { LibraryManager() }
        .sheet(item: $workspace.removal) { EmptyTrashConfirmation(removal: $0) }
        .sheet(isPresented: $projectSources) {
            ConnectionSettings(chat:chat,close:{projectSources=false})
        }
        .sheet(isPresented: $connection) {
            FirstRunScreen(connected:{ client in
                sketchProvider = CADChatProvider(rawValue:client.rawValue) ?? .codex
                connection = false
            },dismiss:{ connection = false },initial:ChatDestination(rawValue:sketchProvider.rawValue) ?? ChatDestination.saved)
            .frame(width:800,height:680).preferredColorScheme(.dark)
        }
        .sheet(item: $dimensionEdit) { edit in
            PositionEditor(title: "Edit " + edit.dimension.title, detail: "Feature " + edit.feature,
                           current: edit.dimension.value, unit: edit.dimension.unit) { value in
                chat.previewDimension(project: edit.project, revision: edit.revision, branch: edit.branch,
                                      feature: edit.feature, dimension: edit.dimension, value: value)
            }
        }
        .sheet(item: $mateEdit) { edit in
            PositionEditor(title: "Edit " + edit.coordinate.id,
                           detail: edit.mate.title, current: edit.coordinate.value,
                           unit: edit.coordinate.unit, limits: edit.coordinate.limits) { value in
                let operation: JSONObject = ["op": "assembly.mate.drive", "id": edit.mate.id,
                                            "values": [edit.coordinate.id: value]]
                chat.previewFeature(project: edit.project, revision: edit.revision, branch: edit.branch,
                                    feature: "mate." + edit.mate.id, edit: operation, label: edit.mate.title)
            }
        }
        .sheet(isPresented: $workspace.inspectingSTEP) {
            VStack(spacing:0) {
                HStack {
                    Label("STEP inspection",systemImage:"cube").font(.headline)
                    Spacer()
                    Button("Back to CAD Chat") { workspace.inspectingSTEP = false }
                        .keyboardShortcut(.cancelAction).disabled(stepBusy)
                }.padding(12)
                StepInspection(measures:measures, saved:chat.history.goalBrief, project:chat.history.key,
                               references:workflow.document.attachments.map(\.filename),
                               setBusy:{ stepBusy = $0 })
            }
            .frame(minWidth:900,idealWidth:1080,minHeight:580,idealHeight:720)
            .interactiveDismissDisabled()
        }
        .sheet(item: $pathEdit) { action in
            CADPathDialog(action: action) { file in
                switch action {
                case .open: routeCAD(file)
                case let .save(project, revision):
                    state.saveProjectFile(file, project: project, revision: revision)
                }
            }
        }
        .sheet(item: $state.projectNameConflict) { conflict in
            ProjectCopyName(file: conflict.file) { state.openCADFile(conflict.file, copyName: $0) }
        }
        .sheet(isPresented: Binding(get: { state.problem != nil },
                                    set: { if !$0 { state.problem = nil } })) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Outpace review").font(.headline)
                ScrollView {
                    Text(state.problem ?? "")
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }.frame(maxHeight: 220)
                HStack {
                    Button("Copy error", systemImage: "document.on.document") {
                        putOnClipboard(state.problem ?? "")
                    }
                    Spacer()
                    Button("Dismiss") { state.problem = nil }
                        .keyboardShortcut(.defaultAction)
                }
            }.padding(20).frame(width: 460)
        }
    }

    private var chatStart:Bool {
        chat.topic == "design" && !workspace.allMessages && !workspace.details &&
        standaloneResult == nil && state.active == nil && !workspace.drawingMode && !chat.running &&
        chat.history.showsFirstMessage(workflow.document, activity:conversationActivity)
    }

    // Leave the conversation in the center until a requested panel or visual needs the canvas.
    private var wideChat:Bool {
        if workspace.enlargedVisual != nil || workspace.result != nil { return false }
        if chatStart {return true}
        if workspace.details { return false }
        if chatWorkspace, state.active == nil, !workspace.drawingMode, !discovering, !comparing,
           !reviewingHistory, chat.history.showsFirstMessage(workflow.document, activity:conversationActivity) { return true }
        if chatWorkspace, (workspace.panel == .files || workspace.panel == nil), state.active == nil,
           !workspace.drawingMode, !discovering, !comparing, !reviewingHistory { return true }
        return (workspace.panel == .files || workspace.panel == nil) &&
            !chat.noSelection && state.active == nil && standaloneResult == nil &&
            !workspace.drawingMode && !reviewingHistory && !discovering && !comparing &&
            chat.history.revision == nil && chat.history.options.isEmpty && chat.history.pinnedSketches == nil &&
            chat.history.operatingReview == nil && chat.history.flowStudies?.isEmpty != false &&
            chat.history.questions?.isEmpty != false && workflow.document.review == nil &&
            workflow.document.evidence.isEmpty && !chat.history.messages.contains(where:{$0.iteration != nil})
    }

    private var editors: some View {
        ZStack {
            if chat.noSelection && standaloneResult == nil {
                ContentUnavailableView {
                    Label("No design open", systemImage:"folder")
                } description: {
                    Text("Choose a project or use the Projects menu to restore one from Trash.")
                } actions: {
                    Button("New Project",action:newDesign)
                    Button("Open CAD…", action: chooseCAD)
                }.frame(maxWidth:.infinity,maxHeight:.infinity)
                    .accessibilityIdentifier("no-open-design").workspacePage(workspace.page == .design)
            } else {
                designContent.workspacePage(workspace.page == .design)
            }
            HStack(spacing: 0) {
                if let id = workspace.assemblyID, workspace.openingTitle == nil,
                   workspace.placementChat.history.key == workspace.placementKey(id) {
                    CADChatPane(chat: workspace.placementChat, active: nil, part: workspace.selectedPart,
                                edge: nil, visibleRun: nil, select: { _, _ in },
                                engineering: engineering, openProjectSection: { _ in }, activity:workspace.placementUpdates(id) + placementReplies(id),
                                workflow: placementWorkflow, reviewingHistory: false, openCustom:{ workspace.navigate(.design,customID:$0) }, placementMode: true,showResult:workspace.show,
                                resumeWiring:{ visitWork($0,focusTrial:true) },pageFocus:placementFocus,switchClient:{ connection=true })
                        .id(id).frame(width:340).background(WorkspaceRail.chatBackground)
                    Divider()
                }
                VStack(spacing:0) {
                    if let link=workspace.result {
                        CanvasTabs(model:"Shared CAD",topic:nil,detail:String(link.result.title.prefix(34)),
                                   current:workspace.canvasPage == .detail ? .detail : .model) {workspace.canvasPage=$0}
                    } else if workspace.placementChat.topic != "design", workspace.assemblyID != nil {
                        CanvasTabs(model:"Shared CAD",topic:nil,detail:nil,current:.model) {_ in}
                    }
                    canvasBar
                    DesignStudio(measures: measures, workspace: workspace, assembly: true)
                        .id(workspace.storageRevision)
                        .overlay { if workspace.page == .assembly { drawingCanvas } }
                        .overlay {
                            if workspace.page == .assembly, workspace.canvasPage == .detail, let link = workspace.result {
                                resultPage(link)
                            }
                        }
                }
            }
            .overlay {
                if let title = workspace.openingTitle {
                    ProgressView("Opening " + title + "…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(Color(nsColor: .windowBackgroundColor))
                }
            }
            .workspacePage(workspace.page == .assembly)
            if workspace.hasDrivetrain {
                DesignStudio(measures: measures, workspace: workspace).workspacePage(workspace.page == .drivetrain)
            }
            if workspace.hasTrials { KitBotLab().workspacePage(workspace.page == .trials) }
        }
    }

    @ViewBuilder private var drawingCanvas:some View {
        if workspace.drawingMode, let pad=workspace.sketchPad {
            SketchChatSheet(pad:pad, running:chat.running, rebuild:{
                Task { await workspace.rebuild(chat) }
            }, send:{
                let provider = CADChatProvider.available.contains(sketchProvider) ? sketchProvider : .codex
                Task { await workspace.modelSketch(chat, provider:provider, model:provider == .codex ? sketchModel : chat.planModel) }
            }).background(Color(nsColor:.windowBackgroundColor)).id(pad.id)
        }
    }

    private func placementReplies(_ id:String) -> [WorkflowActivityRow] {
        guard placementWorkflow.key == workspace.placementKey(id) else { return [] }
        return (placementWorkflow.document.activity ?? []).filter { $0.client != nil }
    }

    private var conversationActivity: [WorkflowActivityRow] {
        let events = workflow.key == chat.history.key ? (workflow.document.activity ?? []) + workflow.externalResults : []
        return events + workspace.updates(for:chat.history.key)
    }

    private var hasElements: Bool {
        guard chatWorkspace, let item = state.active, item.projectID == chat.history.project,
              item.branch == chat.history.key.branch else { return false }
        return !state.contents.references.isEmpty
    }

    private var sceneControls:SceneControls? {
        guard chatWorkspace, state.canArrange, !workspace.drawingMode,
              workspace.visibleResult == nil, !workspace.visibleIllustration,
              let item = state.active, item.projectID == chat.history.project,
              item.branch == chat.history.key.branch else { return nil }
        let environment = workspace.panel == .environment
        guard environment ? hasElements :
                ((workspace.panel == .design || workspace.panel == nil) && (hasElements || state.contents.canGroup))
        else { return nil }
        let canCopy = canChangeDesign && chat.history.queue.isEmpty && !reviewingHistory &&
            item.revision != nil && !item.iteration && !item.sample
        return SceneControls(state:state,environment:environment,openEnvironment:showEnvironment,
                             develop:canCopy ? { copyingGroup = $0 } : nil)
    }

    private var designContent:some View {
        VStack(spacing:0) {
            HStack(spacing: 0) {
                if let item = standaloneResult, item.hasCableReview {
                    let matching = workspace.placementChat.history.messages.contains { $0.work?.wiringRun == item.id }
                    CableServiceRail(focusTrial:trialRun == item.id,item:item,review:state,back:matching && workspace.assemblyID != nil ? {
                        workspace.page = .assembly
                    } : nil).id(item.id).frame(width:318).background(WorkspaceRail.chatBackground)
                } else if standaloneResult != nil {
                    ContentUnavailableView("CAD result", systemImage: "doc.text.magnifyingglass",
                        description: Text("This result has no editable project. Open a project or start a new one to chat."))
                        .frame(width: 255)
                } else {
                    CADChatPane(chat: chat, active: state.active, part: state.part,
                                edge: state.topology,
                                visibleRun: state.active?.id,
                                select: { run, iteration in
                                    if let iteration {
                                        showSituation=false
                                        reviewingHistory=false
                                        state.openRun(run,iteration:iteration)
                                        if state.active?.isFlowLayout == true { showOptions() }
                                        else if state.active?.id == run { workspace.navigate(.design) }
                                    } else {openDesign(run)}
                                },
                                engineering: engineering, openProjectSection: openProjectSection,
                                activity: conversationActivity,
                                workflow: workflow, reviewingHistory: reviewingHistory, openCustom:{ workspace.navigate(.design,customID:$0) }, showResult:openWork,
                                resumeWiring:{ visitWork($0,focusTrial:true) },pageFocus:pageFocus,fallbackFocus:sectionSuggestion,
                                startMarkup:{workspace.startSketch(chat)},
                                openAssembly: chooseCAD,
                                environment: situation == nil && earlyDecisions == nil && chat.history.openingRequest == nil ? nil : showEnvironment,
                                firstMessage:chatStart,switchClient:{connection=true},wide:wideChat,inspectSTEP:{workspace.inspectingSTEP = true},
                                tools:chatTools,threadMenu:AnyView(threadActions),assemblyChat:assemblyChatContext,sceneControls:sceneControls,planSubsystem:planSubsystem)
                        .frame(width:wideChat ? nil : (workspace.panel == .files ? 295 : 420))
                        .background(WorkspaceRail.chatBackground)
                }
                if !wideChat {
                    Divider()
                    designCanvas
                }
            }
            Divider()
            footer
        }
    }

    private var checkSession:CheckSession? {
        guard chatWorkspace, !workspace.details, !workspace.drawingMode, !reviewingHistory,
              !workspace.allMessages, state.comparison == nil,
              workspace.panel != .simulate || motionOptions.isEmpty else {return nil}
        return CheckSession(chat.history,topic:chat.topic,run:state.active?.id)
    }

    private func separatePage(_ session:CheckSession?) -> String? {
        if session != nil {return chat.topic=="checks" ? "Test results" : "Motion checks"}
        if workspace.panel == .make && workspace.guideOpen && !workspace.details && guideItem != nil {return "Make"}
        if showsAssemblyBook {return "Assembly guide"}
        if workspace.panel == .simulate && !motionOptions.isEmpty {return "Motion"}
        if workspace.panel == .environment && (!hasElements || state.proximity != nil) {return "Environment"}
        if workspace.panel == .options && comparableStudy == nil {return "Options"}
        if workspace.panel == .parts && parts.showBed && parts.plan?.run == pricingRun && parts.plan != nil {return "Print bed"}
        if visibleStudy != nil && blockView == nil {return "Layouts"}
        return nil
    }

    private var detailTab:String? {
        if let result=workspace.result { return String(result.result.title.prefix(34)) }
        switch workspace.enlargedVisual {
        case .illustration: return "Illustration"
        case .comparison: return "Comparison"
        case nil: return nil
        }
    }

    private var designCanvas:some View {
        let session=checkSession
        let separate=separatePage(session)
        let shared=chatWorkspace && state.active?.projectID == chat.history.project &&
            state.active?.branch == chat.history.key.branch && state.model != nil &&
            state.comparison == nil && !workspace.drawingMode && state.active?.isFlowLayout != true
        let detail=detailTab
        let page:CanvasPage = detail != nil && (workspace.canvasPage == .detail || !shared && separate == nil) ? .detail :
            separate != nil && (workspace.canvasPage != .model || !shared) ? .topic : .model
        return VStack(spacing:0) {
            if shared && (chat.topic != "design" || detail != nil || separate != nil) {
                let version=chatVersions.firstIndex(where:{$0.id==state.active?.id}).map {" · V" + String($0+1)} ?? ""
                CanvasTabs(model:"Shared CAD" + version,topic:separate,detail:detail,current:page) { workspace.canvasPage=$0 }
            } else if !shared && separate != nil && detail != nil {
                CanvasTabs(model:nil,topic:separate,detail:detail,current:page) { workspace.canvasPage=$0 }
            }
            if page == .detail, let link=workspace.result {
                resultPage(link)
            } else if page == .detail, let visual=workspace.enlargedVisual {
                VisualCanvas(visual:visual,showOptions:showOptions,close:{workspace.enlargedVisual=nil})
            } else if page == .topic, let session {
                CheckSessionView(session:session,title:chat.history.titleForChat(chat.topic),open:openWork)
                    .id(chat.topic + (state.active?.id ?? ""))
            } else if page == .model && shared && separate != nil && session == nil {
                geometryViewport.frame(maxWidth:.infinity,maxHeight:.infinity)
            } else {
                topicCanvas
            }
        }.frame(minWidth:320,maxWidth:.infinity,maxHeight:.infinity)
         .onChange(of:page == .topic ? separate : nil,initial:true) { _,label in
             workspace.canvasTopic=label
             state.publishContext()
         }
         .onDisappear {workspace.canvasTopic=nil}
    }

    @ViewBuilder private var topicCanvas:some View {
        if !wideChat, workspace.panel == .make, workspace.guideOpen, !workspace.details,
                  !workspace.drawingMode, let item = guideItem {
            makeContent(item).frame(minWidth:320,maxWidth:.infinity,maxHeight:.infinity)
        } else if !wideChat {
            if let preview = state.proximity, workspace.panel == .environment, !workspace.drawingMode {
                VStack(spacing:0) {
                    HStack {
                        Label("Placement preview · " + preview.target.title,systemImage:"move.3d")
                            .font(.headline)
                        Spacer()
                        Button("Back to CAD",action:state.endPlacement)
                    }.padding(12)
                    CanvasView(model:preview.scene,reset:state.cameraReset,select:{ _,_ in },
                               cameraChanged:{ _ in state.publishContext() })
                        .accessibilityLabel("Placement preview")
                    Text("Visual only · Saved CAD and checks are unchanged").foregroundStyle(.secondary)
                        .padding(10)
                }.frame(minWidth:320,maxWidth:.infinity,maxHeight:.infinity)
            } else {
                standardCanvas
            }
        }
    }

    private var standardCanvas: some View {
        VStack(spacing:0) {
            canvasBar
            Divider()
            if showsAssemblyBook {
                guideContent
            } else {
                VSplitView {
                    viewportRegion().frame(minHeight:240,idealHeight:520,maxHeight:.infinity)
                        .overlay { if workspace.page == .design { drawingCanvas } }
                    lowerPane
                }
                if showsModelTools && (state.part == nil || !partCardOpen) { selectionStrip }
            }
        }.frame(minWidth:320,maxWidth:.infinity,maxHeight:.infinity)
    }

    private func chooseCAD() {
        state.openCAD(onOpen:routeCAD)
    }

    private func routeCAD(_ file:URL) {
        if ["step","stp"].contains(file.pathExtension.lowercased()) {
            workspace.request("import", file:file)
        } else {
            guard canChangeDesign else { state.problem = "Finish or stop the current operation before opening another design."; return }
            state.openCADFile(file)
        }
    }

    private func openCurrentSTEP() {
        guard let item=state.active, let file=item.step else {return}
        Task {
            do {
                _ = try await Task.detached(priority:.userInitiated) { try item.checkedFile(file).count }.value
                workspace.request("import",file:file,title:item.title + " · Placement copy")
            } catch {state.problem=error.localizedDescription}
        }
    }

    private var currentTitle:String {
        switch workspace.page {
        case .design: return standaloneResult?.title ?? (chat.noSelection ? "Projects" : chat.history.projectName)
        case .assembly: return workspace.openingTitle ?? workspace.assemblyName
        case .drivetrain: return "Drivetrain study"
        case .trials: return "KitBot benchmarks"
        }
    }

    private var projects: [SidebarProject] {
        let available = state.options.compactMap { item -> (CADProjectKey, ReviewItem)? in
            guard let project = item.editableProject else { return nil }
            return (CADProjectKey(project: project, branch: item.branch), item)
        }
        let byProject = Dictionary(grouping: available, by: { $0.0 })
        let saved = chat.projects.map { project in
            let items = byProject[project.id]?.map(\.1) ?? []
            let item = items.first(where: { $0.revision == project.revision }) ?? items.first
            return SidebarProject(id: project.id, title: project.title, item: item)
        }
        var seen = Set(saved.map(\.id))
        let other = available.compactMap { key, item -> SidebarProject? in
            guard seen.insert(key).inserted else { return nil }
            return SidebarProject(id: key, title: item.title, item: item)
        }
        return saved + other
    }

    private func showChatProject() {
        let key = chat.history.key
        let project = projects.first { $0.id == key }
        let current = state.active
        let item = (current?.editableProject == key.project || (current?.validationTab != nil && current?.projectID == key.project)) && current?.branch == key.branch
            && (current?.revision == chat.history.revision || state.validation?.robots != nil) ? current : project?.item
        let preview = chat.history.restoredPreview(in: state.options)
        let study = chat.history.flowStudies?.last
        let checkpoint = state.options.first {
            $0.id == study?.checkpoint?.id && $0.projectID == key.project && $0.branch == key.branch
                && $0.isFlowLayout && study?.base == chat.history.revision
        }
        workflow.open(key)
        // A saved concept without CAD must not reopen another option's mesh.
        if let selected = chat.history.chosen(in:workflow.document) {
            state.showProject(key, item:linkedItem(selected.id))
            showSituation = false
        } else {
            state.showProject(key, item:preview ?? item ?? checkpoint)
            if let focus = chat.history.designLink?.focus, state.model?.names.contains(focus) == true {
                state.select(focus)
                partCardOpen = true
            }
        }
        filter = ""
        reviewingHistory = false
        historyBuild = nil
        historyError = nil
    }

    private func select(_ project: SidebarProject) {
        if !chat.noSelection && standaloneResult == nil && chat.history.key == project.id {
            workspace.page = .design
            workspace.navigate(chat.currentTopic,customID:chat.customID)
            return
        }
        guard canChangeDesign else { return }
        workspace.page = .design
        let saved = chat.projects.contains { $0.id == project.id }
        chat.openProject(project.id, revision: saved ? nil : project.item?.revision, title: project.item?.title)
        if chat.history.key == project.id {
            showChatProject()
            workspace.navigate(chat.currentTopic == .design ? nil : chat.currentTopic,customID:chat.customID)
        }
    }

    private var pricingRun: String? {
        guard let item = state.active, !item.sample, !item.iteration else { return nil }
        return item.id
    }

    private func openProjectSection(_ section: WorkflowTab) {
        guard workspace.page == .design else { return }
        guard let panel = WorkspacePanel.allCases.first(where: { $0.workflow == section }) else { return }
        workspace.navigate(panel, details:section != .concepts && section != .model)
    }

    private func reviewPanel(_ panel: WorkspacePanel) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(panel.rawValue).font(.headline)
            Text("Saved CAD result").foregroundStyle(.secondary)
            if panel == .make {
                ScrollView { projectFiles }
            } else {
                Button("Show inspector") { showInspector = true }
                if state.active?.step != nil {
                    Button("New placement copy") { openCurrentSTEP() }.disabled(workspace.isOpening)
                }
                Text("Open an editable project from Projects to edit the design brief.")
            }
            Spacer()
        }.padding(12)
    }

    private var projectDrawer: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(workspace.panel == .make && workspace.details ? "Exports" : workspace.panel.map { chat.history.threadName($0) } ?? "Design")
                    .font(.headline)
                Spacer()
                if workflowTab == .model {
                    Button(showInspector ? "Hide inspector" : "Inspector") { showInspector.toggle() }
                        .controlSize(.small)
                }
            }.padding(12)
            if workflowTab == .model, state.active?.step != nil {
                Button("New placement copy", systemImage: "cube") { openCurrentSTEP() }
                    .disabled(workspace.isOpening)
                    .help("Position parts in a separate STEP file. The original design stays unchanged.")
                    .padding(.horizontal, 12).padding(.bottom, 10)
            }
            Divider()
            WorkflowPane(tab: workflowTab, workflow: workflow, review: state, chat: chat,
                         adopted: { rev, label, detail in
                             chat.adoptedPicture(revision: rev, label: label, detail: detail)
                             displayRevision(rev, historical: false)
                         }, ask: prepareChat, generate: generate, canGenerate: canGenerate,
                         situation: situation, showContext: showEnvironment,
                         showComparison: comparableStudy == nil ? nil : compareLatest,
                         showOptions:showOptions, options: chat.history.options,
                         project: CADProjectKey(project: state.active?.projectID ?? chat.history.key.project,
                                                branch: state.active?.branch ?? chat.history.key.branch),
                         items: state.options, visibleRun: state.active?.id,
                         applied: chat.history.applied,
                         view: { run in
                            if workspace.panel == .options || workspace.panel == .design {
                                openDesign(run)
                            } else {
                                showSituation = false
                                reviewingHistory = false
                                state.openRun(run)
                                if let tab = state.active?.validationTab { openProjectSection(tab) }
                            }
                         },
                         chatBrief: chat.history.brief,
                         parts: ProjectPartsPane(parts: parts, run: pricingRun, selected: state.part,
                                                swatch: { state.model?.swatch($0) },
                                                highlight: selectPartRow, askRefresh: {
                                                    prepareChat("Refresh vendor prices for the CAD in view.")
                                                }, sourcing: workspace.panel == .purchasing),
                         files: AnyView(projectFiles), history: historyPane,
                         engineering: EngineeringPanel(state: engineering, run: state.active?.id, electrical: workflowTab == .electrical,
                                                       ask: prepareChat, highlight: state.inspectPair, wires: { state.model?.showWires($0) }),
                         vendorFit: vendorFit,
                         highlight: state.highlight)
        }
        .background(.quaternary.opacity(0.10))
    }

    private func prepareChat(_ text: String) {
        let existing = chat.draft.trimmingCharacters(in: .whitespacesAndNewlines)
        chat.draft = existing.isEmpty ? text : existing + "\n\n" + text
    }

    private var historyPane: HistoryPane {
        let key = chat.history.key
        let refresh = [key.project, key.branch, chat.history.revision ?? "",
                       String(chat.history.messages.count), String(state.options.count),
                       String(workflow.document.version), chat.running ? "running" : "idle"].joined(separator: ":")
        return HistoryPane(timeline: timeline, key: key, refreshID: refresh, activeRun: state.active?.id,
                           reviewingHistory: reviewingHistory, building: historyBuild != nil, error: historyError,
                           view: openHistoryStep, returnToCurrent: returnToCurrent,
                           restore: draftRestoreInChat,
                           restoreBrief: { prepareChat("Restore the brief from history step " + $0 + ".") },
                           chatBusy: chat.running)
    }

    private func openHistoryStep(_ step: ProjectTimelineStep) {
        if let run = step.run {
            historyError = nil
            reviewingHistory = step.revision == nil || step.revision != timeline.page?.head
            state.openRun(run, historical: reviewingHistory)
        } else if let revision = step.acceptedRevision {
            displayRevision(revision, historical: revision != timeline.page?.head)
        }
    }

    private func returnToCurrent(_ revision: String) {
        displayRevision(revision, historical: false)
    }

    private func draftRestoreInChat(_ revision: String, head: String) {
        guard !chat.running else { return }
        if chat.history.revision != head {
            chat.openProject(chat.history.key, revision: head)
        }
        prepareChat("Preview restoring CAD revision " + revision + " on this branch.")
    }

    private func displayRevision(_ revision: String, historical: Bool) {
        let key = chat.history.key
        historyError = nil
        if let item = state.options.first(where: {
            $0.editableProject == key.project && $0.branch == key.branch && $0.revision == revision
        }) {
            reviewingHistory = historical
            state.openRun(item.id, historical: historical)
            return
        }
        let ticket = UUID()
        historyBuild = ticket
        Task {
            defer { if historyBuild == ticket { historyBuild = nil } }
            do {
                let bytes = try await DesktopWorkflowCommand.run([
                    "action": "history_view", "project": key.project, "branch": key.branch, "revision": revision,
                ])
                guard historyBuild == ticket, chat.history.key == key else { return }
                let body = try JSONSerialization.jsonObject(with: bytes) as? JSONObject
                if let run = body?["run"] as? String, body?["geometry"] as? String != "empty" {
                    reviewingHistory = historical
                    state.openRun(run, historical: historical)
                } else {
                    historyError = "This revision has no solid geometry."
                }
            } catch {
                if historyBuild == ticket { historyError = error.localizedDescription }
            }
        }
    }

    private var standaloneResult: ReviewItem? {
        guard let item = state.active, item.projectID != chat.history.project || item.branch != chat.history.key.branch
        else { return nil }
        return item
    }

    private func showSharedResult(_ run: String) {
        state.refresh(followResults:false)
        if let item = state.options.first(where:{ $0.id == run }) { openResult(item) }
        workflow.refresh()
    }

    private func checkSharedUpdates() {
        guard !syncingProject, !workspace.showSharing, libraryReady, workspace.page == .design,
              standaloneResult == nil, !reviewingHistory, Date() >= nextSharedCheck else { return }
        nextSharedCheck = Date().addingTimeInterval(5)
        let key = chat.history.key
        guard let (repo,automatic) = ShareCommand.background(key), !chat.noSelection else { syncNotice = ""; return }
        nextSharedCheck = Date().addingTimeInterval(60)
        syncingProject = true
        Task {
            defer { syncingProject = false }
            do {
                if !automatic {
                    _ = try await ShareCommand.grotto(["action":"pulse","repo":repo,"confirm":true])
                    syncNotice = ""
                    return
                }
                let result = try await ShareCommand.call(["action":"sync","repo":repo,"confirm":true,"render":true])
                if ["received","published","current"].contains(result["state"] as? String ?? ""),
                   ShareCommand.background(key)?.0 == repo {
                    _ = try? await ShareCommand.grotto(["action":"pulse","repo":repo,"confirm":true])
                }
                if result["state"] as? String == "published", ShareCommand.background(key)?.0 == repo {
                    // GitHub has the master even when the other Mac misses the short direct offer.
                    Task { _ = try? await ShareCommand.call(["action":"offer","repo":repo,"confirm":true,"seconds":80]) }
                }
                guard chat.history.key == key, workspace.page == .design else { return }
                syncNotice = ""
                if let run = result["run"] as? String, ["received","current"].contains(result["state"] as? String ?? ""),
                   libraryReady, !reviewingHistory, standaloneResult == nil { showSharedResult(run) }
                if result["state"] as? String == "conflict" { syncNotice = "Conflicting edits. Both copies are saved. Open Share to review." }
                if result["state"] as? String == "offline" { syncNotice = "Offline. Will retry sync when this design is idle." }
                if let error = result["render_error"] as? String { syncNotice = error }
            } catch { syncNotice = error.localizedDescription }
        }
    }

    // Project results belong to Versions or History. Reopening one as a new
    // project head would clear pending choices, checks and the sketch.
    private var standaloneReviews: [ReviewItem] {
        let hidden = Set(trash.entries.map(\.id))
        return state.options.filter {
            !$0.sample && !$0.iteration && $0.projectID == nil && $0.editableProject == nil &&
            !hidden.contains(LibraryEntry.review($0.id))
        }
    }

    private func openResult(_ item: ReviewItem,focusTrial:Bool = false) {
        guard canChangeDesign else { return }
        if trash.entries.contains(where: { row in
            row.id == LibraryEntry.review(item.id) || item.projectID.map {
                row.id == LibraryEntry.design(.init(project:$0,branch:item.branch))
            } == true
        }) {
            state.problem = "This design is in Outpace Trash. Restore it from Projects before opening it."
            return
        }
        trialRun = focusTrial ? item.id : nil
        if let project = item.editableProject {
            let key = CADProjectKey(project: project, branch: item.branch)
            chat.openProject(key, revision: item.revision, title: item.title)
            guard chat.history.key == key else { return }
            state.showProject(key, item: item)
        } else { state.showResult(item) }
        workspace.page = .design
        workspace.navigate(item.editableProject == nil ? .design : nil)
    }

    private var canChangeDesign: Bool { !purging && !chat.running && state.operation == nil && !workflow.busy }

    private func newDesign() {
        showingTrash = false
        projectsExpanded = true
        guard canChangeDesign else { state.problem = "Finish or stop the current operation before starting a new design."; return }
        let old = chat.history.key
        chat.newChat()
        guard chat.history.key != old else { return }
        workspace.navigate(nil)
        workspace.page = .design
        showChatProject()
    }

    private var selectedFile: String {
        switch workspace.page {
        case .assembly: return "step/" + (workspace.assemblyID ?? "")
        case .design:
            if let item = standaloneResult { return "result/" + item.id }
            return chat.history.project + "/" + chat.history.key.branch
        default: return ""
        }
    }

    private var activeLibraryID: String {
        if workspace.page == .assembly, let id = workspace.assemblyID {
            return LibraryEntry.board(workspace.placementKey(id))
        }
        if let result = standaloneResult { return LibraryEntry.review(result.id) }
        return chat.noSelection ? "" : LibraryEntry.design(chat.history.key)
    }

    private var libraryReady: Bool {
        canChangeDesign && !workspace.chatRunning && !workspace.isOpening && !workspace.initialising
            && historyBuild == nil && chat.history.queue.isEmpty && workspace.placementChat.history.queue.isEmpty
    }

    private var fileSnapshot: FileSnapshot {
        let hidden = Set(trash.entries.map(\.id))
        var rows = projects.map { project in
            let branch = project.id.branch
            let detail: String
            if branch.hasPrefix("incoming-") { detail = "Incoming · " + String(branch.suffix(6)) }
            else if branch.hasPrefix("outgoing-") { detail = "Local copy · " + String(branch.suffix(6)) }
            else { detail = project.id.project + (branch == "main" ? "" : " / " + branch) }
            return LibraryEntry(id: LibraryEntry.design(project.id), kind: .design, title: project.title, detail:detail)
        }
        rows += workspace.recent.map { board in
            LibraryEntry(id: LibraryEntry.board(workspace.placementKey(board.id)), kind: .step,
                         title: board.title, detail: "STEP · " + board.id.suffix(5))
        }
        let reviews = Set(trash.restoredReviews)
        for result in state.options where result.id == standaloneResult?.id || reviews.contains(LibraryEntry.review(result.id)) {
            rows.append(LibraryEntry(id: LibraryEntry.review(result.id), kind: .review,
                                     title: result.title, detail: "Review · " + result.id.prefix(8)))
        }
        return FileSnapshot(files: rows.filter { !hidden.contains($0.id) }, trash: trash.entries,
                            active: activeLibraryID, ready: libraryReady)
    }

    private func changeFiles(_ operation: String, entry: String?, version: String) throws {
        let snapshot = fileSnapshot
        guard snapshot.ready else { throw ReviewError.invalid("Wait for the current operation to finish, then try again.") }
        guard snapshot.version == version else { throw ReviewError.invalid("Files changed. Refresh Projects and try again.") }
        let moving = operation == "delete" || operation == "start_fresh"
        let source = moving ? snapshot.files : snapshot.trash
        let all = operation == "start_fresh" || operation == "restore_all"
        let chosen = all ? source : source.filter { $0.id == entry }
        let ids = Set(chosen.map(\.id))
        let closesSTEP = workspace.assemblyID.map { ids.contains(LibraryEntry.board(workspace.placementKey($0))) } ?? false
        if moving && closesSTEP && workspace.preview {
            throw ReviewError.invalid("Save or discard the STEP move preview before moving this file to Trash.")
        }
        if moving && closesSTEP && !workspace.placementChat.saveDraft() {
            throw ReviewError.invalid("Could not save the STEP chat draft. Files are unchanged.")
        }
        let original = trash
        trash = try original.applying(operation, selection: chosen)
        if moving {
            let closesActive = ids.contains(snapshot.active) || operation == "start_fresh"
            let closesNative = ids.contains(LibraryEntry.design(chat.history.key))
            if operation == "delete" && (closesActive || closesNative) {
                let remaining = snapshot.files.filter { !ids.contains($0.id) }
                let next = projects.first { project in remaining.contains { $0.id == LibraryEntry.design(project.id) } }
                do {
                    if let next {
                        chat.openProject(next.id,revision:next.item?.revision,title:next.title)
                        guard chat.history.key == next.id else { throw ReviewError.invalid("Could not switch designs.") }
                    } else {
                        try chat.closeProject()
                    }
                } catch {
                    try JSONEncoder().encode(original).write(to: FileTrash.file, options:.atomic)
                    trash=original
                    throw error
                }
            } else if closesActive || closesNative {
                let previous = chat.history.key
                chat.newChat()
                guard chat.history.key != previous else {
                    try JSONEncoder().encode(original).write(to: FileTrash.file, options: .atomic)
                    trash = original
                    throw ReviewError.invalid("Could not save the current chat. Files are unchanged.")
                }
            }
            if closesActive {
                workspace.leaveDrawing()
                workspace.navigate(.files)
                workspace.page = .design
                showChatProject()
            }
            if closesSTEP {
                workspace.assemblyID = nil
                workspace.selectedID = nil
                workspace.selectedPart = nil
                workspace.placementChat.placement = nil
                workspace.placementParts = []
                workspace.inspection = nil
                workspace.stepView = [:]
                workspace.storageRevision += 1
                workspace.initialising = true
            }
        }
        showingTrash = false
        // Publish the changed index before the viewer writes the command receipt.
        // A later onChange includes any asynchronous STEP reload.
        try fileSnapshot.publish()
    }

    private func handleFiles(_ command: ViewerCommand) throws {
        guard let op = command.operation, let version = command.version else {
            throw ReviewError.invalid("A Files action and version are required.")
        }
        if op == "empty_trash" {
            try confirmRemoval(version: version, command: command.id)
            return
        }
        guard workspace.removal == nil else { throw ReviewError.invalid("Finish the Trash confirmation first.") }
        if op == "open" {
            let snapshot = fileSnapshot
            guard snapshot.ready, snapshot.version == version, command.created + 30 >= Date().timeIntervalSince1970,
                  let row = snapshot.files.first(where: { $0.kind == .design && $0.id == command.entry }) else {
                throw ReviewError.invalid("Refresh Projects and choose an available design.")
            }
            guard chat.draft.isEmpty, workspace.placementChat.draft.isEmpty, !workspace.preview,
                  !workspace.drawingMode, !state.delta.contains(where: { $0 != 0 }),
                  !syncingProject, !workspace.showSharing else {
                throw ReviewError.invalid("Finish your current edits before opening another design.")
            }
            openEntry(row)
            guard !chat.noSelection, LibraryEntry.design(chat.history.key) == row.id else {
                throw ReviewError.invalid("Could not open the selected design.")
            }
            return
        }
        try changeFiles(op, entry: command.entry, version: version)
    }

    private func confirmRemoval(version: String, command: String? = nil) throws {
        let snapshot = fileSnapshot
        guard workspace.removal == nil, snapshot.ready, snapshot.version == version,
              !snapshot.trash.isEmpty, !snapshot.trash.contains(where: { $0.id == snapshot.active }),
              try FileTrash.read() == trash else {
            throw ReviewError.invalid("Files changed or are busy. Review Trash and try again.")
        }
        workspace.navigate(.files)
        showingTrash = true
        workspace.removal = TrashRemoval(entries: snapshot.trash) { accepted in
            workspace.removal = nil
            guard accepted else {
                do { try TrashRemoval.receipt(command, status: "cancelled") }
                catch { state.problem = error.localizedDescription }
                return
            }
            Task { await purge(snapshot, command: command) }
        }
    }

    @MainActor private func purge(_ snapshot: FileSnapshot, command: String?) async {
        defer { purging = false }
        do {
            guard fileSnapshot == snapshot, try FileTrash.read() == trash else {
                throw ReviewError.invalid("The Files list changed. Review Trash again.")
            }
            purging = true
            let ids = snapshot.trash.map(\.id)
            let placement = workspace.placementChat
            if ids.contains(LibraryEntry.board(placement.history.key)) {
                placement.newChat()
                guard !ids.contains(LibraryEntry.board(placement.history.key)) else {
                    throw ReviewError.invalid("Could not close the STEP conversation.")
                }
            }
            try TrashRemoval.receipt(command, status: "running")
            _ = try await DesktopWorkflowCommand.run(["action": "empty_trash", "expected_ids": ids, "confirm": true])
            workspace.recent.removeAll { ids.contains(LibraryEntry.board(workspace.placementKey($0.id))) }
            chat.refreshLibrary()
            placement.refreshLibrary()
            state.refresh(followResults: false)
            trash = try FileTrash.read()
            showingTrash = false
            purging = false
            try fileSnapshot.publish()
            try TrashRemoval.receipt(command, status: "applied")
        } catch {
            state.problem = error.localizedDescription
            try? TrashRemoval.receipt(command, status: "rejected", error: error.localizedDescription)
        }
    }

    private func requestFiles(_ op: String, _ row: LibraryEntry? = nil) {
        let snapshot = fileSnapshot
        if op == "delete" || op == "start_fresh" {
            pendingTrash = TrashPrompt(row: row, version: snapshot.version, count: snapshot.files.count)
        } else {
            do { try changeFiles(op, entry: row?.id, version: snapshot.version) }
            catch { state.problem = error.localizedDescription }
        }
    }

    private func openEntry(_ row: LibraryEntry) {
        switch row.kind {
        case .design:
            if let project = projects.first(where: { LibraryEntry.design($0.id) == row.id }) { select(project) }
        case .step:
            if let board = workspace.recent.first(where: { LibraryEntry.board(workspace.placementKey($0.id)) == row.id }) {
                workspace.request("resume", id: board.id)
            }
        case .review:
            if let result = state.options.first(where: { LibraryEntry.review($0.id) == row.id }) { openResult(result) }
        }
    }

    private var trashList:some View {
        VStack(spacing:10) {
            HStack {
                Text("Trash").font(.headline)
                Spacer()
                Button("Done") {showingTrash=false}
            }
            ScrollView {
                LazyVStack(alignment:.leading,spacing:6) {
                    if trash.entries.isEmpty { Text("Trash is empty").foregroundStyle(.secondary) }
                    ForEach(trash.entries) { row in
                        HStack {
                            Text(row.title).lineLimit(2).help(row.detail)
                            Spacer()
                            Button { requestFiles("restore",row) } label:{
                                Image(systemName:"arrow.uturn.backward.circle")
                            }.accessibilityLabel("Restore " + row.title).help("Restore project")
                                .accessibilityIdentifier("restore/" + row.id)
                                .disabled(!libraryReady)
                        }.padding(.vertical,4)
                    }
                }
            }
            HStack {
                Button("Restore All") { requestFiles("restore_all") }
                Button(purging ? "Emptying…" : "Empty Trash…", role:.destructive) {
                    do { try confirmRemoval(version:fileSnapshot.version) }
                    catch { state.problem=error.localizedDescription }
                }.accessibilityIdentifier("files-empty-trash")
            }.disabled(!libraryReady || trash.entries.isEmpty).controlSize(.small)
        }.padding(12)
    }

    private var canvasLabel:String {
        if showsAssemblyBook {return "Assembly"}
        if workspace.page == .design {
            if workspace.panel == .environment { return "Environment" }
            if workspace.panel == .simulate && !motionOptions.isEmpty { return "Simulate" }
            if visibleStudy != nil && blockView == nil { return "Layouts" }
            if workspace.panel == .options && comparableStudy == nil { return "Options" }
            if workspace.panel == .design && chosen != nil && state.active == nil { return "Concept" }
        }
        return state.active?.isFlowLayout == true ? "Blocking" : "3D CAD"
    }

    private func openThread(_ entry:LibraryEntry, _ panel:WorkspacePanel, _ files:Bool, _ customID:String?) {
        guard fileSnapshot.files.contains(where:{$0.id == entry.id}) else {return}
        let isActive = activeLibraryID == entry.id
        if !isActive {
            guard canChangeDesign else {return}
            if entry.kind == .step {
                guard let board=workspace.recent.first(where:{LibraryEntry.board(workspace.placementKey($0.id)) == entry.id}) else {return}
                workspace.request("resume",id:board.id)
                if workspace.openingTitle != nil, workspace.pending?["id"] == board.id {
                    workspace.requestedThread=(board.id,panel,customID)
                    return
                }
            } else { openEntry(entry) }
        }
        guard activeLibraryID == entry.id else {return}
        if let customID {
            workspace.navigate(.design,customID:customID)
        } else if entry.kind == .review {
            workspace.navigate(.design)
        } else if entry.kind == .step {
            workspace.navigate(panel)
        } else {
            guard chatWorkspace else {return}
            if files {
                workspace.navigate(.make)
                workspace.chatView = .files
            } else if panel == .environment {
                showEnvironment()
            } else if panel == .options {
                showOptions()
            } else {
                workspace.navigate(panel == .design && state.active == nil ? nil : panel,
                    details:panel == .purchasing && pricingRun != nil)
            }
        }
    }

    @AppStorage("outpaceAutomaticSimulators") private var autoModules=false
    @ViewBuilder private var projectMenu:some View {
        if workspace.page == .assembly, workspace.placementChat.placement != nil {
            Button("Attach test data…",systemImage:"waveform.path.ecg") {
                AssemblyEvidence.select(for:workspace.placementChat)
            }.disabled(workspace.placementChat.running)
        }
        Toggle("Allow verified simulator downloads",isOn:$autoModules)
            .help("Allow chat to install reviewed, version-pinned simulator modules locally on demand.")
        Divider()
        Button("Open CAD…",systemImage:"folder",action:chooseCAD).disabled(!canChangeDesign)
        Button("Shared with me…",systemImage:"person.2") {
            workspace.joinShared=true
            workspace.showSharing=true
        }.disabled(!libraryReady || syncingProject).accessibilityIdentifier("shared-with-me")
        Button("Share project…",systemImage:"person.badge.plus") {
            workspace.joinShared=false
            workspace.showSharing=true
        }.disabled(!libraryReady || syncingProject).accessibilityIdentifier("project-sharing")
        if chatWorkspace {
            Button("Add subsystem or version…",systemImage:"square.stack.3d.up") {
                addingDesign = .subsystem
            }.disabled(!canSwitchProject).accessibilityIdentifier("add-design-thread")
        }
        Divider()
        if !activeLibraryID.isEmpty, let entry=fileSnapshot.files.first(where:{$0.id == activeLibraryID}) {
            Button("Move current project to Trash…") {requestFiles("delete",entry)}.disabled(!libraryReady)
        }
        Button("Trash (\(trash.entries.count))",systemImage:"trash") { showingTrash=true }
            .accessibilityIdentifier("files-trash")
        Button("Start Fresh…") { requestFiles("start_fresh") }
            .disabled(!libraryReady || fileSnapshot.files.isEmpty).accessibilityIdentifier("start-fresh")
        Divider()
        Button("Connections…", systemImage:"folder.badge.plus") { projectSources = true }
            .disabled(chat.noSelection || !chatWorkspace)
        Button("Connect agent…", systemImage: "link") { connection = true }
        Menu("Workspace settings") {
            Button("Open from path…") { pathEdit = .open }.disabled(state.operation != nil)
            Button("Engineering Libraries…") { workspace.showLibraries = true }
            Button("Review STEP without placement…") { state.openCAD(stepReview:true) }.disabled(!canChangeDesign)
            if !standaloneReviews.isEmpty {
                Menu("Standalone reviews") {
                    ForEach(standaloneReviews) { item in
                        Button(item.title + " · " + item.subtitle) { openResult(item) }.disabled(!canChangeDesign)
                    }
                }
            }
            if workspace.page == .design {
                Toggle("Follow agent", isOn: $state.followAgent)
            }
        }
    }

    private var canSwitchProject:Bool {
        canChangeDesign && chat.history.queue.isEmpty && !workspace.drawingMode &&
            !state.delta.contains(where:{$0 != 0}) && !workspace.isOpening
    }

    private var sidebar: some View {
        VStack(alignment:.leading,spacing:0) {
            HStack(spacing:6) {
                OutpaceIdentity()
                Spacer(minLength:0)
                Button(action:newDesign) {
                    Label("New",systemImage:"plus").font(.callout.bold())
                        .padding(.horizontal,10).padding(.vertical,6)
                        .foregroundStyle(OutpacePalette.surface)
                        .background(accent,in:RoundedRectangle(cornerRadius:7))
                        .contentShape(Rectangle())
                }.buttonStyle(.plain).disabled(!canSwitchProject).help("New project (⌘N)").accessibilityIdentifier("new-design")
            }.padding(.horizontal,13).frame(height:58)
            if showingTrash {
                trashList
            } else {
                HStack(spacing:0) {
                    Button {
                        withAnimation(.easeInOut(duration:0.16)) { projectsExpanded.toggle() }
                    } label:{
                        HStack(spacing:8) {
                            Image(systemName:"chevron.right").font(.caption.bold()).rotationEffect(.degrees(projectsExpanded ? 90 : 0))
                            Text("Projects").font(.headline)
                            Spacer(minLength:0)
                        }.frame(height:34).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                        .accessibilityValue(projectsExpanded ? "Expanded" : "Collapsed")
                        .accessibilityIdentifier("panel-files")
                    Menu {projectMenu} label:{
                        Image(systemName:syncNotice.isEmpty ? "ellipsis" : "exclamationmark.icloud")
                            .frame(width:27,height:28).contentShape(Rectangle())
                    }.menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                        .help(syncNotice.isEmpty ? "Project actions, imports and Trash" : syncNotice)
                        .accessibilityLabel("Project actions").accessibilityIdentifier("projects-menu")
                }.padding(.horizontal,14)
                WorkspaceRail(workspace:workspace,chat:chat,stepChat:workspace.placementChat,
                    snapshot:fileSnapshot,
                    activity:workspace.page == .assembly ? workspace.placementUpdates(workspace.assemblyID ?? "") : conversationActivity,
                    environment:hasElements,hasOptions:chatWorkspace && workflow.key == chat.history.key && workflow.document.review != nil,
                    canChange:canSwitchProject,open:openThread,remove:{requestFiles("delete",$0)},
                    add:{addingDesign = .subsystem},expanded:$projectsExpanded)
            }
            if let progressText {
                Text(progressText).font(.caption).foregroundStyle(.secondary).lineLimit(2).padding(8)
            }
        }.frame(width:232).background(OutpacePalette.surface)
        .onChange(of:workspace.panel) { _,panel in
            if panel == .files {projectsExpanded=true}
        }

        .alert(item: $pendingTrash) { prompt in
            let title = prompt.row.map { "Move “\($0.title)” to Trash?" } ?? "Start fresh with one blank design?"
            let scope = prompt.row.map { "“\($0.detail)” and all its tabs will leave Projects." }
                ?? "All \(prompt.count) entries and their tabs will move to Outpace Trash."
            return Alert(title: Text(title),
                         message: Text(scope + " Restore them with their chats and history from the Projects menu → Trash. Project data stays on disk. Original files and settings stay unchanged."),
                         primaryButton: .destructive(Text(prompt.row == nil ? "Start Fresh" : "Move to Trash")) {
                do { try changeFiles(prompt.row == nil ? "start_fresh" : "delete",
                                     entry: prompt.row?.id, version: prompt.version) }
                catch { state.problem = error.localizedDescription }
            }, secondaryButton: .cancel())
        }
            .sheet(item:$topicTool) { area in
                let provider = CADChatProvider.available.contains(sketchProvider) ? sketchProvider : .codex
                let current = state.active.flatMap {
                    $0.projectID == chat.history.project && $0.branch == chat.history.key.branch ? $0 : nil
                }
                ChatToolSheet(chat:chat, workflow:workflow, provider:provider,
                    model:provider == .codex ? sketchModel : chat.planModel, visible:current?.id,
                    current:current, area:area, section:openProjectSection,
                    sketch:{ workspace.startSketch(chat) }, environment:showEnvironment)
            }
        .sheet(item:$copyingGroup) { group in
            NewDesignThread(parent:chat.history,item:state.active,selection:group.title,initialKind:.subsystem,
                existingTitles:Set(chat.projects.filter { $0.link?.parent == chat.history.key }.map(\.title)),
                groups:linkedSubsystems.count >= 2 ? linkedSubsystems : []) { kind,title,run,_,seed in
                    guard state.contents.groups.contains(group) else {
                        throw ReviewError.invalid("The group changed. Reopen the design before copying.")
                    }
                    try finishDesign(kind,title,run,nil,seed,productFrame:group.key)
                }
        }
        .sheet(item:$addingDesign) { startingKind in
            NewDesignThread(parent:chat.history,item:state.active,selection:productSelection,initialKind:startingKind,
                existingTitles:Set(chat.projects.filter { $0.link?.parent == chat.history.key }.map(\.title)),
                groups:linkedSubsystems.count >= 2 ? linkedSubsystems : [],create:createDesign)
        }
    }

    private var productSelection: String? {
        guard let key = state.part, !state.contents.external.contains(key) else { return nil }
        return key
    }

    private var linkedSubsystems: [AssemblyGroup] {
        AssemblyGroup.linked(parent:chat.history.key,solids:state.model?.names.count ?? 0,
            projects:chat.projects,items:state.options,hidden:Set(trash.entries.map(\.id)))
    }

    private func createDesign(_ kind:DesignLink.Kind, _ name:String, _ run:String?,
                              _ focus:String?, _ seed:DesignSeed?) throws {
        try finishDesign(kind,name,run,focus,seed,productFrame:nil)
    }

    private func finishDesign(_ kind:DesignLink.Kind, _ name:String, _ run:String?,
                              _ focus:String?, _ seed:DesignSeed?, productFrame:String?) throws {
        if let run, state.active?.id != run || state.active?.projectID != chat.history.project ||
            state.active?.branch != chat.history.key.branch {
            throw ReviewError.invalid("The visible CAD changed. Reopen the version to copy.")
        }
        let target = kind == .final || productFrame != nil ? nil : focus ?? (run == nil ? nil : chat.history.designLink?.focus)
        try chat.addDesign(kind,title:name,run:run,focus:target,seed:seed,productFrame:productFrame)
        state.refresh(followResults:false)
        showChatProject()
        workspace.navigate(.design)
    }

    // A planning chat shares the brief. Only editable copies have a CAD revision
    // that can be checked in Final assembly.
    private var planSubsystem: ((String) throws -> Void)? {
        guard workspace.panel != .files, !workspace.allMessages, chat.currentTopic == .design,
              !reviewingHistory, canSwitchVersion, canChangeDesign, !chat.noSelection,
              chat.history.designLink == nil, chat.history.subsystemIdeas?.isEmpty == false,
              chat.history.revision == nil, chat.history.options.isEmpty, guideItem == nil,
              chatTools.versions.isEmpty else { return nil }
        let owner = chat.history.key
        return { title in
            guard chat.history.key == owner, canChangeDesign, canSwitchVersion,
                  guideItem == nil, chatTools.versions.isEmpty else {
                throw ReviewError.invalid("The design changed. Review it before creating a chat.")
            }
            try createDesign(.subsystem,title,nil,nil,nil)
        }
    }

    private var assemblyChatContext: AssemblyChatContext? {
        guard workspace.panel != .files, !workspace.allMessages, chat.currentTopic == .design,
              !reviewingHistory, canSwitchVersion, !purging, !chat.noSelection,
              let item = guideItem, let revision = item.revision,
              (state.model?.names.count ?? 0) > 1 else { return nil }
        let owner = chat.history.key
        let groups = linkedSubsystems
        let link = chat.history.designLink
        let back = link.flatMap { link -> SidebarProject? in
            guard link.kind == .subsystem || link.submittedRuns != nil, link.run != nil,
                  !trash.entries.contains(where: { $0.id == LibraryEntry.design(link.parent) })
            else { return nil }
            return projects.first { $0.id == link.parent }
        }
        let titles = Set(chat.projects.filter { $0.link?.parent == owner }.map(\.title))
        let continuing = groups.count == 1
        guard groups.count >= 2 || continuing || back != nil ||
                (!state.contents.canGroup && !chat.history.remainingIdeas(titles).isEmpty)
        else { return nil }
        return AssemblyChatContext(item:item,revision:revision,owner:owner,groups:groups,
            existingTitles:titles,focus:productSelection,canReturn:back != nil,parts:state.model?.names ?? [],
            returnToParent:{
                guard let back else { return }
                select(back)
                if chat.history.key == back.id { workspace.navigate(.design) }
            },openApproved:{ run in
                guard chat.history.key == owner, canChangeDesign, canSwitchVersion,
                      let item = state.options.first(where: { $0.id == run }),
                      let key = item.projectID,
                      let project = projects.first(where: { $0.id.project == key && $0.id.branch == item.branch }) else {
                    throw ReviewError.invalid("Restore the approved candidate from Trash to reopen it.")
                }
                select(project)
                if chat.history.key == project.id {
                    workspace.navigate(.design)
                    switchVersion(item)
                }
            },create:{ kind, title, focus, seed in
                guard chat.history.key == owner, canChangeDesign, canSwitchVersion,
                      state.active?.id == item.id, linkedSubsystems == groups else {
                    throw ReviewError.invalid("The design changed. Review the current versions and try again.")
                }
                try createDesign(kind,title,item.id,focus,seed)
            })
    }

    @ViewBuilder private var threadActions: some View {
        let topic = chat.currentTopic
        Group {
            Divider()
            Button(workspace.details ? "Hide tools" : topic.toolTitle,
                   systemImage:workspace.details ? "chevron.down" : "slider.horizontal.3") {
                workspace.navigate(topic,details:!workspace.details)
            }.accessibilityIdentifier("thread-tools")
            if (topic == .make || topic == .assembly) && guideItem != nil {
                Button(workspace.guideOpen && !workspace.details && !showInspector ? "Show CAD" : (topic == .make ? "Show Make" : "Build guide"),systemImage:"hammer") {
                    if workspace.details || showInspector { showInspector=false; workspace.navigate(topic); workspace.guideOpen = true }
                    else { workspace.guideOpen.toggle(); partCardOpen = false }
                }.accessibilityIdentifier("chat-make")
            }
            if canOfferIntake && (topic == .design || topic == .environment) {
                Button("Show options now",systemImage:"square.on.square") { startIntake(.concepts) }
                    .disabled(!canGenerate || !chat.draft.isEmpty)
            }
            if !reviewingHistory {
                if topic == .environment || topic == .design {
                    if chat.history.goalsForReview != nil {
                        toolButton(.goals)
                    } else if topic == .environment && !chat.history.intakeGoal(workflow.document).isEmpty {
                        Button("Suggest goals in chat",systemImage:"target") {
                            generate(.plan,"Suggest ranked goals from our discussion and references. Label assumptions and explain the most important tradeoff.")
                        }.disabled(!canGenerate || !chat.draft.isEmpty)
                    }
                }
                if topic == .design && !chatStart { toolButton(.pages) }
                if topic == .simulate || topic == .checks { toolButton(.test) }
                if topic == .make { toolButton(.output) }
                if topic == .design, let active = state.active, let project = active.editableProject,
                   let revision = active.revision, project != chat.history.project || active.branch != chat.history.key.branch || revision != chat.history.revision {
                    Button("Use this revision", systemImage:"bubble.left") {
                        chat.attach(project:project,revision:revision,branch:active.branch,
                                    selected:state.part,title:active.title,topology:state.topology)
                    }.disabled(chat.running || !chat.draft.isEmpty || !chat.history.queue.isEmpty)
                }
            }
            if chatVersions.count > 1, let index=chatVersions.firstIndex(where: { $0.id == state.active?.id }) {
                Toggle("Only V\(index+1) messages",isOn:$workspace.versionOnly).toggleStyle(.checkbox)
                    .accessibilityIdentifier("thread-filter")
            }
        }
    }

    private func toolButton(_ area:GoalArea) -> some View {
        Button(area.rawValue,systemImage:area.icon) { topicTool = area }.disabled(workflow.busy)
    }

    private var canvasBar: some View {
        HStack(spacing:8) {
            if chatWorkspace && chatVersions.count > 1 {
                ChatWorkspaceBar(tools:chatTools,visible:state.active?.id)
            }
            Spacer(minLength:0)
            if (workspace.page == .design && (!chat.noSelection || standaloneResult != nil)) || (workspace.page == .assembly && workspace.assemblyID != nil) {
                Picker("Canvas",selection:Binding(
                    get:{ workspace.drawingMode },
                    set:{ enabled in
                        if enabled { workspace.startSketch(chat, readOnly:standaloneResult != nil || reviewingHistory) }
                        else { workspace.drawingMode=false }
                    })) {
                    Text(canvasLabel).tag(false)
                    Text("Drawing").tag(true)
                }.pickerStyle(.segmented).labelsHidden().frame(minWidth:122,idealWidth:174,maxWidth:184)
                    .disabled(!workspace.drawingMode && (chat.running || !chat.history.queue.isEmpty || workflow.busy || state.operation != nil || workspace.preview))
                    .help("Draw in the same canvas or return to the current view.")
            }
            Menu {
                UnitsPicker().pickerStyle(.inline)
            } label: { Label(measures.symbol, systemImage: "ruler") }
                .fixedSize().help("Measurements · Metric or Imperial")
                .accessibilityLabel("Measurements in " + measures.symbol)
            if workspace.page == .design && state.active != nil {
                Button {
                    showInspector.toggle()
                    partCardOpen = !showInspector && !workspace.details && state.part != nil
                } label: { Image(systemName:"sidebar.right") }
                    .help(showInspector ? "Hide inspector" : "Model inspector")
            }
        }.controlSize(.small).padding(.horizontal,10).frame(height:42).background(OutpacePalette.surface)
    }

    @ViewBuilder private var lowerPane: some View {
        if showInspector {
            Group {
                if let comparison = state.comparison { compareInspector(comparison.report) }
                else { details }
            }.frame(minHeight:170,idealHeight:245)
        } else if partCardOpen, let key = state.part,
                  let reference = state.contents.references.first(where:{ $0.members.contains(key) }),
                  state.comparison == nil, !workspace.drawingMode, (showsModelTools || workspace.panel == .environment) {
            VStack(alignment:.leading,spacing:8) {
                Label(reference.title + " · " + SceneContents.label(key),systemImage:"map").font(.headline)
                Text(reference.kind + " · External reference. Excluded from the product parts list.")
                HStack {
                    Button("Hide reference") { state.showMembers([key],visible:false) }
                    Button("Place near " + reference.title) {
                        workspace.navigate(.environment)
                        state.placeNear(reference)
                    }
                    Button("Close") { state.select(nil) }
                }.disabled(!state.canArrange)
            }.padding(14).frame(maxWidth:.infinity,minHeight:105,idealHeight:120,maxHeight:150,alignment:.leading)
        } else if partCardOpen, showsModelTools, let key = state.part, state.comparison == nil {
            itemDetails(key).id((state.active?.id ?? "") + "/" + key)
                .frame(minHeight:158,idealHeight:itemTab == .cost ? 315 : 212,maxHeight:itemTab == .overview ? 240 : 380)
        } else if chatWorkspace, workspace.details, let topic = workspace.panel, topic != .files {
            panelRegion(topic).frame(minHeight:175,idealHeight:290)
        }
    }

    private var showsModelTools: Bool {
        guard state.model != nil, !workspace.drawingMode, !showsAssemblyBook, !(workspace.panel == .parts && parts.showBed) else { return false }
        if workspace.panel == .simulate && !motionOptions.isEmpty { return false }
        if workspace.panel == .options { return visibleStudy != nil && blockView != nil }
        return workspace.panel != .environment
    }

    private enum PartTab: String, CaseIterable {
        case overview = "Details", move = "Move", cost = "Make or buy", files = "Files"
    }

    private func production(_ plan:ProductionPlan, selected:String?) -> some View {
        ProductionView(state:parts,plan:plan,selected:selected,
            canDraft:canGenerate && chat.draft.isEmpty && state.active?.projectID == chat.history.project &&
                state.active?.branch == chat.history.key.branch && !state.delta.contains(where:{$0 != 0}),
            draft:{ generate(.revise,$0) },publish:state.publishContext)
    }

    private func itemDetails(_ key:String) -> some View {
        let plan = parts.plan.flatMap { $0.run == pricingRun ? $0 : nil }
        let item = plan?.part(key)
        return VStack(alignment:.leading,spacing:8) {
            HStack(spacing:9) {
                partMenu(iconOnly:true)
                Text(item?.name ?? key).font(.headline).lineLimit(1).help(key)
                    .accessibilityIdentifier("selected-part")
                CopyControl("Copy part name",text:key)
                Spacer()
                if chatWorkspace && !reviewingHistory && state.active?.revision != nil {
                    Button("Prototype…") { addingDesign = .prototype }
                        .disabled(!canChangeDesign || !chat.history.queue.isEmpty || state.delta.contains(where:{$0 != 0}))
                        .help("Start an independent design focused on this part")
                }
                Button(state.hidden.contains(key) ? "Show" : "Hide") { state.toggleHide() }
                Button { state.highlight([]); state.select(nil) } label: {
                    Image(systemName:"xmark")
                }.help("Close details and clear selection").accessibilityIdentifier("clear-part")
            }.controlSize(.small)
            Picker("Part actions",selection:$itemTab) {
                ForEach(PartTab.allCases,id:\.self) { tab in
                    Text(tab.rawValue).tag(tab)
                }
            }.pickerStyle(.segmented).labelsHidden().accessibilityIdentifier("part-actions")
            switch itemTab {
            case .overview:
                ScrollView {
                    HStack(alignment:.top,spacing:14) {
                        PartThumbnail(model:state.model,key:key)
                        VStack(alignment:.leading,spacing:6) {
                            Text(key).font(.callout.monospaced()).foregroundStyle(.secondary)
                            if let sizes = state.model?.envelopeMM(key) {
                                Text("Approx. XYZ envelope   " + measures.sizes(sizes))
                            }
                            if let item {
                                Text("\(item.count) per product · \(item.family) assumed" +
                                    (item.grams.map { " · " + $0.formatted(.number.precision(.fractionLength(2))) + " g" } ?? ""))
                                if !item.check.isEmpty { Text(item.check).font(.caption).foregroundStyle(.secondary) }
                            }
                            if state.evidence.reportedClashes.contains(key) {
                                Label("Reported interference · review in Checks",systemImage:"exclamationmark.triangle")
                                    .foregroundStyle(.orange)
                            }
                            if let edge = state.pickedEdge { Text(edge.title).foregroundStyle(accent) }
                            if state.canShowCADEdges || !state.cadEdges.isEmpty {
                                Button(state.cadEdges.isEmpty ? "Select CAD edges" : "Hide CAD edges") { state.toggleCADEdges() }
                                    .disabled(state.edgeLoading)
                            }
                            ForEach(state.evidence.checks.filter { $0.occurrences.contains(key) }) { row in
                                Label(row.name + " · " + row.detail,systemImage:row.passed ? "checkmark.circle" : "exclamationmark.triangle")
                                    .foregroundStyle(row.passed ? Color.secondary : .orange)
                            }
                            ForEach(state.evidence.features.filter { $0.id == key || $0.id == item?.id }) { feature in
                                featureDimensions(feature)
                                featureSteps(feature)
                            }
                        }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                    }
                }
            case .move:
                ScrollView {
                    VStack(alignment:.leading,spacing:8) {
                        if !state.evidence.mates.contains(where: { $0.child == key && !$0.checkOnly }) {
                            Text("Preview a translation. Copy the change to request a CAD revision.").foregroundStyle(.secondary)
                            movePreview
                            if !state.candidates.isEmpty {
                                Text("Possible overlaps · " + state.candidates.joined(separator:", ")).foregroundStyle(.orange)
                            }
                        } else if let constraint = state.evidence.mates.first(where:{ $0.child == key && !$0.checkOnly }) {
                            Text(constraint.kind == "fixed" ? "Fixed to \(constraint.parent). Moving this part requires a change to its joint." :
                                 "This joint controls how the part moves.").foregroundStyle(.secondary)
                        }
                        mateList(state.evidence.mates.filter { $0.parent == key || $0.child == key })
                    }
                }
            case .cost:
                if let plan, item != nil { production(plan, selected:key) }
                else { Text("No manufacturing estimate for this occurrence.").foregroundStyle(.secondary); Spacer() }
            case .files:
                if let run = guideItem?.id {
                    ScrollView {
                        SelectedPartFiles(project:chat.history.key,run:run,selection:key,blocked:guideBlock,saveExport:chat.exportRecorder(from:chat.topic)) { prompt in
                            if guideBlock == nil && state.active?.id == run { generate(.revise,prompt) }
                        }
                    }
                } else { Text("Open a saved CAD version to generate files.").foregroundStyle(.secondary); Spacer() }
            }
        }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
            .background(OutpacePalette.surface).accessibilityIdentifier("part-details")
    }

    private func partMenu(iconOnly:Bool) -> some View {
        Menu {
            if !state.hidden.isEmpty { Button("Show all parts") { state.showAll() } }
            TextField("Filter parts", text:$filter)
            let names = (state.model?.names ?? []).filter { filter.isEmpty || $0.localizedStandardContains(filter) }
            let external = state.contents.external
            if !external.isEmpty {
                Menu("Environmental elements") {
                    ForEach(names.filter { external.contains($0) }, id:\.self) { name in
                        Button(SceneContents.label(name)) { selectPartRow([name]) }
                    }
                }
                Divider()
            }
            ForEach(names.filter { !external.contains($0) }, id:\.self) { name in
                Button(name) { selectPartRow([name]) }
            }
        } label: {
            if iconOnly { Image(systemName:"cube").foregroundStyle(accent) }
            else { Label("Model parts",systemImage:"cube") }
        }.fixedSize().help("Choose another part")
            .disabled(state.model == nil || state.delta.contains(where:{$0 != 0}))
    }

    private var selectionStrip: some View {
        HStack(spacing:10) {
            partMenu(iconOnly:false)
            if let key = state.part {
                Button("Details for " + key) { selectPartRow([key]) }.lineLimit(1)
            } else { Text("Click a part for details").font(.caption).foregroundStyle(.secondary) }
            Spacer()
        }.padding(.horizontal,12).padding(.vertical,8)
    }

    private var chatVersions: [ReviewItem] {
        ChatWorkspace.versions(state.options,key:chat.history.key)
    }
    private var canSwitchVersion: Bool {
        !chat.running && chat.history.queue.isEmpty && !workspace.drawingMode && state.operation == nil &&
        workspace.page == .design && state.comparison == nil && !state.delta.contains(where:{$0 != 0})
    }
    private func isCurrent(_ item: ReviewItem) -> Bool {
        (item.editableProject != nil && item.revision == chat.history.revision) ||
        chat.history.pendingOption(viewing:item.id) != nil
    }
    private func switchVersion(_ item: ReviewItem) {
        guard canSwitchVersion, chatVersions.contains(where:{$0.id == item.id}) else {return}
        let current = isCurrent(item)
        let previous = workspace.panel
        let wasShowingTools = workspace.details
        if current {
            reviewingHistory = false
            openDesign(item.id)
        } else {
            showSituation = false
            state.openRun(item.id,historical:true)
            guard state.active?.id == item.id else {return}
            reviewingHistory = true
            workspace.navigate(.design)
        }
        workspace.navigate(previous, details:wasShowingTools)
    }
    private var guideItem: ReviewItem? {
        state.active.flatMap { item in
            item.projectID == chat.history.project && item.branch == chat.history.key.branch &&
                item.versionLabel != nil && !item.iteration ? item : nil
        }
    }
    private func originalItem(_ link:ResultLink) -> ReviewItem? {
        state.options.first { item in
            guard item.projectID == chat.history.project, item.branch == chat.history.key.branch,
                  !item.sample, !item.iteration,
                  !trash.entries.contains(where:{ $0.id == LibraryEntry.review(item.id) }) else { return false }
            if let revision = link.revision, item.revision != revision { return false }
            if let run = link.run { return item.id == run }
            return link.revision != nil && item.versionLabel != nil
        }
    }

    private func openWork(_ link:ResultLink) {
        if let report = link.result.comparison {
            guard canSwitchVersion,let later = originalItem(link),
                let earlier = state.options.first(where: { $0.id == report.baseline.asset.run &&
                    $0.projectID == chat.history.project && $0.branch == chat.history.key.branch && !$0.sample &&
                    !trash.entries.map(\.id).contains(LibraryEntry.review($0.id)) }) else { workspace.show(link); return }
            do {
                try state.showComparison(report,earlier:earlier,later:later)
                reviewingHistory = !isCurrent(later)
            } catch { workspace.show(link) }
            return
        }
        if ["cad","exports","simulation","validation","inspector"].contains(link.result.tool),
           originalItem(link) != nil { visitWork(link) }
        else { workspace.show(link) }
    }

    private func resultPage(_ link:ResultLink) -> some View {
        let original = originalItem(link)
        let index = chatVersions.firstIndex { $0.id == original?.id }
        return ResultPage(link:link,version:index.map { "V\($0+1)" },
            unavailable:(link.run != nil || link.revision != nil) && original == nil,
            visit:{visitWork(link)},close:{ workspace.result = nil }).id(link.id)
    }

    private func visitWork(_ link:ResultLink, focusTrial:Bool = false) {
        if let run = link.result.wiringRun {
            guard canChangeDesign, !workspace.drawingMode, !workspace.placementChat.running,
                  workspace.page != .assembly || (!workspace.preview && !workspace.busy) else {
                state.problem = "Wait for chat and the current edit to finish, then open the cable layout."
                return
            }
            state.refresh(followResults:false)
            guard ["placement_wiring","wire_assembly"].contains(link.result.tool),
                  let source = link.result.wiringSource,
                  let item = state.options.first(where:{$0.id == run && !$0.sample && $0.revision == source}),
                  let report = try? item.checkedFile(item.folder.appendingPathComponent("wire-review.json")),
                  let content = try? JSONSerialization.jsonObject(with:report) as? JSONObject,
                  content["source"] as? String == source else {
                state.problem = "The saved wiring review is unavailable. Reopen the original STEP to rerun it."
                return
            }
            workspace.result = nil
            openResult(item,focusTrial:focusTrial)
            return
        }
        if workspace.page == .assembly { workspace.navigate(link.panel,details:true); return }
        guard workspace.page == .design else { return }
        if link.run != nil || link.revision != nil {
            guard let target = originalItem(link) else { workspace.show(link); return }
            if target.id != state.active?.id {
                guard canSwitchVersion else {
                    state.problem = "Finish the active edit or chat before changing versions."
                    return
                }
                if chatVersions.contains(where:{$0.id == target.id}) { switchVersion(target) }
                else {
                    state.openRun(target.id,historical:true)
                    reviewingHistory = true
                }
                guard state.active?.id == target.id else { workspace.show(link); return }
            }
        }
        showInspector = false
        partCardOpen = false
        workspace.versionOnly = false
        if link.cad {
            workspace.navigate(.design)
            showSituation = false
            blockView = nil
            requestedStudy = nil
        } else {
            workspace.navigate(link.panel,details:true)
            if link.result.inspector != nil || link.result.tool == "simulation" {
                DispatchQueue.main.async {
                    guard workspace.panel == link.panel, state.active?.id == link.run else { return }
                    if let tab = link.result.inspector.flatMap(Inspector.init(rawValue:)) { inspector = tab }
                    showInspector = true
                }
            } else if link.panel == .parts, let plan = parts.plan, plan.run == link.run {
                if let bed = link.result.bed, bed.run == plan.run, Set(bed.parts).isSubset(of:plan.printableKeys) {
                    parts.updateBed(Set(bed.parts))
                    parts.savedBedID = link.id.split(separator:"/").last.map(String.init)
                    parts.openBed(link.result.bedMode.flatMap(BedMode.init(rawValue:)) ?? .home,keys:Set(bed.parts))
                    parts.bedResult = bed
                } else if let volume = link.result.quantity, plan.totals.contains(where:{$0.volume == volume}) {
                    workspace.navigate(.parts)
                    parts.showBed = false
                    parts.quantity = volume
                    if let key = link.result.occurrence, plan.part(key) != nil {
                        selectPartRow([key])
                        itemTab = .cost
                    } else { state.select(nil) }
                }
            }
        }
    }

    private func openExport(_ file:ManufacturingReceipt) -> Bool {
        guard workspace.page == .design, !workspace.drawingMode, state.operation == nil,
              state.comparison == nil, !state.delta.contains(where:{$0 != 0}) else {return false}
        if guideItem.map(file.matches) != true {
            guard canSwitchVersion, let original = chatVersions.first(where:file.matches) else {return false}
            switchVersion(original)
        }
        guard guideItem.map(file.matches) == true else {return false}
        chosenPlan = nil
        materialFocus = 0
        returningFile = file
        returnID = UUID()
        workspace.navigate(.make)
        return true
    }

    // Reading a section never changes CAD, sends a message or marks a check as resolved.
    private var placementFocus:ChatFocus? {
        if let link=workspace.visibleResult { return ChatFocus(link.attention) }
        guard let section=workspace.panel, section != .files else { return nil }
        if workspace.busy { return ChatFocus("Wait for the current assembly operation to finish.") }
        let selected=workspace.selectedPart
        let inspection=workspace.inspection
        if let failure=inspection?.failure, [.options,.simulate,.checks,.design].contains(section) {
            return ChatFocus("Move blocked. " + failure)
        }
        if workspace.preview, let token=inspection?.token {
            if let sweep=workspace.sweep, sweep.token == token {
                if let hit=sweep.contacts.first {
                    let name=workspace.placementParts.first { $0.id == hit.id }?.name ?? hit.id
                    let why="Possible contact with \(name) at \(measures.length(hit.enter * sweep.distance)) into the move. This is a bounding box check."
                    if section == .simulate { return ChatFocus(why) }
                    return ChatFocus(why,"Review motion") { workspace.navigate(.simulate) }
                }
                return ChatFocus("No bounding box contacts in \(sweep.tested) checks. Verify the final fit before applying this move.")
            }
            return ChatFocus("This move is a preview. Check what it passes through before applying it.","Check motion path") {
                guard workspace.preview, workspace.inspection?.token == token else {return}
                workspace.navigate(.simulate)
                workspace.placementAction("sweep",target:token)
            }
        }
        switch section {
        case .options:
            if let study=workspace.study,study.target == workspace.selectedID,study.revision == workspace.placementRevision {
                if study.baseline.meets { return ChatFocus("The current position already meets this gap. Check whether a move would improve access.") }
                if let candidate=study.options.first(where:{$0.meets}),let rank=candidate.id {
                    return ChatFocus("The current position misses the gap. Try the first position that meets it, then check the path.","Preview position #\(rank)") {
                        workspace.placementAction("candidate",target:String(rank))
                    }
                }
                return ChatFocus("No tested position meets that gap. Try another plane or allow more travel.")
            }
            if let selected { return ChatFocus("For \(selected), set how far it can move and the minimum gap it needs.") }
            return ChatFocus("Pick the part you want to reposition in the model or the parts list.","Choose a part") { workspace.navigate(.parts) }
        case .checks, .simulate:
            if inspection?.status == "ready", section == .checks {
                return ChatFocus("The last move passed. \(inspection?.existing ?? 0) pre-existing overlaps were reported. Motion still needs a separate check.")
            }
            return ChatFocus("Preview a move first so there is a path to check.","Find a position") { workspace.navigate(.options) }
        case .parts:
            if let selected {
                return ChatFocus("You selected \(selected). Explore nearby positions without changing the original file.","Explore positions") {workspace.navigate(.options)}
            }
            return ChatFocus("Select a part to locate it in the assembly. You can search \(workspace.placementParts.count) parts by name.")
        case .history:
            if let move=inspection?.moves.last { return ChatFocus("Last change · \(move.name) moved \(measures.length(move.mm)).") }
            return ChatFocus("This is the original placement. No moves have been saved.")
        case .make:
            if inspection?.moves.isEmpty == false {
                return ChatFocus("The verified STEP is available for revision \(workspace.placementRevision).","Show STEP in Finder") {
                    workspace.placementAction("reveal")
                }
            }
        case .electrical:
            if workspace.placementChat.history.messages.last(where:{$0.topicID == section.id && $0.work != nil})?.work?.wiringRun != nil {
                return nil // use the checked route recommendation from this conversation
            }
        default: break
        }
        guard section != .design else {return nil}
        if let work=workspace.placementChat.history.messages.last(where:{$0.work != nil && $0.topicID == section.id}) {
            let link=ResultLink(work)
            return ChatFocus(link.attention,link.button(nil)) { workspace.show(link) }
        }
        return ChatFocus(section.attention)
    }


    private var pageFocus:ChatFocus? {
        if let link=workspace.visibleResult { return ChatFocus(link.attention) }
        if workspace.panel == .environment, hasElements, state.canArrange, !workspace.drawingMode {
            if state.proximity != nil {return ChatFocus("This is a placement preview. Check actual clearances separately.")}
            let references=state.contents.external
            if !references.isDisjoint(with:state.hidden) {
                return ChatFocus("Some reference geometry is hidden. Show it alongside the product to inspect fit.","Overlay environment") {
                    state.focusProduct(nil)
                    state.showMembers(references,visible:true)
                    state.resetCamera()
                }
            }
            if let group=state.contents.references.first {
                return ChatFocus("The reference CAD is visible. Try a different placement without changing your design.","Place near " + group.title) {
                    state.placeNear(group)
                }
            }
        }
        guard !workspace.drawingMode, !workspace.allMessages, workspace.panel != .files,
              !reviewingHistory, workflow.key == chat.history.key else { return nil }
        let topic=chat.currentTopic
        let doc=workflow.document
        if topic == .environment || topic == .options || topic == .design && state.active == nil {
            if canGenerate, (situation.map { $0.brief_version != doc.brief_version } == true) {
                return ChatFocus("The brief changed. Check the current limits before comparing designs.","Recheck environment",perform:discoverEnvironment)
            }
            if let question=earlyDecisions?.current, topic == .environment {
                return ChatFocus(question.question)
            }
            if canGenerate, doc.reviewNeedsUpdate {
                return ChatFocus("The options use an earlier brief. Compare them against your latest goals.","Update comparison") {
                    generate(.compare,"Check the current brief and save an updated comparison. Leave changes in preview.")
                }
            }
            if let chosen, canOfferIntake, canGenerate {
                return ChatFocus("You chose \(chosen.name). Build a preview to check its shape and fit.","Generate CAD") {
                    generate(.build,chosen.buildRequest)
                }
            }
            if let concepts=doc.review?.concepts, !doc.reviewNeedsUpdate, !concepts.isEmpty, chosen == nil, state.active == nil {
                if topic == .options {
                    let test=concepts.first?.diagram?.constraint ?? ""
                    return ChatFocus(test.isEmpty ? topic.attention : "Compare how the options handle \(test)")
                }
                return ChatFocus("You have \(concepts.count) approaches to review before building CAD.","Compare options",perform:showOptions)
            }
        }
        guard let item=state.active, item.projectID == chat.history.project, item.branch == chat.history.key.branch else {return nil}
        let run=item.id
        if (topic == .checks || topic == .electrical), let review=engineering.review, review.run == run {
            if topic == .electrical, let circuit=review.electrical, let warning=circuit.warnings.first {
                if circuit.links.isEmpty { return ChatFocus(warning) }
                return ChatFocus(warning,"Show proposed wiring") {
                    workspace.navigate(.electrical)
                    state.model?.showWires(circuit.links)
                }
            }
            if topic == .checks {
                if let pair=review.issues.compactMap(\.occurrences).first(where:{$0.count == 2}),
                   pair.allSatisfy({state.model?.names.contains($0) == true}) {
                    if let model=state.model, !state.hidden.isEmpty, Set(model.names).subtracting(state.hidden) == Set(pair) {
                        return ChatFocus("Look for an unintended overlap between the two isolated parts.","Show full assembly",perform:state.showAll)
                    }
                    return ChatFocus("A possible interference needs attention. Isolate the two parts to inspect their fit.","Inspect possible interference") {
                        workspace.navigate(.checks)
                        state.inspectPair(pair)
                    }
                }
                if let check=review.checks.first(where:{$0.status != "passed"}) {
                    return ChatFocus(check.label + " · " + check.detail)
                }
            }
        }
        if topic == .parts || topic == .purchasing, let estimate=parts.estimate,estimate.run == run,
           let line=estimate.items.first(where:{ ($0.available == false || $0.total_minor == nil) &&
                    $0.occurrences.first.map {state.model?.names.contains($0) == true} == true }) {
            let why=line.available == false ? "\(line.item) is unavailable. Check the fit before substituting." :
                "\(line.item) has no confirmed total. Check the quantity and source."
            if line.occurrences.contains(state.part ?? "") { return ChatFocus(why) }
            return ChatFocus(why,"Locate part in CAD") {
                workspace.navigate(topic)
                selectPartRow(line.occurrences)
            }
        }
        if topic == .assembly, showsAssemblyBook, let step=assemblyStep, step.run == run {
            return ChatFocus("Step \(step.index + 1) · \(step.title)")
        }
        if topic == .make, let file=returningFile, file.matches(item) {
            return ChatFocus(file.chatLabel + "\n" + topic.attention)
        }
        if workspace.details { return ChatFocus(topic.attention) }
        return nil
    }

    private var sectionSuggestion:ChatFocus? {
        guard !workspace.drawingMode, !workspace.allMessages, workspace.panel != .files,
              !reviewingHistory, workflow.key == chat.history.key else { return nil }
        let topic=chat.currentTopic
        if canOfferIntake, canGenerate, workflow.document.review == nil,
           [.design,.options,.environment].contains(topic) {
            return ChatFocus("Compare two approaches using what we know. Open questions will be labeled as assumptions.","Generate options") {
                startIntake(.concepts)
            }
        }
        if let item=guideItem, topic == .make || topic == .assembly {
            if let saved=chat.history.messages.last(where:{$0.guideReady == true && $0.cadRun == item.id}) {
                if showsAssemblyBook { return ChatFocus(topic.attention) }
                return ChatFocus(saved.guidePosition?.title ?? "Check the build order and hardware for each step.","Open assembly steps") {
                    guideVisit=UUID()
                    workspace.navigate(.assembly)
                }
            }
            if topic == .assembly && guideBlock == nil {
                return ChatFocus("Use this version to plan what to buy, what to make and how to put it together.","Generate assembly guide",perform:startGuide)
            }
        }
        guard topic != .design else { return nil }
        if topic == .purchasing && pricingRun == nil {
            return ChatFocus("The order list can start in chat. Supplier estimates become available with a saved CAD version.")
        }
        if [.checks,.electrical,.parts,.purchasing,.history].contains(topic), state.active != nil {
            return ChatFocus(topic.attention,topic.toolTitle) { workspace.navigate(topic,details:true) }
        }
        return ChatFocus(topic.attention)
    }


    private var chatTools: ChatWorkspace {
        let versions = chatVersions
        return ChatWorkspace(returnToCurrent:{ showChatProject(); workspace.navigate(.design) },
            versions:versions,current:Set(versions.filter(isCurrent).map(\.id)),canSwitch:canSwitchVersion,
            switchTo:switchVersion,allMessages:workspace.allMessages,versionOnly:workspace.versionOnly,
            openTopic:{ target in
                if target == .assembly { guideVisit = UUID() }
                if target == .environment { showEnvironment() }
                else if target == .options { showOptions() }
                else { workspace.navigate(target,details:target == .purchasing && pricingRun != nil) }
            }, filesOnly:workspace.chatView == .files,
            makeModel:state.model,openExport:openExport,
            viewMaterials:{ returningFile = nil; materialFocus += 1; workspace.navigate(.make) },
            openMake:{ plan in returningFile = nil; materialFocus = 0; chosenPlan = plan; workspace.navigate(.make) },
            expand:{ workspace.enlargedVisual = $0 })
    }

    private func makeContent(_ item: ReviewItem) -> some View {
        let latest = chat.history.messages.last(where: { $0.makePlan?.run == item.id })?.makePlan
        let file = returningFile.flatMap { $0.matches(item) ? $0 : nil }
        let plan = file == nil ? (chosenPlan?.run == item.id ? chosenPlan : latest) : nil
        let identity = [item.id,plan?.process ?? "",returnID.uuidString] + (plan?.copies ?? [])
        let savedAt = file.flatMap { receipt in
            chat.history.messages.last(where:{$0.manufacturing?.folder == receipt.folder})?.recorded_at
        }
        let board = MakeBoard(project:chat.history.key,run:item.id,model:state.model,plan:plan,blocked:guideBlock,
            busy:chat.running, returning:file, savedAt:savedAt, savedEquipment:chat.savedEquipment, materialFocus:materialFocus,
            reviewID:chat.history.messages.last(where:{$0.materialReview == true && $0.cadRun == item.id})?.id,
            review:{
                guard guideBlock == nil, !chat.running, state.active?.id == item.id else { return }
                chat.draft = "Review materials for this version in Make. What must each part do, what should I print, reuse, buy or fabricate, and what do I need to check? Keep the current CAD and assembly unchanged."
                chat.send(provider:.codex,model:sketchModel,viewing:item.id)
            }, save:chat.exportRecorder(from:"make"), adapt:{ prompt in
                guard guideBlock == nil, state.active?.id == item.id else { return }
                generate(.revise,prompt)
            },assemble:{ workspace.navigate(.assembly) },start:startGuide,showFiles:{ workspace.chatView = .files })
        return board.id(identity)
    }

    @ViewBuilder private var guideContent: some View {
        if let item = guideItem {
            BuildGuidePane(model:state.model,project:chat.history.key,run:item.id,title:item.versionLabel ?? item.title,
                version:workflow.document.version,busy:chat.running,blocked:guideBlock,selection:state.part,
                saveExport:chat.exportRecorder(from:"assembly"),adapt:{ prompt in
                    guard guideBlock == nil, state.active?.id == item.id else { return }
                    generate(.revise,prompt)
                },start:startGuide,exports:{openProjectSection(.release)},
                position:chat.history.messages.last(where:{$0.guideReady == true && $0.cadRun == item.id})?.guidePosition,
                remember:{ position in
                    guard state.active?.id == item.id else { return }
                    chat.resumeGuide(position,run:item.id)
                },displayStep:{ selection in
                    if selection == nil && assemblyStep?.run == item.id || state.active?.id == item.id {
                        assemblyStep = selection
                        state.displayGuide(selection)
                    }
                }).id([item.id,guideVisit.uuidString])
        }
    }

    private var guideBlock: String? {
        if chat.history.mode != .agent || sketchProvider != .codex { return "Select Agent with Codex in CAD Chat." }
        if !chat.draft.isEmpty || !chat.history.queue.isEmpty { return "Finish the draft or queued messages first." }
        if state.delta.contains(where:{$0 != 0}) || state.comparison != nil || workspace.drawingMode {
            return "Return to one saved CAD view and finish any moves."
        }
        if !canGenerate || state.active?.projectID != chat.history.key.project ||
            state.active?.branch != chat.history.key.branch || pricingRun == nil {
            return "Open the current design and finish pending edits."
        }
        return nil
    }

    private func startGuide() {
        guard guideBlock == nil, let run = pricingRun else { return }
        var prompt = "Make a build guide for one assembly of this version. Include what to buy and make, numbered steps and checks. Show only the specific parts needed for each step. Split repeated operations by side or location. For 3D printing, describe orientation and fit. Keep all steps independent of the printer and slicer."
        if let plan = parts.plan, plan.run == run {
            let choices = plan.parts.compactMap { part -> String? in
                guard parts.overrides[1]?[part.id] != nil, let route = parts.route(part,at:1) else {return nil}
                return part.name + " · " + route.title
            }
            if !choices.isEmpty { prompt += "\nMy one-unit choices in Parts\n" + choices.joined(separator:"\n") }
        }
        generate(.make, prompt)
    }

    private var projectFiles: some View {
        VStack(alignment: .leading, spacing: 8) {
            if standaloneResult == nil {
                if workspace.details, guideItem != nil {
                    Button("Build guide",systemImage:"hammer") { workspace.navigate(.make) }
                }
                if pricingRun == nil {
                    Text("Open a CAD preview or a saved design to generate a build guide.").font(.callout)
                }
                Text("Prepare for fabrication").fontWeight(.semibold)
                Text("Draft a request, review it in Chat and press Send.").font(.caption).foregroundStyle(.secondary)
                Button("Draft drawing & DXF request") {
                    prepareChat("Use drawing_plan and drawing_generate for the accepted revision. Generate dimensioned PDF sheets and supported DXF sections. Explain anything missing.")
                }
                Button("Draft CAM request") {
                    prepareChat("Plan machining on the accepted revision. Confirm the part, stock, machine, workholding and tools before cam_setup_plan and cam_simulate. Show clearance, gouges and residual stock. Do not post code.")
                }
                Button("Draft fabrication request") {
                    prepareChat("Prepare a fabrication_packet for this revision. Check drawings, BOM and manufacturing evidence first. Highlight missing inputs and release blockers.")
                }
                Text("Machine code requires a supported postprocessor and separate approval.").font(.caption).foregroundStyle(.secondary)
                Divider()
            }
            if let project = state.active?.editableProject, let revision = state.active?.revision {
                Button("Save editable project…") { state.saveProject() }.disabled(state.operation != nil)
                Button("Save to path…") { pathEdit = .save(project: project, revision: revision) }
            }
            if state.active?.drawing != nil {
                Button("Open drawing") { state.openDrawing() }.disabled(state.operation != nil)
            }
            if state.active?.step != nil {
                Button("Show STEP in Finder") { state.showSTEP() }.disabled(state.operation != nil)
            }
            if let files = state.active?.fabricationFiles, !files.isEmpty {
                DisclosureGroup("Part files and shop exports") {
                    ForEach(files, id: \.self) { name in
                        Button(name) { state.showFabricationFile(name) }.buttonStyle(.link)
                    }
                }
            }
            if state.bom != nil {
                Button("BOM CSV") { state.showBOMFile("bom.csv") }
                Button("Order CSV") { state.showBOMFile("order-list.csv") }
            }
            if let item = state.active, !item.sample && !item.iteration {
                MakePane(run: item.id, filenames: [item.step?.lastPathComponent].compactMap { $0 } +
                    item.fabricationFiles.filter { $0.hasSuffix(".step") && $0 != item.step?.lastPathComponent })
                    .id(item.id)
            } else {
                Text("Open saved CAD for STL export and inventory.").foregroundStyle(.secondary)
            }
        }
    }

    private var canOfferIntake:Bool {
        workspace.page == .design && !chat.noSelection && !reviewingHistory && standaloneResult == nil &&
        workflow.key == chat.history.key && state.active == nil && state.comparison == nil &&
        !workspace.drawingMode && chat.history.canAdvance(workflow.document)
    }
    private func startIntake(_ task:IntakeTask) {
        guard canGenerate,canOfferIntake,chat.draft.isEmpty else {return}
        let provider = CADChatProvider.available.contains(sketchProvider) ? sketchProvider : .codex
        chat.advance(task,provider:provider,model:provider == .codex ? sketchModel : chat.planModel,
                     version:workflow.document.version)
    }

    private var earlyDecisions:ChatDecisions? {
        guard workspace.page == .design, !chat.noSelection, !reviewingHistory, standaloneResult == nil,
              workflow.key == chat.history.key, state.comparison == nil, state.active == nil else { return nil }
        return ChatDecisions(chat.history,workflow.document)
    }

    private func answerDecision(_ row:ChatDecisions.Decision,_ index:Int) {
        workflow.refresh()
        guard canGenerate, !workspace.drawingMode, earlyDecisions?.current == row,
              row.choices.indices.contains(index), chat.draft.isEmpty else {return}
        let provider = CADChatProvider.available.contains(sketchProvider) ? sketchProvider : .codex
        let model = provider == .codex ? sketchModel : chat.planModel
        let value=row.choices[index].response
        if row.structured {
            guard chat.history.questions?.first?.prompt==row.question else {return}
            chat.setQuestionAnswer(CADQuestionAnswer(choice:.custom,custom:value),at:0)
            chat.submitDesignAnswers(provider:provider,model:model)
        } else {
            chat.draft=value
            chat.send(provider:provider,model:model,viewing:nil)
        }
    }

    private var situation: OperatingReview? {
        guard !reviewingHistory, standaloneResult == nil, workspace.page == .design,
              !chat.noSelection, workflow.key == chat.history.key else {return nil}
        return chat.history.operatingReview ?? OperatingReview.legacy(chat.history,workflow.document)
    }
    private var routeStudy: GoalStudy? {
        guard situation?.scene == "robot_field" else {return nil}
        return comparableStudy
    }

    private var routeExamples: RouteExamples? {
        guard let pair = routePair, pair.run == comparableStudy?.run,
              situation?.brief_version == workflow.document.brief_version else {return nil}
        return pair
    }

    private func selectPartRow(_ keys: [String]) {
        guard state.comparison == nil, !state.delta.contains(where:{$0 != 0}),
              let key = keys.first, state.model?.names.contains(key) == true else {
            state.highlight(keys)
            return
        }
        state.highlight([])
        state.select(key)
        showInspector = false
        partCardOpen = true
    }

    private func handleDesignPreview(_ command: ViewerCommand) throws -> String {
        if command.action == .cad_version {
            guard command.project == chat.history.project, command.branch == chat.history.key.branch,
                  let item = chatVersions.first(where:{$0.id == command.run}), canSwitchVersion else {
                throw ReviewError.invalid("Open this design and finish pending work before switching versions.")
            }
            switchVersion(item)
            guard state.active?.id == item.id else {throw ReviewError.invalid("Cannot open this version.")}
            return item.id
        }
        if command.action == .make_guide {
            guard let run = command.run, run == pricingRun, command.project == chat.history.project,
                  command.branch == chat.history.key.branch, command.created + 30 >= Date().timeIntervalSince1970,
                  guideBlock == nil else {
                throw ReviewError.invalid(guideBlock ?? "Open the matching CAD and retry from Make.")
            }
            workspace.navigate(.make)
            startGuide()
            guard chat.running else { throw ReviewError.invalid(chat.error ?? "Unable to start CAD Chat.") }
            return run
        }
        if command.action == .production {
            guard let run = command.run, run == pricingRun, let plan = parts.plan, plan.run == run,
                  let key = command.occurrences?.first, state.model?.names.contains(key) == true,
                  let part = plan.part(key), let n = command.quantity, plan.totals.contains(where:{$0.volume == n}),
                  workspace.page == .design, !workspace.drawingMode, state.comparison == nil,
                  !state.delta.contains(where:{$0 != 0}), state.operation == nil, panels.contains(.parts) else {
                throw ReviewError.invalid("Open the matching CAD, finish placement edits and wait for Parts to load.")
            }
            if let route = command.route, route != "auto", !part.routes.contains(where:{$0.id == route}) {
                throw ReviewError.invalid("This route is unavailable for the selected part.")
            }
            if let mode = command.cost_mode {
                let requested = command.bed_occurrences.map(Set.init) ?? parts.bedItems
                guard n == 1, !parts.slicing, !requested.isEmpty,
                      requested.isSubset(of:plan.printableKeys) else {
                    throw ReviewError.invalid("Select a single product and one or more parts with individual STL files.")
                }
                parts.openBed(mode, keys:requested)
                if command.slice_bed == true { parts.slicePlate() }
            } else { parts.showBed = false }
            workspace.navigate(.parts)
            parts.choose(part,n,command.route,amount:command.batch_minor)
            selectPartRow([key])
            return key
        }
        workflow.refresh()
        if let id = command.concept {
            guard command.action == .workflow, command.panel == "design",
                  command.project == chat.history.project, command.branch == chat.history.key.branch,
                  command.review_version == workflow.document.review_version,
                  let concept = workflow.document.review?.concepts.first(where:{$0.id==id}),
                  canChooseDesign else {
                throw ReviewError.invalid("Open the matching review in Options and finish pending edits.")
            }
            chooseDesign(concept)
            guard chosen?.id == id && workspace.panel == .design else {
                throw ReviewError.invalid("Unable to select that option.")
            }
            return id
        }
        guard !reviewingHistory, !chat.noSelection, workflow.key == chat.history.key, workspace.page == .design, !workspace.drawingMode, state.comparison == nil,
              command.project == chat.history.project, command.branch == chat.history.key.branch,
              let report = situation, command.question == report.question,
              command.brief_version == workflow.document.brief_version,
              operatingCustom.isEmpty, command.choice == nil || report.choices.contains(where:{$0.label == command.choice}) else {
            throw ReviewError.invalid("Open the matching Design and finish edits before previewing its current choices.")
        }
        showEnvironment()
        rememberedChoice = nil
        fieldOverview = false
        operatingPick = command.choice
        return command.choice ?? report.answer ?? ""
    }

    private func showEnvironment() {
        workspace.navigate(.environment)
        showSituation = true
    }

    private func showOptions() {
        workspace.navigate(.options)
        showSituation = false
        blockView = nil
        requestedStudy = comparableStudy?.run
    }

    private var chosen:WorkflowConcept? {
        guard !reviewingHistory, standaloneResult == nil, chat.history.key == workflow.key else { return nil }
        return chat.history.chosen(in:workflow.document)
    }

    private func linkedItem(_ id:String) -> ReviewItem? {
        guard !workflow.document.reviewNeedsUpdate, let record=workflow.document.evidence[id],
              record.review_version == workflow.document.review_version else { return nil }
        return state.options.first { item in
            item.id == record.run && item.projectID == chat.history.project &&
            item.branch == chat.history.key.branch && item.revision == record.revision && !item.sample
        }
    }

    private var buildOnSelect: Bool {
        guard canGenerate, canChooseDesign, chat.draft.isEmpty, chat.history.revision == nil,
              chat.history.options.isEmpty, workflow.document.evidence.isEmpty,
              sketchProvider == .codex, chat.history.mode == .agent else {return false}
        return (chat.history.questions?.first == nil && workflow.document.decision == nil) ||
               chat.history.conceptAnswers(in:workflow.document) != nil
    }

    // Only an explicit build click may start a turn. MCP focus and reopening a saved model stay read-only.
    private func selectAndBuild(_ concept: WorkflowConcept) {
        let version = workflow.document.review_version
        let question = workflow.document.decision
        workflow.refresh()
        guard buildOnSelect, version == workflow.document.review_version,
              question == workflow.document.decision else {
            state.problem = "The comparison changed. Review the current options before building."
            return
        }
        let answer = chat.history.conceptAnswers(in:workflow.document)?[concept.id]
        guard chat.chooseConcept(concept,in:workflow.document) else {return}
        reviewingHistory = false
        showSituation = false
        workspace.navigate(.design)
        state.showProject(chat.history.key,item:nil)
        chat.buildChoice(concept, answer:answer, provider:.codex,model:sketchModel)
    }

    private func chooseDesign(_ concept:WorkflowConcept) {
        let version=workflow.document.review_version
        workflow.refresh()
        guard canChooseDesign, version == workflow.document.review_version else {
            state.problem = workflow.document.reviewNeedsUpdate || version != workflow.document.review_version
                ? "The comparison changed. Open Options and check the current brief before selecting."
                : "Finish the current operation before choosing a design."
            return
        }
        guard chat.chooseConcept(concept,in:workflow.document) else {
            state.problem = chat.error ?? "The option is no longer available. Check the current comparison."
            return
        }
        reviewingHistory=false
        showSituation=false
        workspace.navigate(.design)
        state.showProject(chat.history.key,item:linkedItem(concept.id))
    }

    private func openDesign(_ run:String) {
        guard let item = state.options.first(where:{$0.id==run && $0.projectID==chat.history.project && $0.branch==chat.history.key.branch}) else {
            state.problem = "This result is unavailable in this project. Open History to see saved versions."
            return
        }
        if item.versionLabel != nil && !item.iteration && !isCurrent(item) {
            guard canSwitchVersion else {
                state.problem = "Finish the current operation before opening this version."
                return
            }
            state.openRun(run,historical:true)
            guard state.active?.id == run else {return}
            reviewingHistory = true
            workspace.navigate(.design)
            return
        }
        if let concept=workflow.document.review?.concepts.first(where:{ linkedItem($0.id)?.id == run }) {
            chooseDesign(concept)
            return
        }
        if chat.history.chosenConcept != nil && !chat.chooseConcept(nil,in:workflow.document) {return}
        showSituation=false
        reviewingHistory=false
        state.openRun(run)
        workspace.navigate(.design)
    }

    private var showingSituation: Bool {
        guard workspace.panel == .environment, let situation, !workspace.drawingMode, state.comparison == nil else { return false }
        return showSituation ?? (situation.answer == nil && (state.active == nil || state.active?.isFlowLayout == true))
    }
    private var canChooseDesign: Bool {
        chat.canChooseConcept && !workflow.busy && !reviewingHistory && standaloneResult == nil &&
        workspace.page == .design && workflow.key == chat.history.key && state.operation == nil &&
        !workspace.drawingMode && !workflow.document.reviewNeedsUpdate && workflow.document.review_version != nil
    }
    private var canGenerate: Bool {
        !chat.running && chat.history.queue.isEmpty && !workflow.busy && !chat.noSelection &&
        !reviewingHistory && standaloneResult == nil && workspace.page == .design &&
        workflow.key == chat.history.key && state.operation == nil
    }
    private func generate(_ task: GoalTask, _ text: String) {
        guard canGenerate else {return}
        let provider = CADChatProvider.available.contains(sketchProvider) ? sketchProvider : .codex
        let model = provider == .codex ? sketchModel : chat.planModel
        let active = state.active.flatMap { $0.projectID == chat.history.project && $0.branch == chat.history.key.branch ? $0.id : nil }
        if (provider != .codex || chat.history.mode == .guided), (task == .compare || task == .build), let report = situation,
           report.brief_version != workflow.document.brief_version {
            showEnvironment()
            return
        }
        if chat.goalTurn(task,text:text,provider:provider,model:model,viewing:active) {
            discovering = task == .discover
            comparing = task == .compare && situation != nil
            if discovering { showEnvironment() }
            else if comparing { showOptions() }
            else if task == .build { workspace.navigate(.design); showSituation = false }
            else { showSituation = false }
        }
    }
    private func discoverEnvironment() {
        workflow.refresh()
        generate(.discover,"Review the environment and limits for this project. What do we need to decide before designing?")
    }
    private func decide(_ report: OperatingReview, _ answer: String) {
        workflow.refresh()
        guard canGenerate, report == situation,
              chat.confirmOperatingChoice(report,answer:answer,version:workflow.document.brief_version) else {return}
        generate(.compare, "My decision on “" + report.question + "” is “" + answer + "”. Compare two directions now and save both in Options. Show fit, tradeoffs and tests. If a measurement is missing, compare the ideas qualitatively first, label the unknowns and ask before sizing CAD. Keep changes in preview.")
    }

    private var comparableStudy: GoalStudy? {
        guard !reviewingHistory, standaloneResult == nil,
              let study = chat.history.flowStudies?.last, study.base == chat.history.revision,
              study.summary.finalists.count >= 2 else { return nil }
        return study
    }

    private func compareLatest() {
        guard let study = comparableStudy, !workspace.drawingMode else { return }
        requestedStudy = study.run
        workspace.navigate(.options)
        showSituation = false
        blockView = nil
    }

    private var visibleStudy: GoalStudy? {
        guard workspace.panel == .options, let study = comparableStudy, state.comparison == nil else { return nil }
        if requestedStudy == study.run { return study }
        guard let item = state.active else { return nil }
        if item.id == study.checkpoint?.id { return study }
        return item.layoutCandidate(in:study, project:chat.history.key) == nil ? nil : study
    }

    private var motionOptions: [WorkflowConcept] {
        guard workspace.page == .design, !chat.noSelection, workflow.key == chat.history.key,
              standaloneResult == nil, !reviewingHistory, state.comparison == nil, !workspace.drawingMode
        else {return []}
        return workflow.document.motionConcepts
    }

    @ViewBuilder private var viewport: some View {
        if workspace.panel == .environment, hasElements, !workspace.drawingMode {
            geometryViewport
        } else if workspace.panel == .simulate, !motionOptions.isEmpty {
            MotionPlayer(concepts:motionOptions)
                .id(chat.history.project + "/" + chat.history.key.branch + "/" + String(workflow.document.review_version ?? 0))
        } else if workspace.panel == .parts, let plan = parts.plan, !plan.parts.isEmpty, plan.run == pricingRun,
           state.comparison == nil, !workspace.drawingMode {
            if parts.showBed { PrintBedView(state:parts,plan:plan,publish:state.publishContext) }
            else {
                VStack(spacing:0) {
                    if state.part == nil || !partCardOpen { production(plan, selected:nil) }
                    geometryViewport
                }
            }
        } else if workspace.panel == .design, state.active == nil, !workspace.drawingMode,
                  chat.running, let concept = chat.buildingChoice ?? chosen {
            BuildingCanvas(concept:concept, status:chat.progress.milestone ?? chat.status)
        } else if let task=chat.intakeTask,chat.running,state.active==nil,!workspace.drawingMode,
           (task != .concepts || workflow.document.review == nil),
           workspace.panel == (task == .concepts ? WorkspacePanel.options : WorkspacePanel.design) {
            VStack(spacing:14) {
                ProgressView()
                Text(task == .concepts ? "Comparing two approaches" : "Building a first CAD preview").font(.title2.bold())
                Text(chat.status ?? "Reading the review so far…").foregroundStyle(.secondary)
                Text("You can queue a change in chat.").font(.callout)
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        } else if workspace.panel == .design,canOfferIntake,!chat.running {
            DesignStart(board:earlyDecisions,choice:chosen,goal:chat.history.intakeGoal(workflow.document),
                        concepts:workflow.document.review?.concepts ?? [],
                        enabled:canGenerate && chat.draft.isEmpty,
                        reason:!chat.history.queue.isEmpty ? "Your selection stays saved. Review queued messages in Chat before starting CAD." :
                            (chat.draft.isEmpty ? nil : "Send or clear your chat draft before starting."),
                        choose:canChooseDesign ? chooseDesign : nil,
                        start:{startIntake(.draft)},back:{
                            if workflow.document.review != nil {showOptions()} else {showEnvironment()}
                        })
        } else if workspace.panel == .options, comparing && chat.running, let report = situation {
            VStack(spacing:16) {
                Label("Generating comparisons",systemImage:"rectangle.split.2x1").font(.title2.bold())
                OperatingScene(report:report,selection:report.answer,examples:routeExamples).frame(maxWidth:700)
                if let answer = report.answer { Text(answer).font(.headline) }
                ProgressView(chat.status ?? "Checking the tradeoffs…")
            }.padding(20).frame(maxWidth:.infinity,maxHeight:.infinity).background(OutpacePalette.surface)
        } else if workspace.panel == .environment, discovering && chat.running {
            VStack(spacing:14) {
                Image(systemName:"map").font(.largeTitle).foregroundStyle(OutpacePalette.teal)
                Text("Finding constraints that could change the design").font(.title2.bold())
                ProgressView(chat.status ?? "Reading project goals…")
                Text("Design starts after you choose a direction.").foregroundStyle(.secondary)
            }.frame(maxWidth:.infinity,maxHeight:.infinity).background(OutpacePalette.surface)
        } else if showingSituation, let report = situation {
            OperatingCard(chat:chat,report:report,canGenerate:canGenerate,stale:!chat.running && report.brief_version != workflow.document.brief_version,
                          submit:{ decide(report,$0) }, refresh:{ choice in
                              rememberedChoice = choice
                              discoverEnvironment()
                          }, previousChoice:rememberedChoice,
                          compare:comparableStudy != nil ? compareLatest : (state.active == nil ? nil : {workspace.navigate(.design)}),
                          picked:$operatingPick,custom:$operatingCustom,overview:$fieldOverview,
                          examples:routeExamples,displayed:state.displayedDiagram)
                .id(report.question + String(report.brief_version))
        } else if !workspace.drawingMode, let board=earlyDecisions,
                  workspace.panel == .environment || workspace.panel == .options {
            ScrollView {
                DecisionBoard(board:board,environment:workspace.panel == .environment,
                    canSend:canGenerate && chat.draft.isEmpty,
                    finish:canOfferIntake ? {startIntake(.concepts)} : nil,
                    switchPanel:workspace.panel == .environment ? showOptions : showEnvironment,
                    submit:answerDecision)
                    .id(workspace.panel)
                if chat.running {ProgressView(chat.status ?? "Reading your choice…")}
                else if !chat.draft.isEmpty {Text("Send or clear your chat draft before sending a choice.").font(.callout)}
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        } else if !workspace.drawingMode, situation == nil,
                  workspace.panel == .environment {
            ConversationSummary(history:chat.history,document:workflow.document,running:chat.running,
                                status:chat.status,compare:showOptions)
        } else if !workspace.drawingMode, workspace.panel == .options,
                  comparableStudy == nil, state.comparison == nil {
            optionCanvas
        } else if !workspace.drawingMode, workspace.panel == .design, let chosen,
                  state.active == nil {
            ScrollView {
                VStack(alignment:.leading,spacing:16) {
                    Text("Concept · CAD pending").font(.caption.bold()).foregroundStyle(OutpacePalette.teal)
                    ConceptSummary(concept:chosen,item:nil)
                    if !chat.history.queue.isEmpty {
                        Label("Your choice is saved. Resume to send the queued message, or edit it to keep it as a draft before generating CAD.",systemImage:"pause.circle")
                            .fixedSize(horizontal:false,vertical:true)
                        ChatQueueBar(chat:chat,expanded:true)
                    }
                    if (sketchProvider != .codex || chat.history.mode == .guided), let situation, situation.brief_version != workflow.document.brief_version {
                        Label("The environment review predates this brief. Check it before generating CAD.",systemImage:"clock")
                            .foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true)
                        if canGenerate {
                            Button("Recheck environment",systemImage:"arrow.clockwise",action:discoverEnvironment)
                                .buttonStyle(.borderedProminent)
                        } else {
                            Button("Review environment",systemImage:"map",action:showEnvironment)
                        }
                    } else if chat.history.queue.isEmpty {
                        Button("Generate CAD",systemImage:"cube") {generate(.build,chosen.buildRequest)}
                            .buttonStyle(.borderedProminent).disabled(!canGenerate)
                    }
                    Button("Compare options",systemImage:"square.on.square",action:showOptions)
                }.padding(22).frame(maxWidth:650,alignment:.leading)
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        } else if !workspace.drawingMode, let study = visibleStudy {
            VStack(spacing: 0) {
                HStack {
                    if blockView == study.run {
                        Button("Compare layouts", systemImage:"rectangle.split.2x1", action:compareLatest)
                            .buttonStyle(.borderedProminent)
                        Label("Blocking diagram · space only", systemImage:"cube.transparent").font(.headline).foregroundStyle(.orange)
                    } else {
                        if situation != nil {
                            Button("Environment", systemImage:"map",action:showEnvironment)
                        } else {
                            Label("Concept study", systemImage: "rectangle.split.2x1").font(.headline)
                        }
                        Spacer()
                        Button(state.active?.isFlowLayout == true ? "Blocking diagram" : "Back to canvas") {
                            requestedStudy = nil
                            blockView = study.run
                        }
                    }
                }.padding(9)
                Divider()
                if blockView == study.run {
                    singleViewport
                } else {
                    LayoutComparison(measures: measures, study:study, key:chat.history.key, models:state.options,
                        selectConcept: { id in
                            if let concept=workflow.document.review?.concepts.first(where:{$0.id==id}) {chooseDesign(concept)}
                        }, open: { run in
                            blockView = study.run
                            state.openRun(run)
                        }, generate:{ text, id in
                            if let id {
                                guard let concept=workflow.document.review?.concepts.first(where:{$0.id==id}) else {return}
                                chooseDesign(concept)
                                guard chosen?.id == id else {return}
                            } else if chat.history.chosenConcept != nil && !chat.chooseConcept(nil,in:workflow.document) {
                                return
                            }
                            generate(.build,text)
                        }, canChoose:canChooseDesign, canGenerate:canGenerate)
                        .id(study.run + String(workflow.document.review_version ?? 0))
                }
            }
        } else {
            geometryViewport
        }
    }

    @ViewBuilder private var optionCanvas:some View {
        if let review=workflow.document.review, !review.concepts.isEmpty {
            ScrollView {
                if workflow.document.reviewNeedsUpdate {
                    Label("These options use an earlier brief. Refresh the comparison to choose a design.",systemImage:"clock")
                        .foregroundStyle(.orange).padding(.top,12)
                    if !chat.history.queue.isEmpty { ChatQueueBar(chat:chat,expanded:true) }
                    if let situation, situation.brief_version != workflow.document.brief_version {
                        Button("Review environment",action:showEnvironment)
                    } else {
                        Button("Refresh comparison") {
                            generate(.compare,"Check the current brief and save an updated comparison. Leave changes in preview.")
                        }.disabled(!canGenerate)
                    }
                } else if !canChooseDesign {
                    Label(chat.running ? "Waiting for Chat to finish before you can select a design." :
                        "Finish the current operation to select a design.",systemImage:"clock")
                        .foregroundStyle(.secondary).padding(.top,12)
                } else if !chat.history.queue.isEmpty {
                    Label("Select a design now. Your queued message will stay paused.",systemImage:"pause.circle")
                        .foregroundStyle(OutpacePalette.teal).padding(.top,12)
                }
                if !motionOptions.isEmpty {
                    Button(motionOptions.count>1 ? "Compare motion in Simulate" : "Play motion in Simulate", systemImage:"play.circle.fill") {
                        workspace.navigate(.simulate)
                    }.foregroundStyle(OutpacePalette.teal).padding(.top,10)
                }
                ConceptGallery(review:review,selected:chosen?.id,
                    canChoose:canChooseDesign,
                    model:linkedItem,buildOnSelect:buildOnSelect,choose:buildOnSelect ? selectAndBuild : chooseDesign)
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        } else if !chat.history.options.isEmpty {
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    ForEach(chat.history.options) { option in
                        if let item=state.options.first(where:{$0.id==option.id}) {
                            OptionThumbnail(item:item)
                            Text(option.label).font(.headline)
                            Text(option.mass_g.formatted()+" g modeled")
                            Button("Open in Design") {openDesign(item.id)}
                        }
                    }
                }.padding(18)
            }
        } else {
            ContentUnavailableView {
                Label("Compare options",systemImage:"square.on.square")
            } description: {
                Text("Explore how different designs address the same constraints and what each gives up.")
            } actions: {
                if situation?.answer == nil {
                    Button("Review environment",action:showEnvironment)
                } else {
                    Button("Generate comparisons") { generate(.compare,"Compare two approaches to the confirmed operating conditions and save both in Options.") }
                        .disabled(!canGenerate)
                }
            }
        }
    }

    @ViewBuilder private var geometryViewport: some View {
        if let comparison = state.comparison, let model = state.model {
            comparisonViewport(comparison, model: model)
        } else {
            singleViewport
        }
    }

    private var singleViewport: some View {
        ZStack(alignment: .top) {
            OutpacePalette.surface
            if let model = state.model {
                CanvasView(model: model, reset: state.cameraReset, select: { key, point in
                            partCardOpen = key != nil
                            showInspector = false
                            state.pick(key, point)
                        },
                           cameraChanged: state.synchronizeCamera,
                           edges: state.visibleCADEdges, edgeSelected: state.pickEdge)
                    .accessibilityLabel("3D CAD viewport")
                VStack {
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(state.active?.title ?? "").font(.system(size: 16, weight: .semibold))
                            Text(state.active?.iteration == true ? "Checkpoint · In progress" :
                                chatVersions.firstIndex(where: { $0.id == state.active?.id }).map { "CAD version \($0+1)" } ?? state.active?.subtitle ?? "").font(.caption).foregroundStyle(.white.opacity(0.7))
                        }
                        Spacer()
                        Button { state.resetCamera() } label: {
                            Image(systemName: "viewfinder").padding(6)
                        }.buttonStyle(.plain).help("Reset camera").accessibilityLabel("Reset camera")
                    }.padding(12)
                    Spacer()
                    HStack {
                        if state.scaleReference != .hidden {
                            Text(state.scaleReference.rawValue).font(.caption)
                        } else {
                            Label("Drag to orbit · Scroll to zoom", systemImage: "rotate.3d").font(.caption)
                        }
                        Spacer()
                        Text("X / Y / Z · " + measures.symbol).font(.system(size: 11, design: .monospaced))
                    }.padding(12)
                }.foregroundStyle(.white.opacity(0.88))
                // Keep the instructional overlays from consuming viewport input.
                .allowsHitTesting(false)
                HStack {
                    Spacer()
                    cameraMenu
                }.padding(.top, 12).padding(.trailing, 10)
            } else if chat.running && workspace.page == .design {
                BuildingCanvas(concept:chat.buildingChoice ?? chosen, status:chat.progress.milestone ?? chat.status)
            } else {
                VStack(spacing: 10) {
                    Image(systemName: "cube.transparent").font(.largeTitle)
                    Text(state.draftProject == nil ? "Open CAD or choose a design" : "Describe your design in CAD Chat")
                }.foregroundStyle(.white.opacity(0.8)).frame(maxHeight: .infinity)
            }
        }
    }

    private var cameraMenu: some View {
        Menu {
            ForEach(CameraPreset.allCases, id: \.self) { preset in
                Button(preset.title) { state.setPreset(preset) }
            }
            Divider()
            Button(state.display == .solid ? "Show wireframe" : "Show solid") {
                state.setDisplay(state.display == .solid ? .wireframe : .solid)
            }
            Menu("Part colors") {
                ForEach(AssemblyColors.allCases, id: \.self) { mode in
                    Button { state.setAssemblyColors(mode) } label: {
                        if state.assemblyColors == mode { Label(mode.rawValue, systemImage: "checkmark") }
                        else { Text(mode.rawValue) }
                    }
                }
            }.disabled(state.comparison != nil || state.alternateScene != nil || state.structuralField != nil || state.thermalDisplayed)
            Menu("Scale reference") {
                ForEach(ScaleReference.allCases, id: \.self) { reference in
                    Button { state.setScaleReference(reference) } label: {
                        if state.scaleReference == reference { Label(reference.rawValue, systemImage: "checkmark") }
                        else { Text(reference.rawValue) }
                    }
                }
            }.disabled(state.comparison != nil)
            Button("Fit models") { state.resetCamera() }
        } label: {
            Label("View", systemImage: "viewfinder")
        }.controlSize(.small).fixedSize()
    }

    private func comparisonViewport(_ comparison: ViewerComparison, model: ReviewScene) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Label("Compare designs", systemImage: "rectangle.split.2x1")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                cameraMenu
                Button("Close comparison", systemImage: "xmark") { state.closeComparison() }
                    .controlSize(.small)
            }.padding(10)
            Divider()
            HStack(spacing: 1) {
                comparisonPane("Baseline", side: comparison.report.baseline, model: comparison.baseline,
                               select: state.pickBaseline)
                comparisonPane("Candidate", side: comparison.report.candidate, model: model,
                               select: state.pick)
            }.background(Color(nsColor: .separatorColor))
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func comparisonPane(_ title: String, side: ViewerSide, model: ReviewScene,
                                select: @escaping (String?, SCNVector3?) -> Void) -> some View {
        VStack(spacing: 0) {
            HStack {
                Text(title).font(.caption.weight(.semibold))
                Spacer()
                Text(side.shortID).font(.caption.monospaced()).foregroundStyle(.secondary)
                if side.status == "preview" { Text("Preview").font(.caption).foregroundStyle(.secondary) }
            }.padding(10)
            CanvasView(model: model, reset: state.cameraReset, select: select,
                       cameraChanged: state.synchronizeCamera)
                .accessibilityLabel(title + " 3D CAD viewport")
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func compareInspector(_ report: ViewerComparisonReport) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Comparison").font(.headline)
                Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 7) {
                    GridRow {
                        Color.clear.frame(width: 1, height: 1).accessibilityHidden(true)
                        Text("Baseline").foregroundStyle(.secondary)
                        Text("Candidate").foregroundStyle(.secondary)
                    }
                    GridRow {
                        Text("Mass")
                        Text(report.baseline.mass_g.map { String(format: "%.4g g", $0) } ?? "—")
                        Text(report.candidate.mass_g.map { String(format: "%.4g g", $0) } ?? "—")
                    }
                    GridRow {
                        Text("STEP solids")
                        Text(report.baseline.solids.map(String.init) ?? "—")
                        Text(report.candidate.solids.map(String.init) ?? "—")
                    }
                    GridRow {
                        Text("Interferences")
                        Text(report.baseline.interference_count.map(String.init) ?? "—")
                        Text(report.candidate.interference_count.map(String.init) ?? "—")
                    }
                }.font(.caption).monospacedDigit()
                Divider()
                if report.difference.status == "compared" {
                    Text("Changed occurrences").font(.subheadline.weight(.semibold))
                    if report.difference.changes.isEmpty {
                        Text("No definition or placement changes").foregroundStyle(.secondary).font(.caption)
                    }
                    ForEach(Array(report.difference.changes.prefix(20))) { change in
                        Button {
                            state.inspectComparison([change.occurrence])
                        } label: {
                            HStack {
                                Text(change.occurrence).fontWeight(.medium)
                                Spacer()
                                Text(change.changes.map { $0.capitalized }.joined(separator: ", "))
                                    .foregroundStyle(.secondary)
                            }.font(.caption)
                        }.buttonStyle(.link)
                    }
                    if let total = report.difference.total, total > 20 {
                        Text("\(total) changed occurrences").foregroundStyle(.secondary).font(.caption)
                    }
                }
                comparisonIssues("Baseline issues", side: report.baseline)
                comparisonIssues("Candidate issues", side: report.candidate)
            }.padding(14)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func comparisonIssues(_ title: String, side: ViewerSide) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.subheadline.weight(.semibold))
            if side.issues.isEmpty {
                Text("No recorded issues").foregroundStyle(.secondary).font(.caption)
            }
            ForEach(side.issues) { issue in
                Button {
                    state.inspectComparison(issue.occurrences)
                } label: {
                    HStack {
                        Label(issue.title, systemImage: issue.severity == "blocker" ?
                              "exclamationmark.triangle" : "info.circle")
                            .foregroundStyle(issue.severity == "blocker" ? Color.orange : accent)
                        if let volume = issue.detail.volume_mm3 {
                            Text(measures.volume(volume)).foregroundStyle(.secondary)
                        }
                    }
                }.buttonStyle(.link).disabled(issue.occurrences.isEmpty).font(.caption)
                Text(issue.action).font(.caption).foregroundStyle(.secondary)
            }
        }.padding(.top, 4)
    }

    private var movePreview: some View {
        VStack(alignment:.leading) {
            HStack(spacing: 7) {
                ForEach(0..<3) { axis in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(["X", "Y", "Z"][axis] + " " + measures.symbol).font(.caption2).foregroundStyle(.secondary)
                        TextField("0", value: Binding(get: { state.delta[axis] / measures.scale },
                            set: { state.offset(axis, $0 * measures.scale) }),
                            format: .number.precision(.fractionLength(0...5)))
                            .textFieldStyle(.roundedBorder).accessibilityLabel(["X", "Y", "Z"][axis] + " offset")
                    }
                }
            }
            HStack {
                Button("Reset move") { state.resetPreview() }
                Spacer(minLength: 2)
                Button("Copy change") { state.copyChange() }.tint(accent)
            }.controlSize(.small)
        }
    }

    private var details: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 9) {
                Text("Inspector").font(.headline)
                if let part = state.part {
                    Text(part).font(.system(size: 12, weight: .semibold, design: .monospaced))
                        .lineLimit(1).accessibilityIdentifier("selected-part")
                    if let mate = state.evidence.mates.first(where: { $0.child == part && !$0.checkOnly }) {
                        HStack {
                            Button(mate.title) { inspector = .mates }.buttonStyle(.link)
                            Spacer()
                            Button(state.hidden.contains(part) ? "Show" : "Hide") { state.toggleHide() }
                        }.controlSize(.small)
                    } else {
                        movePreview
                    }
                } else {
                    Text("Select a part to inspect or preview a move.")
                        .foregroundStyle(.secondary).font(.subheadline)
                }
                Picker("Inspector view", selection: $inspector) {
                    ForEach(Inspector.allCases.filter { tab in
                        switch tab {
                        case .mates: !state.evidence.mates.isEmpty
                        case .motion: state.motion != nil
                        case .joint: state.joint != nil
                        case .analysis: state.structural != nil
                        case .thermal: state.thermal != nil
                        case .mass: state.mass != nil
                        case .delivery: state.shop != nil
                        case .electronics: state.pcb != nil
                        case .harness: state.harness != nil
                        default: true
                        }
                    }) { tab in
                        Text(tab.rawValue).tag(tab)
                    }
                }.pickerStyle(.segmented).labelsHidden()
            }.padding(13)
            Divider()
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 9) {
                    switch inspector {
                    case .issues: checks
                    case .features: features
                    case .mates: mates
                    case .motion: motionPanel
                    case .joint: jointPanel
                    case .analysis: structuralPanel
                    case .thermal: thermalPanel
                    case .mass: massPanel
                    case .delivery: deliveryPanel
                    case .electronics: electronicsPanel
                    case .harness: harnessPanel
                    case .order: order
                    }
                }.padding(13)
            }
        }
    }

    @ViewBuilder private var checks: some View {
        if let review = state.tolerances {
            toleranceChecks(review)
            Divider()
        }
        if let geometry = state.geometry {
            Text("Exact CAD measurements").font(.subheadline.weight(.semibold))
            ForEach(geometry.measurements) { row in
                Button {
                    state.inspectMeasurement(row)
                } label: {
                    HStack(alignment: .firstTextBaseline) {
                        Image(systemName: row.passed == false ? "exclamationmark.triangle" :
                            row.passed == true ? "checkmark.circle" : "ruler")
                            .foregroundStyle(row.passed == false ? Color.orange : accent)
                        VStack(alignment: .leading) {
                            Text(row.id.replacingOccurrences(of: "_", with: " ").capitalized)
                            if let low = row.min_value {
                                Text(String(format: "Minimum %.4g %@", low, row.unit)).foregroundStyle(.secondary)
                            }
                            if let high = row.max_value {
                                Text(String(format: "Maximum %.4g %@", high, row.unit)).foregroundStyle(.secondary)
                            }
                        }
                        Spacer(minLength: 4)
                        Text(row.display).monospacedDigit()
                    }.font(.caption)
                }.buttonStyle(.link)
            }
            Divider()
        }

        if let trial = state.searchTrial {
            let passed = trial.state == "passed"
            Label(passed ? "Candidate passed exact checks" : "Candidate failed an exact check",
                  systemImage: passed ? "checkmark.seal" : "exclamationmark.triangle.fill")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(passed ? accent : .orange)
            Text(trial.id).font(.system(size: 10, design: .monospaced)).textSelection(.enabled)
            ForEach(0..<trial.attempt.verification.count, id: \.self) { index in
                let check = trial.attempt.verification[index]
                VStack(alignment: .leading, spacing: 3) {
                    Label(check.metric.replacingOccurrences(of: "_", with: " ").capitalized,
                          systemImage: check.passed ? "checkmark.circle" : "xmark.circle.fill")
                        .foregroundStyle(check.passed ? Color.secondary : Color.orange)
                    Text(String(format: "%.5g  %@  %.5g", check.actual, check.comparison, check.limit))
                        .font(.caption.monospacedDigit()).textSelection(.enabled)
                }.font(.caption)
            }
            Divider()
        }
        if !state.candidates.isEmpty {
            Label("Possible overlaps", systemImage: "exclamationmark.triangle.fill")
                .font(.subheadline.weight(.semibold)).foregroundStyle(.orange)
            Text("Bounding-box preview. Ask the agent for the exact fit check.")
                .font(.caption).foregroundStyle(.secondary)
            ForEach(Array(state.candidates.prefix(16)), id: \.self) { name in
                Text(name).font(.system(size: 11, design: .monospaced))
            }
            Divider()
        }
        if state.evidence.checks.isEmpty {
            Text("This bundle has no synthesis checks.")
                .font(.subheadline).foregroundStyle(.secondary)
        } else {
            ForEach(state.evidence.checks) { item in
                if item.occurrences.isEmpty {
                    checkRow(item)
                } else {
                    Button { state.highlight(item.occurrences) } label: { checkRow(item) }
                        .buttonStyle(.link)
                }
            }
        }
    }

    private func toleranceChecks(_ review: ToleranceReview) -> some View {
        return VStack(alignment: .leading, spacing: 8) {
            Label(review.worst_case_checks_passed ? "Tolerance limits pass" : "Worst-case tolerance fails",
                  systemImage: review.worst_case_checks_passed ? "checkmark.seal" : "exclamationmark.triangle")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(review.worst_case_checks_passed ? accent : .orange)
            ForEach(review.stack_checks) { stack in
                Button { state.highlight(review.occurrences(for: stack)) } label: {
                    Text(stack.id.replacingOccurrences(of: "_", with: " ").capitalized)
                        .font(.subheadline.weight(.medium))
                }.buttonStyle(.link)
                Text("Nominal \(measures.length(stack.nominal_mm))")
                Text("Worst case \(measures.number(stack.worst_case.min_mm)) to \(measures.length(stack.worst_case.max_mm))")
                if let lower = stack.limits.min_mm {
                    Text("Minimum \(measures.length(lower))")
                }
                if let upper = stack.limits.max_mm {
                    Text("Maximum \(measures.length(upper))")
                }
                Text("Worst-case margin \(measures.length(stack.worst_case.margin_mm))")
                    .foregroundStyle(stack.worst_case.passed ? Color.secondary : Color.orange)
                if let stats = stack.statistics {
                    Text("Modeled in spec " + stats.display)
                        .foregroundStyle(.secondary)
                }
                ForEach(Array(stack.sensitivity.prefix(4))) { term in
                    Text("\(term.quantity.replacingOccurrences(of: "_", with: " ").capitalized) contributes \(measures.length(term.span_mm)) of spread")
                        .foregroundStyle(.secondary)
                }
            }
        }.font(.caption).monospacedDigit()
    }

    private func checkRow(_ item: CheckRow) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 7) {
            Image(systemName: item.passed ? "checkmark.circle" : "exclamationmark.triangle")
                .foregroundStyle(item.passed ? accent : .orange)
            Text(item.name).lineLimit(2)
            Spacer(minLength: 4)
            Text(item.detail).monospacedDigit().foregroundStyle(.secondary)
        }.font(.caption)
    }

    @ViewBuilder private var motionPanel: some View {
        if let motion = state.motion {
            let format = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...4))
            let title = motion.status == "clear" ? "Clear over full path" :
                motion.status == "blocked" ? "Clearance violation" : "Path unresolved"
            Label(title, systemImage: motion.status == "clear" ? "checkmark.circle" : "exclamationmark.triangle")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(motion.status == "clear" ? accent : .orange)
            Text("\(motion.pairCount) pairs · \(motion.queryCount) exact distance checks")
                .font(.caption).foregroundStyle(.secondary)
            if let lower = motion.lowerGap {
                Text("Certified gap ≥ \(((lower / measures.scale * 10_000).rounded(.down) / 10_000), format: format) \(measures.symbol)").font(.caption).monospacedDigit()
            }
            Slider(value: Binding(get: { Double(state.motionIndex) },
                                  set: { state.setMotionIndex(Int($0)) }),
                   in: 0...Double(motion.frames.count - 1), step: 1) {
                Text("Solved poses")
            }
            Text("\(motion.frames[state.motionIndex].at_s, format: format) s · Pose \(state.motionIndex + 1) of \(motion.frames.count)")
                .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            Divider()
            Button(motion.status == "blocked" ? "Show clearance violation" : "Show tightest sample") {
                state.setMotionIndex(motion.sampleIndex)
            }.buttonStyle(.link)
            Text(motion.sample.occurrences.joined(separator: " · "))
                .font(.caption).fontWeight(.medium)
            Text("Gap \(measures.length(motion.sample.distance_mm)) · Required \(measures.length(motion.sample.minimum_mm))")
                .font(.caption).monospacedDigit()
            if let overlap = motion.sample.common_volume_mm3, overlap > 0 {
                Text("Common volume \(measures.volume(overlap))").font(.caption).foregroundStyle(.orange)
            }
            HStack {
                Button("Sample STEP") { state.showSTEP("motion-witness.step") }
                Button("End STEP") { state.showSTEP("motion-end.step") }
            }.controlSize(.small)
        }
    }

    @ViewBuilder private var jointPanel: some View {
        if let joint = state.joint {
            let passed = joint.status == "within_inputs"
            Label(JointReview.title(joint.status),
                systemImage: passed ? "checkmark.circle" : "exclamationmark.triangle")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(passed ? accent : .orange)
            if let grip = joint.fit.grip_mm {
                Text("\(joint.fit.sites.count) bolt sites · \(measures.length(grip)) grip")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ForEach(Array(joint.issues.enumerated()), id: \.offset) { _, issue in
                Button(issue.title) { state.highlight(issue.occurrences) }
                    .buttonStyle(.link).foregroundStyle(.orange)
            }
            if joint.cases.indices.contains(jointIndex) {
                Divider()
                Picker("Load case", selection: $jointIndex) {
                    ForEach(joint.cases.indices, id: \.self) { index in
                        Text(joint.cases[index].title).tag(index)
                    }
                }
                let result = joint.cases[jointIndex]
                Text(JointReview.title(result.status))
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(result.status == "within_inputs" ? accent : .orange)
                if !result.missing.isEmpty {
                    let absent = joint.fit.sites.filter { result.missing.contains($0.id) }.map(\.bolt)
                    Button("Highlight lost fastener") { state.highlight(absent) }.buttonStyle(.link)
                }
                ForEach(result.sites, id: \.site) { row in
                    if let check = row.controlling { jointSite(row, check) }
                }
            }
        }
    }

    private func jointSite(_ row: JointReview.ResultSite, _ check: JointReview.Check) -> some View {
        let format = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...2))
        let targets = [row.bolt] + (check.occurrence.map { [$0] } ?? [])
        return Button {
            state.select(row.bolt)
            state.highlight(targets)
        } label: {
            VStack(alignment: .leading, spacing: 3) {
                Text(row.bolt + " · " + check.title)
                    .font(.caption.weight(.medium)).lineLimit(2)
                Text("\(check.demand, format: format) / \(check.capacity, format: format) \(check.units)")
                    .font(.caption).monospacedDigit()
                    .foregroundStyle(check.passed ? Color.secondary : Color.orange)
            }.frame(maxWidth: .infinity, alignment: .leading)
        }.buttonStyle(.link)
    }

    @ViewBuilder private var harnessPanel: some View {
        if let harness = state.harness {
            Picker("Cable route", selection: $harnessRouteID) {
                ForEach(harness.candidates) { route in
                    Text(route.id.replacingOccurrences(of: "_", with: " ").capitalized).tag(route.id)
                }
            }.onChange(of: harnessRouteID) { _, id in
                if let route = harness.candidates.first(where: { $0.id == id }) {
                    state.showHarnessRoute(route)
                }
            }
            if let route = harness.candidates.first(where: { $0.id == harnessRouteID }) {
                let clear = route.issues.isEmpty
                Label(clear ? "Route checks clear" : "Route blocked",
                      systemImage: clear ? "checkmark.circle" : "exclamationmark.triangle")
                    .font(.subheadline.weight(.semibold)).foregroundStyle(clear ? accent : .orange)
                if let length = route.length_mm {
                    let span = "Centerline \(measures.length(length))"
                    let radius = route.bends?.map(\.radius_mm).min()
                    let size = radius.map { " · Bend R\(measures.length($0))" } ?? ""
                    Text(span + size).font(.caption)
                }
                if let gap = route.nearest_clearance_mm {
                    Text("Closest cable gap \(measures.length(gap))").font(.caption)
                }
                Text("Checked straight plug travel \(measures.length(harness.plug_service_travel_mm))")
                    .font(.caption).foregroundStyle(.secondary)
                HStack {
                    if let file = route.step_file { Button("Route STEP") { state.showSTEP(file) } }
                    if route.id == harness.selected && harness.status == "clear" {
                        Button("Cut list") { state.showHarnessCuts() }
                    }
                }.controlSize(.small)
                ForEach(Array(route.issues.enumerated()), id: \.offset) { _, issue in
                    Button { state.highlight(issue.occurrences) } label: {
                        VStack(alignment: .leading, spacing: 3) {
                            Label(issue.title, systemImage: "scope")
                            if let a = issue.actual_mm, let b = issue.required_mm {
                                Text("R\(measures.length(a)) · requires R\(measures.length(b))")
                            } else if let detail = issue.detail { Text(detail) }
                            else if !issue.occurrences.isEmpty { Text(issue.occurrences.joined(separator: " · ")) }
                        }.font(.caption)
                    }.buttonStyle(.link)
                }
            }
        }
    }

    @ViewBuilder private var electronicsPanel: some View {
        if let pcb = state.pcb {
            let conflict = pcb.status == "conflict"
            let title = conflict ? "Board fit issues" : pcb.checked_envelopes.isEmpty ? "KiCad laminate" : "Declared fit checks clear"
            Label(title, systemImage: conflict ? "exclamationmark.triangle" : "cpu")
                .font(.subheadline.weight(.semibold)).foregroundStyle(conflict ? .orange : accent)
            if !pcb.checked_envelopes.isEmpty {
                let mountLabel = pcb.mounting.count == 1 ? "mount check" : "mount checks"
                Text("\(pcb.checked_envelopes.count) component envelopes · \(pcb.mounting.count) \(mountLabel)")
                    .font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing: 6) {
                Button("Show KiCad PCB") { state.showPCBFile("board.kicad_pcb") }
                Button("Show board STEP") { state.showPCBFile("board.step") }
            }.controlSize(.small)
            ForEach(Array(pcb.issues.enumerated()), id: \.offset) { _, issue in
                Button { state.highlight(issue.occurrences) } label: {
                    VStack(alignment: .leading, spacing: 3) {
                        Label(issue.title, systemImage: "scope")
                        Text(issue.occurrences.joined(separator: " · ")).foregroundStyle(.secondary)
                    }.font(.caption)
                }.buttonStyle(.link)
            }
            ForEach(pcb.mounting, id: \.hole) { row in
                Button { state.highlight(["pcb_board", row.occurrence]) } label: {
                    Label("Mount \(row.hole) · \(row.passed ? "clear" : "check fit")",
                          systemImage: row.passed ? "checkmark.circle" : "exclamationmark.triangle")
                        .font(.caption)
                }.buttonStyle(.link)
            }
        }
    }

    @ViewBuilder private var deliveryPanel: some View {
        if let packet = state.shop {
            let summary = packet.contents.summary
            let title = packet.published != nil ? "Published for shop review" : summary.state == "blocked" ? "Shop packet blocked" : "Awaiting reviewer signature"
            Label(title, systemImage: summary.state == "blocked" ? "exclamationmark.triangle" : "shippingbox")
                .font(.subheadline.weight(.semibold)).foregroundStyle(summary.state == "blocked" ? .orange : accent)
            Text(summary.profile == "mill_review" ? "Mill documentation" : "Router documentation")
                .font(.caption).foregroundStyle(.secondary)
            let blockLabel = summary.blocking_count == 1 ? "blocker" : "blockers"
            let reviewLabel = summary.exception_count == 1 ? "review item" : "review items"
            Text("\(packet.contents.files.count) files · \(summary.blocking_count) \(blockLabel) · \(summary.exception_count) \(reviewLabel)")
                .font(.caption)
            if let published = packet.published {
                Text("Reviewer \(published.reviewer)").font(.caption).foregroundStyle(.secondary)
                Button("Show release ZIP") { state.showShopFile("shop-release.zip") }.controlSize(.small)
            }
            HStack(spacing: 6) {
                Button("Open drawing") { state.openDrawing() }
                Button("Inspection CSV") { state.showShopFile("inspection-plan.csv") }
                Button("BOM") { state.showShopFile("bom.csv") }
            }.controlSize(.small)
            ForEach(packet.contents.evidence_claims ?? []) { claim in
                Label(claim.id.replacingOccurrences(of: "_", with: " ").capitalized,
                      systemImage: claim.satisfied ? "checkmark.circle" : "exclamationmark.circle")
                    .font(.caption).foregroundStyle(claim.satisfied ? accent : .orange)
            }
            ForEach(packet.contents.engineering_records ?? []) { entry in
                let target = entry.scope.id ?? "Assembly"
                let disposition = entry.disposition.replacingOccurrences(of: "_", with: " ").capitalized
                VStack(alignment: .leading, spacing: 3) {
                    if let file = entry.files["evidence.json"] {
                        Button(entry.title) { state.showShopFile(file) }.buttonStyle(.link)
                    }
                    Text(target + " · " + disposition).foregroundStyle(.secondary)
                }.font(.caption)
            }
            ForEach(Array(packet.contents.issues.enumerated()), id: \.offset) { _, issue in
                let targets = packet.parts.first { $0.id == issue.target }?.occurrences ?? []
                let title = [issue.title, issue.target].compactMap { $0 }.joined(separator: " · ")
                VStack(alignment: .leading, spacing: 3) {
                    if targets.isEmpty {
                        Label(title, systemImage: "info.circle").font(.caption)
                    } else {
                        Button { state.highlight(targets) } label: {
                            Label(title, systemImage: "scope").font(.caption)
                        }.buttonStyle(.link)
                    }
                    if let size = issue.measurement {
                        Text("\(measures.length(size.actual_mm)) modeled · requires \(measures.number(size.nominal_mm)) ± \(measures.length(size.tolerance_mm))")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    @ViewBuilder private var massPanel: some View {
        if let mass = state.mass {
            let format = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...2))
            let issue = ["over_limit", "uncertain", "incomplete"].contains(mass.status)
            Label(mass.title, systemImage: issue ? "exclamationmark.triangle" : "scalemass")
                .font(.subheadline.weight(.semibold)).foregroundStyle(issue ? .orange : accent)
            if let total = mass.mass_g {
                Text("\(total, format: format) g modeled").font(.headline).monospacedDigit()
            } else {
                Text("\(mass.known_mass_g, format: format) g subtotal · \(mass.missing_mass_count) unresolved")
                    .font(.caption)
            }
            if let limit = mass.max_mass_g { Text("Limit \(limit, format: format) g").font(.caption) }
            if let bounds = mass.mass_range_g, let low = bounds.first, let high = bounds.last {
                Text("Mass range \(low, format: format)–\(high, format: format) g").font(.caption)
            }
            if let center = mass.center_mm {
                let position = center.map(measures.number).joined(separator: " / ")
                Text("Center of gravity \(position) \(measures.symbol)").font(.caption).foregroundStyle(.secondary)
            }
            Divider()
            ForEach(mass.occurrences) { row in
                Button { state.highlight([row.id]) } label: {
                    VStack(alignment: .leading, spacing: 3) {
                        HStack {
                            Text(row.id.replacingOccurrences(of: "_", with: " ").capitalized)
                            Spacer()
                            if let value = row.mass_g { Text("\(value, format: format) g").monospacedDigit() }
                        }.font(.subheadline)
                        if let material = row.material {
                            Text(material.name).font(.caption).help(material.source)
                        }
                        if let stock = row.stock {
                            Text("\(stock.sku) · \(measures.length(stock.thickness_mm)) stock").font(.caption)
                        }
                        if let finish = row.finish { Text(finish).font(.caption) }
                        ForEach(row.issues, id: \.self) { flag in
                            Text(flag.replacingOccurrences(of: "_", with: " ").capitalized)
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }.buttonStyle(.link)
            }
        }
    }

    @ViewBuilder private var structuralPanel: some View {
        if let analysis = state.structural, analysis.loads.indices.contains(structuralIndex) {
            let load = analysis.loads[structuralIndex]
            let format = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...4))
            Label(StructuralReview.status(load.status),
                systemImage: load.status == "within_limits" ? "checkmark.circle" : "exclamationmark.triangle")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(load.status == "within_limits" ? accent : .orange)
            Text("\(analysis.summary.fine_tetrahedra.formatted()) tetrahedra · \(analysis.summary.occurrence)")
                .font(.caption).foregroundStyle(.secondary)
            Picker("Structural load", selection: $structuralIndex) {
                ForEach(analysis.loads.indices, id: \.self) { index in
                    Text(analysis.loads[index].id.replacingOccurrences(of: "_", with: " ").capitalized).tag(index)
                }
            }.onChange(of: structuralIndex) { _, index in
                let field = analysis.loads[index].fine.views.first(where: { $0.kind == state.structuralField?.kind })
                state.showStructuralField(field ?? analysis.loads[index].fine.views.first)
            }
            HStack {
                Button("CAD") { state.showStructuralField(nil) }
                ForEach(load.fine.views) { field in
                    Button(field.title) { state.showStructuralField(field) }
                }
            }.controlSize(.small)
            if let field = state.structuralField {
                HStack(spacing: 0) {
                    ForEach(Array(field.colors.enumerated()), id: \.offset) { _, rgba in
                        Rectangle().fill(Color(red: rgba[0], green: rgba[1], blue: rgba[2]))
                    }
                }.frame(height: 10)
                HStack {
                    Text("0").font(.caption)
                    Spacer()
                    Text("\(field.maximum, format: format) \(field.unit)").font(.caption)
                }
                if field.visual_displacement_scale != 0 {
                    Text("Deformation displayed ×\(field.visual_displacement_scale, format: format)")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            Divider()
            Text("Peak displacement \(measures.length(load.fine.displacement_max_mm))")
                .font(.caption).monospacedDigit()
            Text("Sampled Von Mises peak \(load.fine.sampled_von_mises_peak_mpa, format: format) MPa")
                .font(.caption).monospacedDigit()
            if let change = load.relative_change["displacement_max_mm"] {
                Text("Displacement mesh change \(change, format: .percent.precision(.fractionLength(0...2)))")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ForEach(load.limits) { limit in
                let unit = limit.metric == "displacement_max_mm" ? measures.symbol : "MPa"
                let divisor = unit == "MPa" ? 1.0 : measures.scale
                let name = limit.metric == "displacement_max_mm" ? "Displacement" : "Sampled stress"
                Label("\(name) \(limit.demand / divisor, format: format) / \(limit.limit / divisor, format: format) \(unit)",
                      systemImage: limit.passed ? "checkmark.circle" : "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(limit.passed ? Color.secondary : Color.orange)
            }
        }
    }

    @ViewBuilder private var thermalPanel: some View {
        if let caseResult = state.thermal {
            let summary = caseResult.summary
            let balance = caseResult.fine.heat_balance
            let format = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...4))
            let concern = summary.status == "over_limit" || summary.status == "unresolved_mesh"
            Label(StructuralReview.status(summary.status),
                  systemImage: concern ? "exclamationmark.triangle" : "checkmark.circle")
                .font(.subheadline.weight(.semibold)).foregroundStyle(concern ? .orange : accent)
            Text("\(caseResult.fine.tetrahedra.formatted()) tetrahedra · \(summary.occurrence)")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("CAD") { state.showThermalField(false) }
                Button("Temperature") { state.showThermalField(true) }
                Button("VTK field") { state.showThermalVolume() }
            }.controlSize(.small)
            if state.thermalDisplayed {
                HStack(spacing: 0) {
                    ForEach(Array(caseResult.view.colors.enumerated()), id: \.offset) { _, rgba in
                        Rectangle().fill(Color(red: rgba[0], green: rgba[1], blue: rgba[2]))
                    }
                }.frame(height: 10)
                HStack {
                    Text("\(caseResult.view.min_c, format: format) °C")
                    Spacer()
                    Text("\(caseResult.view.max_c, format: format) °C")
                }.font(.caption)
            }
            Divider()
            Group {
                Text("Peak \(summary.max_temperature_c, format: format) °C")
                if let limit = summary.limit_c { Text("Limit \(limit, format: format) °C") }
                Text("Mesh difference \(summary.mesh_change_c, format: format) °C")
                Text("Mesh tolerance \(summary.mesh_tolerance_c, format: format) °C")
                Text("Heat in \(balance.heat_in_w, format: format) W")
                Text("Heat out \(balance.convection_out_w + balance.thermostat_out_w, format: format) W")
                Text("Heat imbalance \(balance.imbalance_w, format: .number.notation(.scientific)) W")
            }.font(.caption).monospacedDigit()
        }
    }

    private var mates: some View { mateList(state.evidence.mates) }

    private func mateList(_ rows:[MateRow]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if rows.count == state.evidence.mates.count, let count = state.evidence.degreesOfFreedom {
                Text("\(count) motion coordinates").font(.caption).foregroundStyle(.secondary)
            }
            ForEach(rows) { mate in
                VStack(alignment: .leading, spacing: 5) {
                    HStack {
                        Text(mate.title).fontWeight(.semibold)
                        Spacer()
                        Text(mate.checkOnly ? "Position check" : mate.kind).foregroundStyle(.secondary)
                    }
                    Button { state.highlight([mate.parent, mate.child]) } label: {
                        Text(mate.parent + " → " + mate.child)
                    }.buttonStyle(.link)
                    ForEach(mate.coordinates) { coordinate in
                        HStack {
                            Text(coordinate.id)
                            Spacer()
                            let value = coordinate.value.formatted(.number.precision(.fractionLength(0...3))) + coordinate.symbol
                            if !reviewingHistory, let active = state.active, let project = active.editableProject, let revision = active.revision {
                                Button(value) {
                                    mateEdit = MatePositionEdit(project: project, revision: revision, branch: active.branch,
                                                                mate: mate, coordinate: coordinate)
                                }.buttonStyle(.link).disabled(chat.running)
                                    .accessibilityLabel("Edit \(coordinate.id) for \(mate.title), \(value)")
                            } else {
                                Text(value).foregroundStyle(.secondary)
                            }
                        }
                    }
                    Divider()
                }.font(.caption)
            }
        }
    }

    @ViewBuilder private var features: some View {
        ForEach(state.evidence.flatPatterns) { pattern in
            let size = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...3))
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Button(pattern.part + " flat DXF") { state.showFlatPattern(pattern) }
                    if let file = pattern.flat_step {
                        Button("Flat STEP") { state.showSTEP(file) }
                    }
                }.buttonStyle(.link)
                Text("\(measures.sizes([pattern.flat_length_mm,pattern.width_mm]))")
                    .foregroundStyle(.secondary)
                if let bends = pattern.bends {
                    DisclosureGroup("\(bends.count) bends · \(pattern.holes?.count ?? 0) holes") {
                        ForEach(bends) { bend in
                            let direction = bend.angle_deg > 0 ? "up" : "down"
                            Text("Bend \(bend.bend) \(abs(bend.angle_deg), format: size)° \(direction) at \(measures.length(bend.line_x_mm))")
                        }
                    }
                } else if let angle = pattern.bend_angle_deg {
                    Text("\(angle, format: size)° bend").foregroundStyle(.secondary)
                }
            }.font(.caption)
        }
        if state.evidence.features.isEmpty {
            Text("This bundle contains imported geometry. Feature order is available for Outpace-generated models.")
                .font(.subheadline).foregroundStyle(.secondary)
        } else {
            ForEach(state.evidence.features) { feature in
                if feature.dimensions.isEmpty && feature.steps.isEmpty {
                    featureLabel(feature)
                } else {
                    DisclosureGroup {
                        featureDimensions(feature)
                        featureSteps(feature)
                    } label: { featureLabel(feature) }
                }
            }
        }
    }

    private func featureLabel(_ feature: FeatureRow) -> some View {
        HStack {
            Text(feature.id).font(.system(size: 11, design: .monospaced)).lineLimit(1)
            Spacer(minLength: 4)
            Text(feature.operation.replacingOccurrences(of: "_", with: " "))
                .foregroundStyle(accent).lineLimit(1)
        }.font(.caption)
    }

    private func featureDimensions(_ feature: FeatureRow) -> some View {
        ForEach(feature.dimensions) { dimension in
            HStack {
                Text(dimension.title)
                Spacer()
                let length = dimension.unit == "mm" ? measures.length(dimension.value) : dimension.value.formatted(.number.precision(.fractionLength(0...3))) + dimension.unitSuffix
                if !reviewingHistory, let active = state.active, let project = active.editableProject, let revision = active.revision {
                    Button(length) {
                        dimensionEdit = SketchDimensionEdit(project: project, revision: revision, branch: active.branch,
                                                            feature: feature.id, dimension: dimension)
                    }.buttonStyle(.link).disabled(chat.running)
                    .accessibilityLabel("Edit \(dimension.title), \(length)")
                } else {
                    Text(length).foregroundStyle(.secondary)
                }
            }.font(.caption).padding(.vertical, 3)
        }
    }

    private func featureSteps(_ feature: FeatureRow) -> some View {
        ForEach(Array(feature.steps.enumerated()), id: \.element.id) { index, step in
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Text(step.title).lineLimit(1)
                    Spacer()
                    Text(step.suppressed ? "Suppressed" : step.operation).foregroundStyle(.secondary)
                }
                if !reviewingHistory, let active = state.active, let project = active.editableProject, let revision = active.revision {
                    HStack(spacing: 9) {
                        Button(step.suppressed ? "Preview restore" : "Preview suppress") {
                            let edit: JSONObject = ["op": "feature.suppress", "id": feature.id,
                                                   "step": step.id, "suppressed": !step.suppressed]
                            let label = (step.suppressed ? "Restore " : "Suppress ") + step.title
                            showStepPreview(project, revision, active.branch, feature.id, edit, label)
                        }.buttonStyle(.link)
                        Spacer()
                        Button {
                            moveStep(feature, index, to: index - 1, project: project, revision: revision, branch: active.branch)
                        } label: { Image(systemName: "arrow.up") }
                            .disabled(index == 0).accessibilityLabel("Move \(step.title) up")
                        Button {
                            moveStep(feature, index, to: index + 1, project: project, revision: revision, branch: active.branch)
                        } label: { Image(systemName: "arrow.down") }
                            .disabled(index + 1 == feature.steps.count).accessibilityLabel("Move \(step.title) down")
                    }.controlSize(.small).disabled(chat.running)
                }
            }.font(.caption).padding(.vertical, 4)
        }
    }

    private func moveStep(_ feature: FeatureRow, _ from: Int, to: Int, project: String, revision: String, branch: String) {
        var order = feature.steps.map(\.id)
        guard order.indices.contains(from), order.indices.contains(to) else { return }
        order.swapAt(from, to)
        let edit: JSONObject = ["op": "feature.reorder", "id": feature.id, "steps": order]
        let direction = to < from ? " up" : " down"
        showStepPreview(project, revision, branch, feature.id, edit, "Move " + feature.steps[from].title + direction)
    }

    private func showStepPreview(_ project: String, _ revision: String, _ branch: String, _ feature: String,
                                 _ edit: JSONObject, _ label: String) {
        chat.previewFeature(project: project, revision: revision, branch: branch, feature: feature, edit: edit, label: label)
        openProjectSection(.cad)
    }

    @ViewBuilder private var order: some View {
        if let bom = state.bom {
            purchasingReview(bom)
        } else if state.evidence.purchase.isEmpty {
            Text("This bundle has no purchase list.").foregroundStyle(.secondary).font(.subheadline)
        } else {
            ForEach(state.evidence.purchase) { item in
                VStack(alignment: .leading, spacing: 3) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(item.name).font(.caption.weight(.semibold))
                        Spacer()
                        Text("×" + item.qty).font(.caption).foregroundStyle(.secondary)
                    }
                    HStack {
                        if let url = item.vendor { Link("Supplier", destination: url).font(.caption) }
                        Spacer()
                        Text(item.cost.isEmpty ? "Request quote" : "$" + item.cost)
                            .monospacedDigit().font(.caption2).foregroundStyle(.secondary)
                    }
                    Divider().padding(.top, 4)
                }
            }
        }
    }

    private func purchasingReview(_ bom: BOMReview) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("\(bom.summary.batch) assemblies · \(bom.summary.occurrences_per_unit) occurrences each")
                .font(.caption.weight(.semibold))
            if bom.summary.issue_count + bom.summary.orders_needing_review > 0 {
                Text("\(bom.summary.issue_count) part issues · \(bom.summary.orders_needing_review) vendor lines to review")
                    .font(.caption).foregroundStyle(.orange)
            }
            HStack {
                Button("Show BOM CSV") { state.showBOMFile("bom.csv") }
                Button("Show order CSV") { state.showBOMFile("order-list.csv") }
            }.controlSize(.small).disabled(state.operation != nil)
            if !bom.orders.isEmpty { Divider() }
            ForEach(bom.orders) { row in orderRow(row, bom: bom) }
            if !bom.parts.isEmpty {
                Divider()
                Text("Assembly parts").font(.caption.weight(.semibold))
            }
            ForEach(bom.parts) { part in
                Button {
                    state.highlight(part.occurrences)
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(part.name.replacingOccurrences(of: "_", with: " "))
                            Spacer()
                            Text("\(part.method.capitalized) · \(part.quantity)").foregroundStyle(.secondary)
                        }.font(.caption)
                        if !part.issues.isEmpty {
                            Text(part.issues.map { $0.replacingOccurrences(of: "_", with: " ") }
                                .joined(separator: " · "))
                                .font(.caption2).foregroundStyle(.orange)
                        }
                    }
                }.buttonStyle(.link)
            }
        }
    }

    private func orderRow(_ row: BOMReview.Order, bom: BOMReview) -> some View {
        let bought = row.inputs.filter { $0.purpose == "part" }.map(\.ref)
        let pools = Set(row.inputs.filter { $0.purpose == "stock" }.map(\.ref))
        let produced = (bom.stock ?? []).filter { pools.contains($0.id) }.flatMap(\.part_ids)
        let partIDs = Set(bought + produced)
        let occurrences = bom.parts.filter { partIDs.contains($0.id) }.flatMap(\.occurrences)
        let countLabel = row.pieces_needed == 1 ? "piece" : "pieces"
        return VStack(alignment: .leading, spacing: 5) {
            Button(row.offer.item) { state.highlight(occurrences) }
                .buttonStyle(.link).font(.caption.weight(.semibold)).disabled(occurrences.isEmpty)
            Text("\(row.pieces_needed) \(countLabel) needed · \(row.on_hand_pieces) on hand")
                .font(.caption).monospacedDigit()
            HStack {
                if row.offer.product_url.scheme == "https" {
                    Link(row.supplier + " · " + row.sku, destination: row.offer.product_url)
                        .font(.caption)
                }
                Spacer(minLength: 3)
                if let packs = row.order_packs, let size = row.offer.pack_qty {
                    Text("\(packs) × \(size)").font(.caption).monospacedDigit()
                }
            }
            if let money = row.cost_minor, let currency = row.offer.currency {
                Text("Observed " + (Double(money) / 100).formatted(.currency(code: currency)))
                    .font(.caption2).foregroundStyle(.secondary)
            }
            if !row.flags.isEmpty {
                Text(row.flags.map { $0.replacingOccurrences(of: "_", with: " ") }.joined(separator: " · "))
                    .font(.caption2).foregroundStyle(.orange)
            }
            Divider()
        }
    }

    private var footer: some View {
        HStack(spacing: 12) {
            if let operation = state.operation {
                ProgressView().controlSize(.small)
                Text(operation)
            } else {
                Circle().fill(accent).frame(width: 7, height: 7)
                Text("Local workspace")
            }
            Spacer()
            if hasElements {
                Text("\(state.contents.product.count) product solids · \(state.contents.external.count) references")
            } else if let solids = vendorFit?.step_verified_solids ?? state.evidence.solids {
                Text("\(solids) STEP solids")
            }
            if state.active?.isFlowLayout == true { Text("Blocking diagram · reserved space only") }
            else if state.pcb == nil, let mass = state.evidence.mass { Text(measures.mass(mass / 1000) + (vendorFit == nil ? " modeled" : " modeled · modules excluded")) }
            if let sag = state.evidence.sag { Text(measures.length(sag) + " predicted sag") }
            if !state.hidden.isEmpty && state.proximity == nil {
                Button(hasElements ? "Show everything" : "Show all parts") { state.showAll() }.buttonStyle(.link)
            }
        }.font(.caption).foregroundStyle(.secondary)
            .padding(.horizontal, 15).padding(.vertical, 8)
    }


}

private struct SketchDimensionEdit: Identifiable {
    let id = UUID()
    let project: String
    let revision: String
    let branch: String
    let feature: String
    let dimension: SketchDimensionRow
}

private struct MatePositionEdit: Identifiable {
    let id = UUID()
    let project: String
    let revision: String
    let branch: String
    let mate: MateRow
    let coordinate: JointCoordinateRow
}

private struct PositionEditor: View {
    private let measures: DisplayUnits
    let title: String
    let detail: String
    let unit: String
    let limits: [Double]?
    let preview: (Double) -> Void
    @Environment(\.dismiss) private var dismiss
    @FocusState private var valueFocused: Bool
    @State private var input: String

    init(title: String, detail: String, current: Double, unit: String, limits: [Double]? = nil,
         preview: @escaping (Double) -> Void) {
        self.title = title
        self.detail = detail
        let display = DisplayUnits.preferred
        measures = display
        self.unit = unit
        self.limits = limits
        self.preview = preview
        _input = State(initialValue: (unit == "mm" ? current / display.scale : current).formatted(.number.grouping(.never).precision(.fractionLength(0...6))))
    }

    private var value: Double? {
        guard let entered = try? FloatingPointFormatStyle<Double>.number
            .parseStrategy.parse(input.trimmingCharacters(in: .whitespacesAndNewlines)) else { return nil }
        let value = unit == "mm" && measures == .imperial ? (entered * measures.scale * 1000).rounded()/1000 : entered
        guard value.isFinite, abs(value) <= (unit == "mm" ? 5000 : unit == "deg" ? 360 : 1)
        else { return nil }
        if unit == "mm" && abs(value * 1000 - (value * 1000).rounded()) >= 0.000001 { return nil }
        if unit == "ratio" && !(0...1).contains(value) { return nil }
        if let limits, limits.count == 2, !(limits[0]...limits[1]).contains(value) { return nil }
        return value
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(title).font(.headline)
            Text(detail).font(.caption).foregroundStyle(.secondary)
            HStack {
                TextField("Value", text: $input).textFieldStyle(.roundedBorder)
                    .focused($valueFocused)
                    .accessibilityLabel(unit == "mm" ? "Dimension in " + measures.symbol : unit == "deg" ? "Angle in degrees" : "Ratio")
                if unit != "ratio" { Text(unit == "deg" ? "°" : measures.symbol) }
            }
            if unit == "mm" && measures == .imperial, let value {
                Text("Preview at " + value.formatted() + " mm · 0.001 mm precision").font(.caption)
            }
            if let limits, limits.count == 2 {
                Text(limits.map { unit == "mm" ? measures.length($0) : $0.formatted() }.joined(separator: " to ")).font(.caption)
                    .foregroundStyle(.secondary)
            }
            HStack {
                Spacer()
                Button("Cancel", role: .cancel) { dismiss() }
                Button("Check preview") {
                    guard let value else { return }
                    preview(value)
                    dismiss()
                }.keyboardShortcut(.defaultAction).disabled(value == nil)
            }
        }.padding(20).frame(width: 310).onAppear { valueFocused = true }
    }
}

private struct ProjectCopyName: View {
    let file: URL
    let openCopy: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Open as a project copy").font(.headline)
            Text("A different revision already uses this project name.")
                .font(.caption).foregroundStyle(.secondary)
            Text(file.lastPathComponent).font(.caption).lineLimit(1)
            TextField("New project name", text: $name).textFieldStyle(.roundedBorder)
            Text("Use lowercase letters, digits, hyphens or underscores.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Spacer()
                Button("Cancel", role: .cancel) { dismiss() }
                Button("Open copy") {
                    dismiss()
                    openCopy(name)
                }.keyboardShortcut(.defaultAction)
                    .disabled(name.range(of: "^[a-z][a-z0-9_-]{0,47}$", options: .regularExpression) == nil)
            }
        }.padding(20).frame(width: 350)
    }
}

private enum CADPathAction: Identifiable {
    case open
    case save(project: String, revision: String)

    var id: String { title }
    var title: String {
        switch self {
        case .open: return "Open CAD from a path"
        case .save: return "Save a project to a path"
        }
    }
    var button: String {
        switch self {
        case .open: return "Open"
        case .save: return "Save"
        }
    }
}

private struct CADPathDialog: View {
    let action: CADPathAction
    let submit: (URL) -> Void
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool
    @State private var path = ""

    private var file: URL? {
        let typed = path.trimmingCharacters(in: .whitespacesAndNewlines) as NSString
        let expanded = typed.expandingTildeInPath
        return expanded.hasPrefix("/") ? URL(fileURLWithPath: expanded) : nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(action.title).font(.headline)
            TextField("Absolute file path", text: $path).textFieldStyle(.roundedBorder).focused($focused)
            HStack {
                Spacer()
                Button("Cancel", role: .cancel) { dismiss() }
                Button(action.button) {
                    guard let file else { return }
                    dismiss()
                    submit(file)
                }.keyboardShortcut(.defaultAction).disabled(file == nil)
            }
        }.padding(20).frame(width: 480).onAppear { focused = true }
    }
}

// Keep drafts, selections, camera state and in-flight MCP requests alive on tab changes.
private extension View {
    func workspacePage(_ visible:Bool) -> some View {
        self.opacity(visible ? 1:0)
            .allowsHitTesting(visible)
            .accessibilityHidden(!visible)
            .disabled(!visible)
            .zIndex(visible ? 1:0)
    }
}

// Route both shortcuts only in this window. Keep native typing undo and other windows intact.
struct MoveUndoKeys: NSViewRepresentable {
    var undo: () -> Bool

    final class Listener: NSView {
        var undoMove: (() -> Bool)?
        private var monitor: Any?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            stop()
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard let self, let window = self.window, window === event.window,
                      window.attachedSheet == nil, event.charactersIgnoringModifiers?.lowercased() == "z"
                else { return event }
                let flags = event.modifierFlags.intersection([.control, .command, .shift, .option])
                guard flags == .control || flags == .command else { return event }
                if let field = window.firstResponder as? NSTextView, field.isEditable {
                    guard flags == .control else { return event }
                    field.undoManager?.undo()
                    return nil
                }
                if event.isARepeat { return nil }
                return self.undoMove?() == true ? nil : event
            }
        }

        func stop() {
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
        }
    }

    func makeNSView(context: Context) -> Listener { Listener() }
    func updateNSView(_ view: Listener, context: Context) { view.undoMove = undo }
    static func dismantleNSView(_ view: Listener, coordinator: ()) { view.stop() }
}
