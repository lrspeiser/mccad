import AppKit
import SwiftUI
import Metal
import SceneKit
import UniformTypeIdentifiers

struct CADChatPane: View {
    @ObservedObject var chat: CADChatState
    let active: ReviewItem?
    let part: String?
    let edge: CADTopologyReference?
    let edgeTitle: String?
    let visibleRun: String?
    let select: (String, CADIteration?) -> Void
    @ObservedObject var engineering: EngineeringState
    let openProjectSection: (WorkflowTab) -> Void
    let activity: [WorkflowActivityRow]
    @ObservedObject var workflow: WorkflowState
    let reviewingHistory: Bool
    var placementMode = false
    var startMarkup:(()->Void)? = nil
    var compareLayouts: (() -> Void)? = nil
    var openAssembly: (() -> Void)? = nil
    var environment: (() -> Void)? = nil
    var advance: ((IntakeTask)->Void)? = nil
    var inDesign=false
    var firstMessage=false
    var wide=false
    var inspectSTEP:(()->Void)? = nil
    var tools: ChatWorkspace? = nil
    private var compact: Bool { tools != nil && !firstMessage }
    @State private var settings = false
    private enum Filter { case topic, version, project }
    @State private var filter: Filter = .topic
    @State private var showGuide = true
    private var fullThread: Bool { filter == .project }
    private var here: Bool { placementMode || chat.turnTopic == chat.topic }
    private var intake: Bool { placementMode || ["design", "environment", "options"].contains(chat.topic) }
    private var showDecision: Bool { intake || here || fullThread }
    private var guideVisible: Bool { showGuide && tools?.guide != nil }

    private var scope: String? {
        guard let tools, tools.versions.count > 1, let visibleRun,
              tools.versions.contains(where:{$0.id == visibleRun}) else {return nil}
        return visibleRun
    }

    private var thread: [ChatEntry] {
        if placementMode || fullThread { return ChatEntry.thread(chat.history.messages, activity) }
        let version = filter == .version ? scope : nil
        return ChatEntry.thread(chat.history.messages.filter {
            $0.topicID == chat.topic && (version == nil || $0.cadRun == version)
        }, activity.filter { row in
            let destination = WorkspacePanel.threads.first { $0.workflow != nil && $0.workflow == row.destination }
            return (destination ?? .design) == chat.currentTopic && (version == nil || row.run == version)
        })
    }

    private func versionTag(_ run:String?) -> String? {
        guard let run,let i = tools?.versions.firstIndex(where:{$0.id == run}) else {return nil}
        return "V\(i+1)"
    }
    @State private var goalArea:GoalArea?
    @AppStorage("cadChatProvider") private var storedProvider: CADChatProvider = .codex
    private var provider: CADChatProvider {
        CADChatProvider.available.contains(storedProvider) ? storedProvider : .codex
    }

    private var providerSelection: Binding<CADChatProvider> {
        Binding(get: { provider }, set: { storedProvider = $0 })
    }
    @State private var showTranscript = false
    @State private var followLatest = true
    @State private var pickingReference = false
    private let docx = UTType(filenameExtension: "docx") ?? .data

    private var transcript: String {
        if placementMode { return chat.history.transcript }
        var entries = thread.map { row -> String in
            switch row {
            case .local(let message):
                let label = fullThread ? WorkspacePanel.topic(message.topicID).threadTitle + " · " : ""
                return label + message.author + "\n" + message.text
            case .activity(let event):
                return "Project update\n" + event.text
            }
        }
        if showDecision, let question = chat.history.questionText { entries.append("Design questions\n" + question) }
        let text = entries.joined(separator: "\n\n")
        guard here, let error = chat.error else { return text }
        return text + (text.isEmpty ? "" : "\n\n") + "Error\n" + error
    }

    @AppStorage("codexModelChoice") private var codexModel = ""
    private var selectedModel: String { provider == .codex ? codexModel : chat.planModel }
    private var queueing: Bool { chat.running || !chat.history.queue.isEmpty }

    private var canStartTurn: Bool {
        !chat.running && (provider != .chatgpt ||
            (chat.planAccount?.connected == true &&
             chat.planAccount?.models.contains(where: { $0.id == selectedModel }) == true))
    }

    private var canSend: Bool {
        !reviewingHistory && (!placementMode || chat.placement != nil) && (canStartTurn || chat.running) && !workflow.busy && chat.draft.utf8.count <= 4000 && !chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func send() {
        guard canSend else { return }
        if !queueing { showGuide = false }
        if filter == .version && scope == nil { filter = .topic }
        chat.send(provider: provider, model: selectedModel, viewing: sameProjectSelection ? visibleRun : nil,
                  selected: sameProjectSelection ? part : nil,
                  edge: sameProjectSelection ? edge : nil)
    }

    var body: some View {
        Group {
            if firstMessage {
                opening.id(chat.history.key)
            } else if wide {
                conversation.frame(maxWidth:740).frame(maxWidth:.infinity)
            } else { conversation }
        }
        .sheet(item:$goalArea) { area in
            ChatToolSheet(chat:chat,workflow:workflow,provider:provider,model:selectedModel,
                visible:sameProjectSelection ? visibleRun : nil,current:sameProjectSelection ? active : nil,area:area,
                section:openProjectSection,sketch:startMarkup,environment:environment)
        }
        .task(id: chat.history.traceID) { await chat.restoreActivity() }
        .sheet(isPresented: $showTranscript) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Chat transcript").font(.headline)
                SelectableTranscript(text: transcript)
                    .frame(minWidth: 520, minHeight: 340)
                HStack {
                    Button("Copy chat") { putOnClipboard(transcript) }
                    Spacer()
                    Button("Done") { showTranscript = false }.keyboardShortcut(.cancelAction)
                }
            }.padding(16)
        }
        .fileImporter(isPresented: $pickingReference, allowedContentTypes: [.plainText, .pdf, .png, .jpeg, docx]) {
            switch $0 {
            case .success(let file): workflow.attach(file)
            case .failure(let error): workflow.error = error.localizedDescription
            }
        }
        .onReceive(chat.previewRequests) { item in select(item.id,item.iteration) }
        .onAppear { if provider == .chatgpt { chat.checkChatGPT() } }
        .onChange(of: provider) { _, value in if value == .chatgpt { chat.checkChatGPT() } }
    }

    private var opening:some View {
        VStack(spacing:18) {
            Spacer(minLength:8)
            Image(systemName:"bubble.left.and.text.bubble.right")
                .font(.system(size:32,weight:.medium)).foregroundStyle(OutpacePalette.teal)
            Text("What do you want to build?").font(.system(size:29,weight:.semibold))
            Text("Start with one message. Environment keeps track of your goals and constraints as we go.")
                .font(.body).foregroundStyle(.secondary).multilineTextAlignment(.center)
            VStack(spacing:0) {
                header
                Divider()
                if let error=chat.error {Text(error).foregroundStyle(.orange).textSelection(.enabled).padding(8)}
                composer
            }.background(Color.white.opacity(0.045),in:RoundedRectangle(cornerRadius:16))
                .overlay(RoundedRectangle(cornerRadius:16).stroke(OutpacePalette.teal.opacity(0.32)))
            HStack(spacing:22) {
                Button("Rank goals",systemImage:"target") {goalArea = .goals}
                if let startMarkup {Button("Sketch",systemImage:"pencil.tip",action:startMarkup)}
                if let inspectSTEP {Button("Inspect STEP openings…",systemImage:"cube",action:inspectSTEP)}
            }.buttonStyle(.link).controlSize(.regular).disabled(workflow.busy)
            Spacer(minLength:16)
        }.frame(maxWidth:630).padding(28)
            .frame(maxWidth:.infinity,maxHeight:.infinity)
            .background(OutpacePalette.surface).accessibilityIdentifier("new-design-chat")
    }

    private var conversation:some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            if let tools {
                if tools.versions.count > 1 { ChatWorkspaceBar(tools: tools, visible: visibleRun) }
                topicControls(tools)
            }
            Divider()
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: 11) {
                        if placementMode && thread.isEmpty && !chat.running && chat.error == nil {
                            Text("Ask about this STEP file or select a part to inspect it. Use Move to preview and check placement changes.")
                                .font(.callout).foregroundStyle(.secondary)
                        }
                        if !placementMode, thread.isEmpty, !guideVisible, !chat.running || !here {
                            Text(filter == .version ? "No messages here for this version. Choose This thread to see all versions." : chat.currentTopic.conversationHint)
                                .font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                        }
                        ForEach(thread) { row in
                            threadRow(row)
                        }
                        if let updates = tools?.updates, !updates.isEmpty {
                            DisclosureGroup("Project updates (\(updates.count))") {
                                ForEach(updates.indices, id: \.self) { i in
                                    Text(updates[i]).frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)
                                }
                            }.font(.callout).foregroundStyle(.secondary).id(chat.topic)
                        }
                        if intake, !reviewingHistory, let studies=chat.history.flowStudies, !studies.isEmpty {
                            GoalStudyCard(studies: studies, base: chat.history.revision, select: select, ask: { text in
                                _ = chat.goalTurn(.compare,text:text,provider:provider,model:selectedModel,viewing:sameProjectSelection ? visibleRun:nil)
                            })
                        }
                        if showDecision, !reviewingHistory, let question = chat.history.questions?.first, chat.intakeTask == nil {
                            if chat.running {
                                Label("Open decision · " + question.prompt, systemImage: "questionmark.circle")
                                    .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                            } else { questionCard(question).id("open-decision") }
                        }
                        if guideVisible, let guide = tools?.guide {
                            guide.id("inline-guide")
                        } else if intake && chat.topic != "environment" && !chat.history.options.isEmpty && !reviewingHistory {
                            if tools == nil {
                                Button("Open Options",systemImage:"square.on.square") {openProjectSection(.concepts)}.buttonStyle(.link)
                            }
                            if let option = chat.history.options.first(where: { $0.id == visibleRun })
                                ?? chat.history.options.first(where: { $0.id == chat.history.applied }) {
                                optionApproval(option)
                            }
                        }
                        if let error = chat.error, here {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack(alignment: .top) {
                                    Image(systemName: "exclamationmark.circle")
                                    Text(error).textSelection(.enabled)
                                }.font(.callout).foregroundStyle(.red)
                                Button("Copy error", systemImage: "document.on.document") {
                                    putOnClipboard(error)
                                }.controlSize(.small)
                            }
                        }
                        Color.clear.frame(height: 1).id("chat-end")
                    }.padding(14)
                }
                .onPreferenceChange(GuideFocus.self) { destination in
                    guard !destination.isEmpty else { return }
                    DispatchQueue.main.async { reader.scrollTo("inline-guide",anchor:.top) }
                }
                .trackChatScroll(followLatest:$followLatest)
                .overlay(alignment:.bottomTrailing) {
                    if !followLatest {
                        Button("Latest",systemImage:"arrow.down") {
                            followLatest = true
                            reader.scrollTo("chat-end",anchor:.bottom)
                        }.controlSize(.small).buttonStyle(.borderedProminent).padding(8)
                    }
                }
                .onAppear {
                    followLatest = true
                    reader.scrollTo("chat-end", anchor: .bottom)
                }
                .onChange(of: visibleRun) { _, _ in
                    if scope == nil && filter == .version { filter = .topic }
                    followLatest = true
                    DispatchQueue.main.async { reader.scrollTo("chat-end",anchor:.bottom) }
                }
                .onChange(of: chat.topic) { _, _ in
                    filter = .topic
                    showGuide = !chat.history.messages.contains { $0.topicID == "make" }
                    followLatest = true
                    DispatchQueue.main.async { reader.scrollTo("chat-end",anchor:.bottom) }
                }
                .onChange(of: filter) { _, _ in reader.scrollTo("chat-end",anchor:.bottom) }
                .onChange(of: tools?.detail != nil) { _, open in
                    if !open && chat.topic == "make" { showGuide = true }
                }
                .onChange(of: guideVisible) { _, open in
                    if open || followLatest { followLatest = true; reader.scrollTo("chat-end",anchor:.bottom) }
                }
                .onChange(of: chat.running) { _, running in
                    guard followLatest, here else {return}
                    if !running && showDecision && chat.history.questions?.first != nil {
                        DispatchQueue.main.async { reader.scrollTo("open-decision", anchor: .center) }
                    } else { reader.scrollTo("chat-end", anchor: .bottom) }
                }
                .onChange(of: chat.history.key) { _, _ in filter = .topic; showGuide = true; followLatest = true; reader.scrollTo("chat-end") }
                .onChange(of: chat.history.messages.last?.text) { _, _ in if followLatest { reader.scrollTo("chat-end",anchor:.bottom) } }
                .onChange(of: activity.count) { _, _ in if followLatest { reader.scrollTo("chat-end",anchor:.bottom) } }
                .onChange(of: chat.history.options.count) { _, _ in if followLatest { reader.scrollTo("chat-end",anchor:.bottom) } }
                .onChange(of: chat.error) { _, _ in if followLatest { reader.scrollTo("chat-end",anchor:.bottom) } }
                .onChange(of: chat.history.questionAnswers?[0]?.choice) { _, choice in
                    if choice == .custom { reader.scrollTo("open-decision", anchor: .center) }
                }
                .onChange(of: chat.history.questionText) { _, _ in if followLatest { reader.scrollTo("chat-end",anchor:.bottom) } }
            }
            if intake,!placementMode,!reviewingHistory,!chat.noSelection,workflow.key == chat.history.key,
               tools?.guide == nil, !compact || chat.history.options.isEmpty {
                ChatGuide(chat:chat,agent:provider == .codex && chat.history.mode == .agent,doc:workflow.document,visibleRun:visibleRun,inDesign:inDesign,
                          enabled:!queueing && !workflow.busy && chat.draft.isEmpty && canStartTurn,
                          advance:advance,open:openProjectSection,view:select)
            }
            if !chat.history.queue.isEmpty { ChatQueueBar(chat: chat) }
            if !here, chat.running || chat.error != nil, let tools {
                let source = WorkspacePanel.topic(chat.turnTopic)
                Button((chat.running ? "Working in " : "Check ") + source.threadTitle, systemImage: "arrow.up.left") { tools.openTopic(source) }
                    .buttonStyle(.link).padding(.horizontal,12).padding(.vertical,6)
            } else if here, let run = chat.progress.activity, !chat.noSelection, !reviewingHistory {
                ChatActivityView(activity: run, live: chat.running, stopping: chat.status == "Stopping")
                    .id(run.started)
            } else if chat.running {
                ChatProgress(status: chat.status ?? "Working", progress: chat.progress)
            }
            Divider()
            composer
        }
    }

    @ViewBuilder
    private func threadRow(_ row: ChatEntry) -> some View {
        switch row {
        case .local(let message):
            if fullThread {
                let source = WorkspacePanel.topic(message.topicID)
                Button(source.threadTitle, systemImage: source.icon) { filter = .topic; tools?.openTopic(source) }
                    .font(.caption).buttonStyle(.link)
            }
            if let tag = versionTag(message.cadRun), fullThread || message.role == "user" || message.visual != nil || message.manufacturing != nil {
                Text(tag).font(.caption.bold()).foregroundStyle(OutpacePalette.teal)
            }
            if let step = message.iteration {
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text("Checkpoint · "+step.label).font(.callout.weight(.semibold))
                        Spacer()
                        Button("View") { chat.viewChatPreview(step.id) }.controlSize(.small)
                            .disabled(visibleRun == step.id)
                    }
                    DisclosureGroup("Details") {
                        Text(step.text).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                    }.font(.caption)
                }.padding(9).background(.quaternary, in: RoundedRectangle(cornerRadius: 9))
            } else if let files=message.manufacturing {
                ManufacturingFiles(receipt:files)
            } else if let html=message.visual {
                InteractiveDrawing(title: message.text, html: html, id: message.id)
            } else if message.role == "user",message.text==CADChatHistory.previousGoalCommand,
                      message.id==chat.history.messages.first?.id,chat.history.goalBrief != nil {
                ChatBubble(author:"Outpace · From the goals form",text:"Compare design options using the saved goals.")
            } else if message.role == "user" {
                if let handle = message.sketch, let url = chat.sketchImage(handle) {
                    SketchAttachment(url: url)
                }
                ChatBubble(author: "You", text: message.text, mine: true,
                           reuse: chat.draft.isEmpty ? { chat.draft = message.text } : nil)
            } else {
                ChatBubble(author: message.author, text: message.text, update: message.isUpdate)
            }
        case .activity(let event):
            VStack(alignment: .leading, spacing: 4) {
                ChatBubble(author: event.kind == "request" ? "External request" : "Outpace agent",
                           text: event.text)
                if event.run != nil || event.destination != nil {
                    Button(event.destination?.rawValue ?? "View result") {
                        if let run = event.run { select(run, nil) }
                        if let destination = event.destination { openProjectSection(destination) }
                    }.buttonStyle(.link)
                }
            }
        }
    }

    private var sameProjectSelection: Bool {
        !reviewingHistory && active?.projectID == chat.history.project && active?.branch == chat.history.key.branch
    }

    @ViewBuilder private func topicControls(_ tools: ChatWorkspace) -> some View {
        HStack(spacing: 8) {
            Button(tools.detail == nil ? chat.currentTopic.toolTitle : "Hide tools",
                   systemImage: tools.detail == nil ? "slider.horizontal.2.square" : "chevron.up",
                   action: tools.toggleDetail)
                .accessibilityIdentifier("thread-tools")
            if tools.guide != nil {
                Button(guideVisible ? "Hide guide" : "Build guide", systemImage:"hammer") { showGuide.toggle() }
                    .accessibilityIdentifier("chat-make")
            }
            Spacer(minLength: 0)
            Menu {
                Button("This thread") { filter = .topic }
                if let tag = versionTag(scope) { Button("This thread · " + tag) { filter = .version } }
                Button("All messages") { filter = .project }
            } label: {
                Text(fullThread ? "All messages" : filter == .version ? (versionTag(scope) ?? "This thread") : "This thread")
            }.fixedSize().accessibilityIdentifier("thread-filter")
        }.controlSize(.small).padding(.horizontal,10).padding(.bottom,7)
        if let detail = tools.detail {
            Divider()
            detail.frame(minHeight: 120, idealHeight: 235, maxHeight: 285)
                .background(OutpacePalette.surface).id(chat.topic)
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text(placementMode ? "STEP Chat" : firstMessage ? "CAD Chat" : chat.currentTopic.threadTitle)
                    .font(.headline).lineLimit(1).minimumScaleFactor(0.85)
                Spacer()
                if compact {
                    Button { settings.toggle() } label: {
                        Label(settings ? "Hide settings" : "Chat settings",systemImage:"slider.horizontal.3")
                            .labelStyle(.iconOnly)
                    }.help("Model, mode and goals")
                }
                if provider == .codex {
                    Picker("ChatGPT via Codex", selection: $codexModel) {
                        Text("Astra 6.3 · extra high").tag("")
                        Text("Terra · low").tag("gpt-6.1-terra")
                        Text("Luna · low").tag("gpt-6-luna")
                        Text("Sol · low").tag("gpt-6.2-sol")
                    }.labelsHidden().fixedSize().controlSize(.small)
                    .help("ChatGPT via Codex. Changes apply to the next message.")
                } else { Text(provider.title).font(.caption).foregroundStyle(.secondary) }
                Menu {
                    Button("Copy chat") { putOnClipboard(transcript) }.disabled(transcript.isEmpty)
                    if !fullThread && !placementMode {
                        Button("Copy all project messages") { putOnClipboard(chat.history.transcript) }
                            .disabled(chat.history.messages.isEmpty)
                    }
                    Button("Select chat text…") { showTranscript = true }.disabled(transcript.isEmpty)
                    if chat.history.traceID != nil { Button("Show trace") { chat.showTrace() } }
                    if CADChatProvider.available.count > 1 {
                        Picker("Engine", selection: providerSelection) {
                            ForEach(CADChatProvider.available) { option in
                                Text(option.title).tag(option)
                            }
                        }.disabled(chat.running)
                    }
                } label: {
                    Label("Chat actions", systemImage: "ellipsis.circle").labelStyle(.iconOnly)
                }.menuStyle(.borderlessButton).fixedSize()
            }
            if !placementMode && (!compact || settings || chat.history.proposedGoals != nil) {
                if provider == .codex {
                    AgentControls(chat:chat)
                }
                if !firstMessage {
                    HStack {
                        Button {goalArea = .goals} label:{
                            Label(chat.history.proposedGoals == nil ? "Edit goals" : "Review proposed goals",systemImage:"target")
                        }.buttonStyle(.link)
                        Spacer()
                        Button {goalArea = .pages} label:{Image(systemName:"pencil.tip")}.help("Mark up a drawing or page")
                        Button {goalArea = .test} label:{Image(systemName:"checkmark.shield")}.help("Run a test")
                        Button {goalArea = .output} label:{Image(systemName:"shippingbox")}.help("Design handoff")
                    }.controlSize(.small).disabled(reviewingHistory)
                }
                if let plan=chat.history.goalBrief {
                    Text(plan.mission).font(.caption.weight(.medium)).lineLimit(2)
                    Text("1 · "+(plan.objectives.first?.outcome ?? "")+"  ·  "+String(plan.objectives.count)+" goals").font(.caption).lineLimit(1).foregroundStyle(.secondary)
                }
            }
            if provider == .chatgpt { planSettings }
            if !reviewingHistory, let active, let project = active.editableProject, let revision = active.revision,
               !sameProjectSelection || chat.history.revision != revision {
                Button("Use this revision in chat") {
                    chat.attach(project: project, revision: revision, branch: active.branch,
                                selected: part, title: active.title, topology: edge)
                }.buttonStyle(.link).disabled(chat.running)
            }
        }.padding(12)
    }
    private var planSettings: some View {
        VStack(alignment: .leading, spacing: 6) {
            if chat.planAccount?.connected == true {
                Label(chat.planAccount?.email ?? "ChatGPT plan connected", systemImage: "person.crop.circle")
                    .lineLimit(1)
                if let models = chat.planAccount?.models, !models.isEmpty {
                    Picker("Plan model", selection: $chat.planModel) {
                        ForEach(models) { model in Text(model.title).tag(model.id) }
                    }.controlSize(.small).disabled(chat.running)
                } else if !chat.running {
                    Text("No plan models available.").foregroundStyle(.secondary)
                }
            }
            HStack {
                if chat.planAccount?.connected != true {
                    Button("Continue with ChatGPT") { chat.connectChatGPT() }
                } else {
                    Button("Refresh models") { chat.checkChatGPT() }
                }
                if chat.planAccount?.has_session == true {
                    Button("Sign out") { chat.disconnectChatGPT() }
                }
            }.controlSize(.small).disabled(chat.running)
            if let usage = URL(string: "https://chatgpt.com/settings/usage") {
                Link("ChatGPT plan usage", destination: usage)
            }
        }.font(.caption)
    }

    private func questionCard(_ question: CADDesignQuestion) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Open decision").font(.caption.weight(.medium)).foregroundStyle(.secondary)
            DesignQuestionCard(question: question, answer: Binding(
                get: { chat.history.questionAnswers?[0] ?? CADQuestionAnswer() },
                set: { chat.setQuestionAnswer($0, at: 0) }
            ), choose: {
                if canStartTurn { chat.submitDesignAnswers(provider: provider, model: selectedModel) }
            })
            if chat.history.questionAnswers?[0]?.choice == .custom {
                Button("Send answer", systemImage: "arrow.up") {
                    chat.submitDesignAnswers(provider: provider, model: selectedModel)
                }
                .buttonStyle(.borderedProminent)
                .disabled(!canStartTurn || chat.history.designAnswers == nil)
            }
        }
        .controlSize(.small)
        .disabled(chat.running)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
    }
    private func optionApproval(_ option: CADChatOption) -> some View {
        let restoring = option.kind == "restore"
        let stale = !restoring && (option.ranked_goals != chat.history.goalBrief || option.brief_version.map { $0 != workflow.document.brief_version } == true)
        return VStack(alignment: .leading, spacing: 6) {
            Text(option.label).font(.callout.weight(.semibold))
            if option.id == visibleRun, let review=option.geometry_review,!review.flags.isEmpty {
                Button("Review "+String(review.flags.count)+" flagged openings or walls",systemImage:"exclamationmark.triangle"){goalArea = .inspection}
                    .buttonStyle(.link).foregroundStyle(.orange)
            }
            if let review = engineering.review, review.run == option.id, review.baseline != nil {
                Button("Compare before and after", systemImage: "rectangle.split.2x1") {
                    openProjectSection(.cad)
                    Task { await engineering.load(review.run, compare: true) }
                }.buttonStyle(.link)
            }
            if chat.history.applied == option.id {
                if chat.history.needsExport == true {
                    Button("Retry export") { chat.apply(option) }.disabled(chat.running)
                } else {
                    Label("Applied", systemImage: "checkmark.circle").font(.caption)
                }
            } else {
                if stale {
                    Text("This option uses an earlier brief.").font(.caption).foregroundStyle(.orange)
                    Button("Recheck option",systemImage:"arrow.clockwise") {
                        _ = chat.goalTurn(.revise,text:"Recheck option " + option.label + " against the current brief. Stage a fresh preview for review.",
                                          provider:provider,model:selectedModel,viewing:option.id)
                    }.disabled(!canStartTurn || queueing || workflow.busy || reviewingHistory)
                } else if restoring {
                    Text("Create a new CAD revision from this earlier design.").font(.caption)
                        .foregroundStyle(.secondary)
                }
                if !option.canApply {
                    Button("Review open checks", systemImage: "checkmark.shield") {
                        openProjectSection(.cad)
                    }.buttonStyle(.link)
                } else if !restoring && chat.history.questions?.isEmpty == false {
                    Text("Answer the open question to apply this option.").font(.caption)
                } else {
                    Button(restoring ? "Apply restore" : "Apply this option") { chat.apply(option) }
                        .disabled(chat.running || stale || chat.history.applied != nil)
                }
            }
        }.padding(9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 8) {
            if chat.history.sketch != nil {
                HStack {
                    Label("Sketch attached to follow-ups", systemImage: "pencil.and.outline")
                    Spacer()
                    Button("Detach") { chat.detachSketch() }.disabled(queueing)
                }.font(.caption).controlSize(.small)
            }
            if reviewingHistory {
                HStack {
                    Label("View only", systemImage:"clock").font(.caption).foregroundStyle(.secondary)
                    if let tools {
                        Button("Return to current",action:tools.returnToCurrent)
                            .controlSize(.small).disabled(!tools.canSwitch)
                    }
                }
            }
            if placementMode || sameProjectSelection, let selected = edgeTitle ?? part {
                Label("Selected for chat · " + selected, systemImage: "scope")
                    .font(.caption).lineLimit(1).foregroundStyle(Color.accentColor)
            }
            if let error = workflow.error {
                Text(error).font(.caption).foregroundStyle(.red)
            }
            if workflow.busy {
                ProgressView("Adding reference…").controlSize(.small)
            } else if !workflow.document.attachments.isEmpty {
                Button(workflow.document.attachments.map(\.filename).joined(separator: " · "), systemImage: "doc") {
                    openProjectSection(.brief)
                }.buttonStyle(.link).controlSize(.small).lineLimit(1).truncationMode(.middle)
            }
            Text(chat.draft.utf8.count > 4000 ? "Message too long. Limit 4,000 UTF-8 bytes." : queueing ? "Queued messages use the next available design and share context with OpenAI." : "Send shares relevant chat, references and CAD context with OpenAI.")
                .font(.caption).foregroundStyle(.secondary)
            CADPromptInput(text: $chat.draft, submit: send, focusOnOpen:firstMessage || wide)
                .id(chat.topic)
                .frame(height: firstMessage || chat.draft.contains("\n") || chat.draft.count>140 ? 108:64)
                .background(.background, in: RoundedRectangle(cornerRadius: 6))
                .overlay(alignment: .topLeading) {
                    if chat.draft.isEmpty {
                        Text(firstMessage ? "Describe your idea, ask a question or attach a reference…" : queueing ? "Add a follow-up…" : placementMode ? "Ask about this STEP or selection…" : "Message " + chat.currentTopic.threadTitle + "…")
                            .foregroundStyle(.tertiary).padding(.horizontal, 7).padding(.top, 5)
                            .allowsHitTesting(false)
                    }
                }
                .overlay { RoundedRectangle(cornerRadius: 6).strokeBorder(.quaternary) }
            HStack {
                if !placementMode {
                    Menu {
                        Button("Attach document or image…") { pickingReference = true }
                        if let openAssembly {
                            Button("Open CAD as separate file…", action: openAssembly)
                        }
                        Button("Paste picture") { workflow.pastePicture() }
                    } label: {
                        Label("Add a Chat reference", systemImage: "paperclip").labelStyle(.iconOnly)
                    }.fixedSize().disabled(chat.running || workflow.busy)
                }
                Spacer()
                if chat.canStop {
                    Button("Stop", systemImage: "stop.fill") { chat.stop() }
                }
                Button(queueing ? "Queue" : "Send", systemImage: queueing ? "text.badge.plus" : "arrow.up", action: send)
                    .keyboardShortcut(.return, modifiers: .command)
                    .buttonStyle(.borderedProminent)
                    .disabled(!canSend)
            }.controlSize(.small)
        }.padding(12)
    }
}


private struct DesignQuestionCard: View {
    let question: CADDesignQuestion
    @Binding var answer: CADQuestionAnswer
    let choose: () -> Void
    @FocusState private var customFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(question.prompt)
                .font(.callout.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
            choice(.suggested, question.suggestion, recommended: true)
            if let alternative = question.alternative { choice(.alternative, alternative) }
            HStack(alignment: .top, spacing: 7) {
                selectionIcon(answer.choice == .custom).padding(.top, 3)
                TextField("Type your own answer", text: Binding(
                    get: { answer.custom },
                    set: { answer = CADQuestionAnswer(choice: .custom, custom: $0) }
                ), axis: .vertical)
                .lineLimit(2...6)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("Your answer for " + question.prompt)
                .focused($customFocused)
            }
            .padding(7)
            .background(answer.choice == .custom ? Color.accentColor.opacity(0.15) : .clear,
                        in: RoundedRectangle(cornerRadius: 5))
        }
        .onChange(of: customFocused) { _, focused in
            if focused { answer.choice = .custom }
        }
    }

    private func selectionIcon(_ selected: Bool) -> some View {
        Image(systemName: selected ? "largecircle.fill.circle" : "circle")
            .foregroundStyle(selected ? Color.accentColor : Color.secondary)
            .accessibilityHidden(true)
    }

    private func choice(_ value: CADQuestionAnswer.Choice, _ text: String, recommended: Bool = false) -> some View {
        let selected = answer.choice == value
        return Button {
            customFocused = false
            answer.choice = value
            choose()
        } label: {
            HStack(alignment: .top, spacing: 7) {
                selectionIcon(selected)
                VStack(alignment: .leading, spacing: 2) {
                    if recommended {
                        Text("Recommended").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                    }
                    Text(text).font(.callout).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .padding(7)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(selected ? Color.accentColor.opacity(0.15) : .clear,
                        in: RoundedRectangle(cornerRadius: 5))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

private struct SelectableTranscript: NSViewRepresentable {
    let text: String

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        guard let view = scroll.documentView as? NSTextView else { return scroll }
        view.isEditable = false
        view.isSelectable = true
        view.isRichText = false
        view.textContainerInset = NSSize(width: 8, height: 8)
        view.font = .systemFont(ofSize: NSFont.systemFontSize)
        view.setAccessibilityLabel("Chat transcript text")
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        guard let view = scroll.documentView as? NSTextView, view.string != text else { return }
        let selection = view.selectedRange()
        view.string = text
        if NSMaxRange(selection) <= (text as NSString).length { view.setSelectedRange(selection) }
    }
}

struct OptionThumbnail: View {
    let item: ReviewItem
    @State private var image: NSImage?

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 6).fill(Color(red: 0.092, green: 0.136, blue: 0.17))
            if let image { Image(nsImage: image).resizable().scaledToFit() }
            else { Image(systemName: "cube").foregroundStyle(.secondary) }
        }.frame(height: 106).clipShape(RoundedRectangle(cornerRadius: 6))
        .task(id: item.id) {
            let imageData = await Task.detached(priority: .utility) { () -> Data? in
                guard let data = try? item.checkedViewer(),
                      let model = try? ReviewScene(data: data) else { return nil }
                model.setAssemblyColors(nil, muted:true)
                let renderer = SCNRenderer(device: MTLCreateSystemDefaultDevice(), options: nil)
                renderer.scene = model.scene
                renderer.pointOfView = model.camera
                model.scene.background.contents = NSColor(srgbRed: 0.092, green: 0.136, blue: 0.17, alpha: 1)
                return renderer.snapshot(atTime: 0, with: CGSize(width: 436, height: 212),
                                         antialiasingMode: .multisampling2X).tiffRepresentation
            }.value
            if let imageData, !Task.isCancelled { image = NSImage(data: imageData) }
        }
    }
}


private final class CADPromptTextView: NSTextView {
    var submit: (() -> Void)?

    override func didChangeText() {
        super.didChangeText()
        revealCaret()
    }

    func revealCaret() {
        if let textContainer { layoutManager?.ensureLayout(for: textContainer) }
        scrollRangeToVisible(selectedRange())
    }

    override func keyDown(with event: NSEvent) {
        guard (event.keyCode == 36 || event.keyCode == 76), !hasMarkedText() else {
            super.keyDown(with: event)
            return
        }
        if event.modifierFlags.contains(.shift) {
            insertNewline(nil)
        } else {
            submit?()
        }
    }
}

private struct CADPromptInput: NSViewRepresentable {
    @Binding var text: String
    let submit: () -> Void
    var focusOnOpen=false

    final class Coordinator: NSObject, NSTextViewDelegate {
        var text: Binding<String>

        init(text: Binding<String>) { self.text = text }

        func textDidChange(_ notification: Notification) {
            if let view = notification.object as? NSTextView { text.wrappedValue = view.string }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(text: $text) }

    func makeNSView(context: Context) -> NSScrollView {
        let unbounded = CGFloat.greatestFiniteMagnitude
        let container = NSTextContainer(size: NSSize(width: 1, height: unbounded))
        container.widthTracksTextView = true
        container.heightTracksTextView = false
        let layout = NSLayoutManager()
        layout.addTextContainer(container)
        let store = NSTextStorage()
        store.addLayoutManager(layout)
        let field = CADPromptTextView(frame: NSRect(x: 0, y: 0, width: 1, height: 60), textContainer: container)
        field.delegate = context.coordinator
        field.isRichText = false
        field.allowsUndo = true
        field.drawsBackground = false
        field.font = .systemFont(ofSize: NSFont.systemFontSize)
        field.textContainerInset = NSSize(width: 2, height: 5)
        field.minSize = .zero
        field.maxSize = NSSize(width: unbounded, height: unbounded)
        field.isVerticallyResizable = true
        field.isHorizontallyResizable = false
        field.autoresizingMask = [.width]
        field.setAccessibilityLabel("Describe a part or a change")
        field.setAccessibilityIdentifier("cad-chat-input")
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.drawsBackground = false
        scroll.documentView = field
        if focusOnOpen {
            DispatchQueue.main.async { [weak field] in
                guard let field,let window=field.window,!field.isHiddenOrHasHiddenAncestor else {return}
                window.makeFirstResponder(field)
            }
        }
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.text = $text
        guard let field = scroll.documentView as? CADPromptTextView else { return }
        field.submit = submit
        if field.string != text {
            field.string = text
            field.setSelectedRange(NSRange(location: (text as NSString).length, length: 0))
            field.revealCaret()
        }
    }
}
