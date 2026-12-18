import SwiftUI

/// A view onto existing CAD runs. Switching never restores or commits a revision.
struct ChatWorkspace {
    let returnToCurrent: () -> Void
    let versions: [ReviewItem]
    let current: Set<String>
    let canSwitch: Bool
    let switchTo: (ReviewItem) -> Void
    let guide: AnyView?
    let make: (() -> Void)?
    let simulate: (() -> Void)?
    let simulating: Bool

    static func versions(_ items: [ReviewItem], key: CADProjectKey) -> [ReviewItem] {
        items.filter {
            $0.projectID == key.project && $0.branch == key.branch && !$0.sample &&
            !$0.iteration && $0.revision != nil && $0.versionLabel != nil
        }.sorted {
            $0.date == $1.date ? $0.id < $1.id : $0.date < $1.date
        }
    }
}

struct ChatWorkspaceBar: View {
    private func label(_ item: ReviewItem, index: Int) -> String {
        let title = item.versionLabel ?? item.title
        let prefix = "V\(index+1) · "
        return title.hasPrefix(prefix) ? title : prefix + title
    }
    let tools: ChatWorkspace
    let visible: String?
    let options: () -> Void
    var body: some View {
        VStack(alignment: .leading,spacing:7) {
            if tools.versions.count > 1 {
                Menu {
                    ForEach(tools.versions.indices.reversed(),id:\.self) { i in
                        let item = tools.versions[i]
                        Button {
                            tools.switchTo(item)
                        } label: {
                            Label(label(item,index:i) + (tools.current.contains(item.id) ? " · Current" : ""),
                                  systemImage:item.id == visible ? "checkmark":"cube")
                        }
                    }
                } label: {
                    if let index = tools.versions.firstIndex(where: {$0.id == visible}) {
                        Text("Versions · " + label(tools.versions[index],index:index)).lineLimit(1)
                    } else {
                        Text("CAD versions (\(tools.versions.count))")
                    }
                }.disabled(!tools.canSwitch).accessibilityIdentifier("chat-cad-versions")
            }
            HStack {
                Button("Options",systemImage:"square.on.square",action:options)
                if let simulate = tools.simulate {
                    Button(tools.simulating ? "Back to CAD" : "Simulate",systemImage:"play.circle",action:simulate)
                }
                if let make = tools.make {
                    Button(tools.guide == nil ? "Make":"Close guide",systemImage:"hammer",action:make)
                        .accessibilityIdentifier("chat-make")
                }
            }.controlSize(.small)
        }.padding(.horizontal,10).padding(.bottom,7)
    }
}
