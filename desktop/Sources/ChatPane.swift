import SwiftUI

struct CADChatPane: View {
    @ObservedObject var chat: CADChatState
    let active: ReviewItem?
    let part: String?
    let select: (String) -> Void
    @AppStorage("cadChatProvider") private var storedProvider: CADChatProvider = .demo
    private var provider: CADChatProvider {
        CADChatProvider.available.contains(storedProvider) ? storedProvider : .demo
    }

    private var providerSelection: Binding<CADChatProvider> {
        Binding(get: { provider }, set: { storedProvider = $0 })
    }
    @AppStorage("cadChatOllamaModel") private var model = "qwen3:8b"
    @FocusState private var drafting: Bool
    private let example = "Design an 80 x 45 x 8 mm aluminum plate with a 6 mm through hole"

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: 11) {
                        if chat.history.messages.isEmpty && chat.history.options.isEmpty &&
                           !chat.running && chat.error == nil {
                            Text(provider == .demo
                                 ? "Design a rectangular plate with a centered hole. Compare two thicknesses in the viewer."
                                 : "Describe a part or an edit. Review the model’s CAD options in the viewer.")
                                .font(.callout).foregroundStyle(.secondary)
                            Button("Use a sample brief") {
                                chat.draft = provider == .demo ? example :
                                    "Compare 8 mm and 10 mm aluminum plates with an 80 mm × 45 mm outline and a centered 6 mm through hole."
                                drafting = true
                            }.buttonStyle(.link)
                        }
                        ForEach(chat.history.messages) { message in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(message.role == "user" ? "You" : "McCAD")
                                    .font(.caption.bold()).foregroundStyle(.secondary)
                                Text(message.text).font(.callout).textSelection(.enabled)
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        }
                        ForEach(chat.history.options) { option($0) }
                        if let error = chat.error {
                            Label(error, systemImage: "exclamationmark.circle")
                                .font(.callout).foregroundStyle(.red)
                        }
                        Color.clear.frame(height: 1).id("chat-end")
                    }.padding(14)
                }
                .onChange(of: chat.history.messages.last?.text) { _, _ in reader.scrollTo("chat-end") }
                .onChange(of: chat.history.options.count) { _, _ in reader.scrollTo("chat-end") }
            }
            Divider()
            composer
        }
        .onAppear { if provider == .chatgpt { chat.checkChatGPT() } }
        .onChange(of: provider) { _, value in if value == .chatgpt { chat.checkChatGPT() } }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text("CAD Chat").font(.headline)
                Spacer()
                Button("New", systemImage: "plus") { chat.newChat() }
                    .controlSize(.small).disabled(chat.running)
            }
            Picker("Engine", selection: providerSelection) {
                ForEach(CADChatProvider.available) { option in
                    Text(option.title).tag(option)
                }
            }.controlSize(.small).disabled(chat.running)
            if provider == .ollama {
                TextField("Installed Ollama model", text: $model)
                    .textFieldStyle(.roundedBorder).font(.caption).disabled(chat.running)
            }
            if provider == .chatgpt { planSettings }
            HStack(spacing: 7) {
                Text(chat.history.branch.map { $0 == "main" ? chat.history.project : chat.history.project + "/" + $0 }
                     ?? chat.history.project).lineLimit(1)
                if let revision = chat.history.revision { Text("· " + revision.prefix(8)) }
                Spacer()
                if let active, let project = active.editableProject, let revision = active.revision,
                   chat.history.project != project || chat.history.revision != revision ||
                   (chat.history.branch ?? "main") != active.branch || chat.history.selection != part {
                    Button("Attach opened design") {
                        chat.attach(project: project, revision: revision, branch: active.branch, selected: part)
                    }
                        .buttonStyle(.link).disabled(chat.running)
                }
            }.font(.caption).foregroundStyle(.secondary)
            if let selection = chat.history.selection {
                Label(selection, systemImage: "scope").lineLimit(1).font(.caption)
            }
        }.padding(14)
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

    private func option(_ option: CADChatOption) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text(option.label).font(.callout.weight(.semibold))
                Spacer()
                Text((option.kind == "electromechanical" ? "CAD mass " : "") + option.mass_g.formatted(.number.precision(.fractionLength(1))) + " g")
                    .font(.caption).monospacedDigit().foregroundStyle(.secondary)
            }
            HStack {
                Button("View") { select(option.id) }
                Spacer()
                if chat.history.applied == option.id {
                    if chat.history.needsExport == true {
                        Button("Retry export") { chat.apply(option) }.disabled(chat.running)
                    } else {
                        Label("Applied", systemImage: "checkmark.circle").font(.caption)
                    }
                } else {
                    Button("Apply") { chat.apply(option) }
                        .disabled(chat.running || !option.ready || chat.history.applied != nil)
                }
            }.controlSize(.small)
            if !option.issues.isEmpty {
                Text("\(option.issues.count) fit issues").font(.caption).foregroundStyle(.orange)
            }
        }
        .padding(10)
        .background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let status = chat.status {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text(status).font(.caption)
                }
            }
            if provider == .chatgpt {
                Text("Send shares recent chat and CAD tool results from the attached project with OpenAI.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            TextField("Describe a part or a change", text: $chat.draft, axis: .vertical)
                .textFieldStyle(.roundedBorder).lineLimit(2...5).focused($drafting)
                .accessibilityIdentifier("cad-chat-input")
            HStack {
                Spacer()
                if chat.canStop {
                    Button("Stop", systemImage: "stop.fill") { chat.stop() }
                }
                Button("Send", systemImage: "arrow.up") {
                    chat.send(provider: provider, model: provider == .chatgpt ? chat.planModel : model)
                }
                    .keyboardShortcut(.return, modifiers: .command)
                    .buttonStyle(.borderedProminent)
                    .disabled(chat.running || chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                        (provider == .chatgpt && chat.planAccount?.models.isEmpty != false))
            }.controlSize(.small)
        }.padding(12)
    }
}
