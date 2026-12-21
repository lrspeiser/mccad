import SwiftUI

/// An agent can propose names. Only the user's explicit action creates a thread.
private struct SubsystemQuestion: View {
    let ideas: [SubsystemIdea]
    let titles: Set<String>
    let planning, busy: Bool
    @Binding var name: String
    let cancel: String
    let dismiss, create: () -> Void
    @FocusState private var naming: Bool

    private var trimmed: String { name.trimmingCharacters(in:.whitespacesAndNewlines) }
    private var duplicate: Bool { titles.contains { $0.lowercased() == trimmed.lowercased() } }

    private func choice(_ idea:SubsystemIdea) -> some View {
        Button {
            name = idea.name
            naming = true
        } label: {
            HStack(spacing:6) {
                Image(systemName:"arrow.turn.down.right")
                Text(idea.name).fontWeight(.medium).lineLimit(1)
                Text(idea.purpose).foregroundStyle(.secondary).lineLimit(1)
                Spacer(minLength:0)
            }.padding(5).contentShape(Rectangle())
        }.buttonStyle(.plain).help(idea.name + " — " + idea.purpose)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:6) {
            Text(planning ? "New planning chat" : "New subsystem copy").font(.headline)
            Text(planning ? "Share the brief now, or wait for CAD to make an editable copy." :
                 "Edit a copy of this assembly. Your main design stays unchanged.")
                .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            ForEach(ideas,id:\.name) { idea in choice(idea) }
            TextField(ideas.isEmpty ? "Subsystem name" : "Choose above or type your own name",text:$name)
                .textFieldStyle(.roundedBorder).focused($naming).accessibilityIdentifier("chat-subsystem-name")
            if duplicate || trimmed.count > 75 {
                Text(duplicate ? "That name is already in use." : "Use up to 75 characters.")
                    .foregroundStyle(.orange)
            }
            HStack {
                Button(cancel,action:dismiss).accessibilityIdentifier("chat-subsystem-dismiss")
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                Button(busy ? "Copying CAD…" : planning ? "Start planning chat" : "Create copy",action:create)
                    .buttonStyle(.borderedProminent)
                    .disabled(trimmed.isEmpty || trimmed.count > 75 || duplicate || busy)
                    .accessibilityIdentifier("chat-subsystem-create")
            }
        }.font(.callout).onAppear { if ideas.isEmpty { naming = true } }
    }
}

struct SubsystemPlanningChat: View {
    @ObservedObject var chat: CADChatState
    let create: (String) throws -> Void
    @State private var expanded = false
    @State private var name = ""
    @State private var problem: String?

    var body: some View {
        let titles = Set(chat.projects.filter { $0.link?.parent == chat.history.key }.map(\.title))
        let ideas = chat.history.remainingIdeas(titles)
        if !ideas.isEmpty {
            VStack(alignment:.leading,spacing:6) {
                if !expanded {
                    Button("Plan a subsystem",systemImage:"plus") { expanded = true }
                } else {
                    SubsystemQuestion(ideas:ideas,titles:titles,planning:true,busy:false,name:$name,
                        cancel:"Cancel",dismiss:{ expanded = false }) {
                        do { try create(name.trimmingCharacters(in:.whitespacesAndNewlines)) }
                        catch { problem = error.localizedDescription }
                    }
                }
                if let problem { Text(problem).foregroundStyle(.orange) }
            }.padding(.horizontal,14).padding(.vertical,10)
                .background(OutpacePalette.teal.opacity(0.045))
                .overlay(alignment:.top) { Divider() }
        }
    }
}

struct AssemblyChatContext {
    let item: ReviewItem
    let revision: String
    let owner: CADProjectKey
    let groups: [AssemblyGroup]
    let existingTitles: Set<String>
    let focus: String?
    let canReturn: Bool
    let parts: [String]
    let returnToParent: () -> Void
    let openApproved: (String) throws -> Void
    let create: (DesignLink.Kind,String,String?,DesignSeed) throws -> Void
}

/// Interactive replies sit at the end of Design chat. Only explicit checks
/// become transcript entries. Selecting a version never applies it.
struct AssemblyChat: View {
    let context: AssemblyChatContext
    @ObservedObject var chat: CADChatState
    @State private var picks = [CADProjectKey:AssemblyVersion]()
    @State private var report: AssemblyReport?
    @State private var pending: UUID?
    @State private var problem: String?
    @State private var collapsed = false
    @State private var adding = false
    @State private var name = ""
    @State private var details = false
    @State private var approved: String?

    private var plan: AssemblyPlan {
        AssemblyPlan(item:context.item,revision:context.revision,parent:context.owner,
            title:AssemblyPlan.title(for:chat.history.displayName,existing:context.existingTitles),
            groups:context.groups,picks:picks)
    }
    private var canPick: Bool { !context.groups.isEmpty && !context.canReturn }
    private var title: String { name.trimmingCharacters(in:.whitespacesAndNewlines) }
    private var busy: Bool { pending != nil }

    private func reset() {
        pending = nil
        report = nil
        problem = nil
        details = false
    }

    private func beginAdding() {
        reset()
        name = String((context.focus ?? "").prefix(75))
        adding = true
    }

    private func choose(_ version:AssemblyVersion?, group:AssemblyGroup) -> some View {
        let selected = picks[group.id] == version
        let label = version?.label ?? "Keep as shown"
        return Button {
            guard !selected else { return }
            reset()
            picks[group.id] = version
        } label: {
            HStack(spacing:5) {
                Image(systemName:selected ? "checkmark.circle.fill" : "circle")
                Text(label).multilineTextAlignment(.leading).lineLimit(2)
                Spacer(minLength:0)
            }.foregroundStyle(selected ? OutpacePalette.teal : Color.primary)
                .padding(.horizontal,8).padding(.vertical,5)
                .background(selected ? OutpacePalette.teal.opacity(0.13) : Color.white.opacity(0.045),
                            in:RoundedRectangle(cornerRadius:6))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).help(label)
            .accessibilityLabel(group.title + " " + label)
            .accessibilityValue(selected ? "Selected" : "Not selected")
    }

    private var choices: some View {
        VStack(alignment:.leading,spacing:9) {
            ForEach(context.groups) { group in
                VStack(alignment:.leading,spacing:4) {
                    Text(group.title).font(.callout.weight(.semibold)).textSelection(.enabled)
                    LazyVGrid(columns:[GridItem(.adaptive(minimum:168),spacing:6)],spacing:4) {
                        choose(nil,group:group)
                        ForEach(group.versions) { version in choose(version,group:group) }
                    }
                }
            }
        }.font(.callout)
    }

    private var picker: some View {
        VStack(alignment:.leading,spacing:8) {
            Button { collapsed.toggle() } label: {
                HStack {
                    Image(systemName:"flag")
                    Text("Final assembly").font(.headline)
                    if collapsed { Text("Choose versions").font(.callout) }
                    Spacer()
                    Image(systemName:collapsed ? "chevron.down" : "chevron.up")
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).foregroundStyle(OutpacePalette.teal)
            if let approved {
                Button("Open approved assembly",systemImage:"checkmark.seal") {
                    do { try context.openApproved(approved) }
                    catch { problem = error.localizedDescription }
                }.buttonStyle(.borderless)
            }
            if !collapsed {
                if details, let report {
                    ScrollView {
                        Text(report.details.joined(separator:"\n") + "\n\n" + AssemblyRecord.scope)
                            .font(.callout).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                    }.frame(height:148)
                } else {
                    Text("Pick submitted versions to check together.").foregroundStyle(.secondary)
                    ViewThatFits(in:.vertical) {
                        choices.fixedSize(horizontal:false,vertical:true)
                        ScrollView { choices }
                    }.frame(maxHeight:184).fixedSize(horizontal:false,vertical:true)
                }
                if let report {
                    Button(details ? "Back to versions" : report.summary,systemImage:details ? "arrow.left" : "list.bullet") {
                        details.toggle()
                    }.buttonStyle(.plain).foregroundStyle(plan.candidate(report) == nil ? Color.orange : OutpacePalette.teal)
                        .font(.callout.weight(.medium)).help("Show check details")
                }
                HStack {
                    Button("Subsystem",systemImage:"plus",action:beginAdding).buttonStyle(.borderless)
                    Spacer()
                    if pending == nil, let candidate = plan.candidate(report) {
                        Button("Open review candidate") {
                            do { try context.create(.final,plan.title,nil,candidate) }
                            catch { problem = error.localizedDescription }
                        }.buttonStyle(.borderedProminent).accessibilityIdentifier("chat-open-final")
                    } else if busy {
                        progress("Checking fit and motion…")
                    } else {
                        Button("Check fit & motion") { start() }
                            .buttonStyle(.borderedProminent).accessibilityIdentifier("chat-check-assembly")
                    }
                }
            }
        }
    }

    private func progress(_ label:String) -> some View {
        HStack { ProgressView().controlSize(.small); Text(label).font(.callout) }
    }

    private var ideas: [SubsystemIdea] { chat.history.remainingIdeas(context.existingTitles) }
    private var inviting: Bool { !canPick && !context.canReturn && !ideas.isEmpty }

    private var addForm: some View {
        SubsystemQuestion(ideas:ideas,titles:context.existingTitles,planning:false,busy:busy,name:$name,
            cancel:"Cancel",dismiss:{
                adding = false
                name = ""
                reset()
            },create:start)
    }

    private var guide: some View {
        HStack(spacing:8) {
            if context.canReturn {
                Text("Return to the parent").foregroundStyle(.secondary)
                Spacer()
                Button("Main design",systemImage:"arrow.turn.up.left",action:context.returnToParent)
            } else {
                Text("Add a second subsystem to compare versions here.")
                    .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                Spacer(minLength:2)
                Button("Subsystem",systemImage:"plus",action:beginAdding)
            }
        }.font(.callout)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:8) {
            if context.canReturn {
                DraftSubmission(chat:chat,context:context)
            }
            if adding { addForm }
            else if canPick { picker }
            else if inviting {
                Button("Develop a subsystem copy",systemImage:"plus",action:beginAdding)
                    .accessibilityIdentifier("develop-subsystem")
            }
            else { guide }
            if let problem {
                Text(problem).foregroundStyle(.orange).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
            }
        }.padding(.horizontal,14).padding(.vertical,10)
            .background(OutpacePalette.teal.opacity(0.045))
            .overlay(alignment:.top) { Divider() }
            .disabled(busy)
            .onChange(of:context.groups) { _,_ in reset(); picks.removeAll() }
            .task(id:context.owner) {
                guard canPick else { return }
                approved = try? await GoalMCP().approvedRun(context.owner)
            }
            .onDisappear { reset() }
    }

    @MainActor private func start() {
        guard !busy else { return }
        reset()
        let ticket = UUID()
        pending = ticket
        let input = plan, copyName = title, focus = adding ? context.focus : nil, copy = adding
        Task { @MainActor in
            defer { if pending == ticket { pending = nil } }
            do {
                if copy {
                    let seed = try await DesignSeed.copy(item:context.item,revision:context.revision,
                                                         parent:input.owner,title:copyName)
                    guard ticket == pending, chat.history.key == input.owner else { return }
                    try context.create(.subsystem,copyName,focus,seed)
                } else {
                    let result = try await input.check()
                    guard ticket == pending, input == plan else { return }
                    try chat.recordAssemblyCheck(input,report:result)
                    report = result
                }
            } catch {
                if pending == ticket { problem = error.localizedDescription }
            }
        }
    }
}
