import SwiftUI

/// Only conversations with actual work belong in Projects. Visiting a tool or
/// reading a badge does not create or delete a conversation.
struct ProjectThreads: Equatable {
    var topics: [WorkspacePanel] = []
    var labels: [WorkspacePanel:String] = [:]
    var hasFiles = false

    init() {}
    init(_ history:CADChatHistory) {
        topics = WorkspacePanel.recent(messages:history.messages,activity:[])
        hasFiles = history.messages.contains { $0.manufacturing != nil }
        for message in history.messages {
            let topic = WorkspacePanel.topic(message.topicID)
            if let name = Self.title(message.threadTitle, for:topic), labels[topic] == nil { labels[topic] = name }
        }
        for topic in WorkspacePanel.threads.dropFirst() where !history.draft(in:topic.id).isEmpty { include(topic) }
        if history.operatingReview != nil { include(.environment) }
        if history.messages.contains(where:\.isComparison) || history.flowStudies?.isEmpty == false { include(.options) }
    }

    mutating func include(_ topic:WorkspacePanel) {
        if topic != .design && topic != .files && !topics.contains(topic) { topics.append(topic) }
    }

    mutating func include(_ activity:[WorkflowActivityRow]) {
        hasFiles = hasFiles || activity.contains { $0.manufacturing != nil }
        // The activity feed also tracks every autosave, STEP export and
        // background check. Those still belong in Results, not in the tree.
        let authored=activity.filter { $0.kind == "agent" || $0.manufacturing != nil }
        for topic in WorkspacePanel.recent(messages:[],activity:authored) { include(topic) }
    }

    static func title(_ raw:String?, for topic:WorkspacePanel) -> String? {
        guard let raw, ![.design,.files,.environment,.purchasing].contains(topic) else {return nil}
        let name=raw.split(whereSeparator:\.isWhitespace).joined(separator:" ")
        guard (2...40).contains(name.count), !name.contains("://"),
              name.unicodeScalars.allSatisfy({!CharacterSet.controlCharacters.contains($0)}),
              !WorkspacePanel.allCases.contains(where:{$0 != topic && $0.threadTitle.caseInsensitiveCompare(name) == .orderedSame}),
              !["Projects","All messages","Generated files","Trash"].contains(where:{$0.caseInsensitiveCompare(name) == .orderedSame}) else {return nil}
        return name
    }
}

extension CADChatHistory {
    func threadName(_ panel:WorkspacePanel) -> String {
        ProjectThreads.title(messages.first { $0.topicID == panel.id && $0.threadTitle != nil }?.threadTitle, for:panel) ?? panel.threadTitle
    }

    // A chat should have a recognizable name before the first CAD version exists.
    var projectName:String {
        if let title, !title.isEmpty {return title}
        guard draftProject != nil, let first=messages.first(where:{$0.role == "user"}) else {
            return draftProject == nil ? displayName : "New Project"
        }
        let text=first.text.trimmingCharacters(in:.whitespacesAndNewlines)
            .replacingOccurrences(of:#"(?i)^(?:(?:i (?:want|need|would like) to|let['’]s|please|help me|can (?:you|we))\s+)?(?:design|make|build|create|model)\s+(?:(?:a|an|the)\s+)?"#,with:"",options:.regularExpression)
        let start=text.prefix { !".!?\n".contains($0) }.prefix(58)
        guard !start.isEmpty else {return "New Project"}
        return start.prefix(1).uppercased()+start.dropFirst()+(start.count == 58 ? "…" : "")
    }
}

/// The existing project ID (including branch) owns each chat. A missing parent,
/// including one in Trash, must never hide a surviving prototype.
struct ProjectNode: Identifiable {
    let entry:LibraryEntry
    var ancestors:[String]
    let kind:DesignLink.Kind?
    var id:String { entry.id }

    static func tree(_ entries:[LibraryEntry], projects:[CADChatProject]) -> [Self] {
        let visible=Set(entries.map(\.id))
        var parent=[String:String](), kinds=[String:DesignLink.Kind]()
        for project in projects {
            guard let link=project.link else {continue}
            let id=LibraryEntry.design(project.id), owner=LibraryEntry.design(link.parent)
            kinds[id]=link.kind
            if visible.contains(owner) && owner != id { parent[id]=owner }
        }
        let children=Dictionary(grouping:entries,by:{parent[$0.id]})
        var rows=[Self](), seen=Set<String>()
        for root in (children[nil] ?? [])+entries where !seen.contains(root.id) {
            var stack=[(root,[String]())]
            while let (row,prior)=stack.popLast() {
                guard seen.insert(row.id).inserted else {continue}
                rows.append(Self(entry:row,ancestors:prior,kind:kinds[row.id]))
                for child in (children[row.id] ?? []).reversed() {stack.append((child,prior+[row.id]))}
            }
        }
        return rows
    }
}

struct WorkspaceRail: View {
    static let chatBackground = Color(red:0.067,green:0.134,blue:0.153)
    @ObservedObject var workspace:OutpaceWorkspace
    @ObservedObject var chat:CADChatState
    @ObservedObject var stepChat:CADChatState
    let snapshot:FileSnapshot
    let activity:[WorkflowActivityRow]
    let environment:Bool
    let hasOptions:Bool
    let canChange:Bool
    let open:(LibraryEntry,WorkspacePanel,Bool)->Void
    let remove:(LibraryEntry)->Void
    let add:()->Void
    @Binding var expanded:Bool
    @State private var collapsed=Set<String>()

    private var current:CADChatState { workspace.page == .assembly ? stepChat : chat }

    private func sections(_ row:LibraryEntry, saved:ProjectThreads?) -> ProjectThreads {
        guard row.id == snapshot.active else {return saved ?? ProjectThreads()}
        var threads=ProjectThreads(current.history)
        threads.include(activity)
        if environment {threads.include(.environment)}
        if hasOptions {threads.include(.options)}
        for section in WorkspacePanel.threads.dropFirst() where current.hasDraft(in:section) ||
            (current.running && current.turnTopic == section.id) {threads.include(section)}
        return threads
    }

    private func thread(_ row:LibraryEntry, _ topic:WorkspacePanel, _ title:String, files:Bool=false) -> some View {
        let here=row.id == snapshot.active
        let selected=here && (files ? workspace.chatView == .files :
            workspace.chatView == .topic && (workspace.panel == topic || workspace.panel == nil && topic == .design))
        let count=here && !files ? workspace.unread[topic.id] ?? 0 : 0
        return Button { open(row,topic,files) } label: {
            HStack(spacing:8) {
                Image(systemName:files ? "arrow.down.doc" : topic == .design ? "bubble.left" : topic.icon)
                    .foregroundStyle(selected ? OutpacePalette.teal : Color.secondary).frame(width:15)
                Text(title).font(.system(size:13,weight:selected ? .semibold : .regular))
                    .multilineTextAlignment(.leading).lineLimit(2)
                Spacer(minLength:0)
                if here && !files && current.running && current.turnTopic == topic.id {
                    ProgressView().controlSize(.mini)
                } else if here && !files && !selected && current.hasDraft(in:topic) {
                    Image(systemName:"pencil").help("Unsent draft")
                } else if count > 0 {
                    Text(count > 99 ? "99+" : count.formatted()).font(.caption.bold()).foregroundStyle(OutpacePalette.teal)
                }
            }.padding(.leading,11).padding(.trailing,9).frame(maxWidth:.infinity,minHeight:33,alignment:.leading)
                .foregroundStyle(selected ? OutpacePalette.teal : Color.primary)
                .background {
                    if selected {
                        UnevenRoundedRectangle(topLeadingRadius:8,bottomLeadingRadius:8).fill(Self.chatBackground)
                            .overlay(alignment:.leading) { Capsule().fill(OutpacePalette.teal).frame(width:3,height:19) }
                    }
                }.contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(!here && !canChange)
            .accessibilityIdentifier((here ? "" : row.id+"/") + (files ? "generated-files" : "panel-"+topic.id))
            .accessibilityAddTraits(selected ? .isSelected : [])
            .help(title+" · "+row.title)
    }

    private func project(_ node:ProjectNode, saved:ProjectThreads?, duplicate:Bool) -> some View {
        let row=node.entry
        let active=row.id == snapshot.active
        let shown = !collapsed.contains(row.id)
        let topics=sections(row,saved:saved)
        return VStack(alignment:.leading,spacing:1) {
            HStack(spacing:1) {
                if row.kind != .review {
                    Button {
                        withAnimation(.easeInOut(duration:0.16)) {
                            if shown {collapsed.insert(row.id)} else {collapsed.remove(row.id)}
                        }
                    } label:{
                        Image(systemName:"chevron.right").font(.caption.bold()).rotationEffect(.degrees(shown ? 90 : 0))
                            .foregroundStyle(.secondary).frame(width:22,height:31).contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityLabel((shown ? "Collapse " : "Expand ")+row.title)
                        .accessibilityIdentifier("expand/"+row.id)
                }
                Button {
                    collapsed.remove(row.id)
                    open(row,.design,false)
                } label:{
                    HStack(spacing:6) {
                        Image(systemName:node.kind?.icon ?? (row.kind == .step ? "cube" : row.kind == .review ? "eye" : "folder"))
                            .foregroundStyle(active ? OutpacePalette.teal : .secondary)
                        VStack(alignment:.leading,spacing:2) {
                            Text(row.title).font(.system(size:13,weight:.semibold)).lineLimit(2)
                                .truncationMode(.middle).multilineTextAlignment(.leading)
                            if duplicate {Text(row.detail).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)}
                        }
                    }.frame(maxWidth:.infinity,minHeight:32,alignment:.leading).contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityIdentifier("file/"+row.id)
                    .help(row.title+"\n"+row.detail).disabled(!active && !canChange)
            }.padding(.trailing,8).contentShape(Rectangle())
                .contextMenu {
                    if active && row.kind == .design {
                        Button("Add subsystem or version…",action:add).disabled(!canChange)
                        Divider()
                    }
                    Button("Move to Trash…",role:.destructive) { remove(row) }.disabled(!snapshot.ready)
                        .accessibilityIdentifier("delete/"+row.id)
                }
            if shown && row.kind != .review {
                VStack(alignment:.leading,spacing:1) {
                    thread(row,.design,"Design")
                    ForEach(topics.topics) { panel in
                        thread(row,panel,topics.labels[panel] ?? panel.threadTitle)
                    }
                    if topics.hasFiles && row.kind == .design { thread(row,.make,"Generated files",files:true) }
                }.padding(.leading,26)
                    .overlay(alignment:.leading) { Rectangle().fill(.white.opacity(0.1)).frame(width:1).padding(.leading,14) }
            }
        }.padding(.leading,8+CGFloat(min(3,node.ancestors.count))*12).padding(.bottom,5)
    }

    var body: some View {
        let nodes=ProjectNode.tree(snapshot.files,projects:chat.projects)
        let saved=Dictionary(chat.projects.map {(LibraryEntry.design($0.id),$0.threads)} +
            stepChat.projects.map {(LibraryEntry.board($0.id),$0.threads)},uniquingKeysWith:{a,_ in a})
        let names=Dictionary(grouping:snapshot.files,by:\.title)
        return ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment:.leading,spacing:2) {
                    if expanded {
                        if nodes.isEmpty { Text("No projects yet").foregroundStyle(.secondary).padding(.horizontal,18) }
                        ForEach(nodes) { node in
                            if collapsed.isDisjoint(with:node.ancestors) {
                                project(node,saved:saved[node.id],duplicate:(names[node.entry.title]?.count ?? 0)>1)
                                    .id(node.id)
                            }
                        }
                    }
                }.padding(.vertical,5)
            }
            .onChange(of:snapshot.active,initial:true) { _,id in
                guard let item=nodes.first(where:{$0.id == id}) else {return}
                expanded=true
                collapsed.subtract(item.ancestors+[id])
                DispatchQueue.main.async {proxy.scrollTo(id,anchor:.top)}
            }
        }
    }
}
