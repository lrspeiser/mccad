import AppKit
import SwiftUI
import Metal
import SceneKit

struct CADChatPane: View {
    @ObservedObject var chat: CADChatState
    let active: ReviewItem?
    let part: String?
    let edge: CADTopologyReference?
    let edgeTitle: String?
    let items: [ReviewItem]
    let visibleRun: String?
    let select: (String, CADIteration?) -> Void
    let openProjectSection: (WorkflowTab) -> Void
    let activity: [WorkflowActivityRow]
    @AppStorage("cadChatProvider") private var storedProvider: CADChatProvider = .codex
    private var provider: CADChatProvider {
        CADChatProvider.available.contains(storedProvider) ? storedProvider : .codex
    }

    private var providerSelection: Binding<CADChatProvider> {
        Binding(get: { provider }, set: { storedProvider = $0 })
    }
    @State private var showTranscript = false

    private var transcript: String {
        let text = chat.history.transcript
        guard let error = chat.error else { return text }
        return text + (text.isEmpty ? "" : "\n\n") + "Error\n" + error
    }

    private var selectedModel: String { chat.planModel }

    private var canStartTurn: Bool {
        !chat.running && (provider != .chatgpt ||
            (chat.planAccount?.connected == true &&
             chat.planAccount?.models.contains(where: { $0.id == selectedModel }) == true))
    }

    private var canSend: Bool {
        canStartTurn && !chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func send() {
        guard canSend else { return }
        chat.send(provider: provider, model: selectedModel, viewing: visibleRun,
                  selected: sameProjectSelection ? part : nil,
                  edge: sameProjectSelection ? edge : nil)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: 11) {
                        if activity.isEmpty && chat.history.messages.isEmpty && chat.history.options.isEmpty &&
                           !chat.running && chat.error == nil {
                            Text("Describe a part or a change and review the model’s CAD options here.")
                                .font(.callout).foregroundStyle(.secondary)
                        }
                        ForEach(chat.history.messages) { message in
                            VStack(alignment: .leading, spacing: 4) {
                                if let step = message.iteration {
                                    HStack {
                                        Text(step.label).font(.callout.weight(.semibold))
                                        Spacer()
                                        Button("View") { select(step.id, step) }.controlSize(.small)
                                            .disabled(visibleRun == step.id)
                                    }
                                    Text(step.text).font(.caption).foregroundStyle(.secondary)
                                        .textSelection(.enabled)
                                } else {
                                    Text(message.role == "user" ? "You" : "McCAD")
                                        .font(.caption.bold()).foregroundStyle(.secondary)
                                    Text(message.text).font(.callout).textSelection(.enabled)
                                }
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        }
                        ForEach(activity) { event in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(event.kind == "request" ? "External request" : "McCAD agent")
                                    .font(.caption.bold()).foregroundStyle(.secondary)
                                Text(event.text).font(.callout)
                                if event.run != nil || event.destination != nil {
                                    Button(event.destination?.rawValue ?? "View result") {
                                        if let run = event.run { select(run, nil) }
                                        if let destination = event.destination { openProjectSection(destination) }
                                    }.buttonStyle(.link)
                                }
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        }
                        if let question = chat.history.questions?.first { questionCard(question) }
                        if !chat.history.options.isEmpty {
                            HStack {
                                Text("Design options").font(.headline)
                                Spacer()
                                Button("Parts & cost") { openProjectSection(.parts) }.buttonStyle(.link)
                            }
                            ScrollView(.horizontal) {
                                LazyHStack(alignment: .top, spacing: 10) {
                                    ForEach(chat.history.options) { option($0) }
                                }.padding(.vertical, 2)
                            }
                        }
                        if let error = chat.error {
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
                .onChange(of: chat.history.key) { _, _ in reader.scrollTo("chat-end") }
                .onChange(of: chat.history.messages.last?.text) { _, _ in reader.scrollTo("chat-end") }
                .onChange(of: activity.count) { _, _ in reader.scrollTo("chat-end") }
                .onChange(of: chat.history.options.count) { _, _ in reader.scrollTo("chat-end") }
                .onChange(of: chat.error) { _, _ in reader.scrollTo("chat-end") }
                .onChange(of: chat.history.questionText) { _, _ in reader.scrollTo("chat-end") }
            }
            Divider()
            composer
        }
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
        .onAppear { if provider == .chatgpt { chat.checkChatGPT() } }
        .onChange(of: provider) { _, value in if value == .chatgpt { chat.checkChatGPT() } }
    }

    private var sameProjectSelection: Bool {
        active?.projectID == chat.history.project && active?.branch == chat.history.key.branch
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("CAD Chat").font(.headline)
                Spacer()
                Text(provider.title).font(.caption).foregroundStyle(.secondary)
                Menu {
                    Button("Copy chat") { putOnClipboard(transcript) }.disabled(transcript.isEmpty)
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
            if provider == .chatgpt { planSettings }
            if let active, let project = active.editableProject, let revision = active.revision,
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
    private func option(_ option: CADChatOption) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            if let item = items.first(where: { $0.id == option.id }) {
                Button { select(option.id, nil) } label: { OptionThumbnail(item: item) }
                    .buttonStyle(.plain).accessibilityLabel("View " + option.label)
            }
            Text(option.label).font(.callout.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
            HStack {
                Text((option.kind == "electromechanical" ? "CAD mass " : "") + option.mass_g.formatted(.number.precision(.fractionLength(1))) + " g")
                    .font(.caption).monospacedDigit().foregroundStyle(.secondary)
                if let first = chat.history.options.first, first.id != option.id {
                    let difference = option.mass_g - first.mass_g
                    Text((difference >= 0 ? "+" : "") + difference.formatted(.number.precision(.fractionLength(1))) + " g vs first")
                        .font(.caption2).foregroundStyle(.secondary)
                }
            }
            if let review = option.brief_checks {
                briefReview(review)
            } else if option.review_mode == nil && chat.history.applied != option.id {
                Text("Generate a new preview to check requirements.")
                    .font(.caption)
                    .foregroundStyle(.orange)
            }
            if let tradeoffs = option.tradeoffs {
                ForEach(tradeoffs.pros.indices, id: \.self) { index in
                    Label(tradeoffs.pros[index], systemImage: "plus.circle").font(.caption)
                }
                ForEach(tradeoffs.cons.indices, id: \.self) { index in
                    Label(tradeoffs.cons[index], systemImage: "minus.circle").font(.caption)
                }
            }
            HStack {
                Button(visibleRun == option.id ? "Viewing" : "View") { select(option.id, nil) }
                    .disabled(visibleRun == option.id)
                Spacer()
                if chat.history.applied == option.id {
                    if chat.history.needsExport == true {
                        Button("Retry export") { chat.apply(option) }.disabled(chat.running)
                    } else {
                        Label("Applied", systemImage: "checkmark.circle").font(.caption)
                    }
                } else {
                    Button("Apply") { chat.apply(option) }
                        .disabled(chat.running || !option.canApply || chat.history.applied != nil
                              || chat.history.questions?.isEmpty == false)
                }
            }.controlSize(.small)
            if !option.issues.isEmpty {
                Text("\(option.issues.count) fit issues").font(.caption).foregroundStyle(.orange)
            }
        }
        .padding(10).frame(width: 238, alignment: .topLeading)
        .background(visibleRun == option.id ? Color.accentColor.opacity(0.16) : Color.secondary.opacity(0.08),
                    in: RoundedRectangle(cornerRadius: 7))
    }

    private func briefReview(_ review: CADChatOption.BriefReview) -> some View {
        let passed = review.status == "passed"
        let failed = review.status == "failed"
        let title = passed ? "Requirements passed" : failed ? "Requirements failed" : "Verification pending"
        return DisclosureGroup {
            ForEach(review.checks.indices, id: \.self) { index in
                let check = review.checks[index]
                let status = check.status == "passed" ? "Passed" : check.status == "failed" ? "Failed" : "Unverified"
                VStack(alignment: .leading, spacing: 2) {
                    Text(check.label + " · " + status).font(.caption.weight(.semibold))
                    Text(check.detail).font(.caption).foregroundStyle(.secondary)
                }
                .padding(.vertical, 3)
                .textSelection(.enabled)
            }
        } label: {
            Label(title, systemImage: passed ? "checkmark.circle" : failed ? "xmark.circle" : "clock")
                .font(.caption.weight(.semibold))
                .foregroundStyle(passed ? Color.green : Color.orange)
        }
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 8) {
            if sameProjectSelection, let selected = edgeTitle ?? part {
                Label("Selected for chat · " + selected, systemImage: "scope")
                    .font(.caption).lineLimit(1).foregroundStyle(Color.accentColor)
            }
            if let status = chat.status {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text(status).font(.caption)
                }
            }
            Text("Send uses your ChatGPT plan and shares recent chat and scoped CAD tool results with OpenAI.")
                .font(.caption).foregroundStyle(.secondary)
            CADPromptInput(text: $chat.draft, submit: send)
                .frame(height: 60)
                .background(.background, in: RoundedRectangle(cornerRadius: 6))
                .overlay(alignment: .topLeading) {
                    if chat.draft.isEmpty {
                        Text("Describe a part or a change")
                            .foregroundStyle(.tertiary).padding(.horizontal, 7).padding(.top, 5)
                            .allowsHitTesting(false)
                    }
                }
                .overlay { RoundedRectangle(cornerRadius: 6).strokeBorder(.quaternary) }
            HStack {
                Spacer()
                if chat.canStop {
                    Button("Stop", systemImage: "stop.fill") { chat.stop() }
                }
                Button("Send", systemImage: "arrow.up", action: send)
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
                .lineLimit(1...4)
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

private struct OptionThumbnail: View {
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
