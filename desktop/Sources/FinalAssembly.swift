import SwiftUI

/// A run and revision are both pinned. A label alone isn't stable when more
/// versions are created, or when two prototypes happen to have the same name.
struct AssemblyVersion: Codable, Identifiable, Equatable {
    let project, branch, run, revision, label: String
    var id: String { run }
    var pin: JSONObject {
        ["project":project, "branch":branch,"run":run, "revision":revision]
    }
}

struct AssemblyGroup: Identifiable, Equatable {
    let id: CADProjectKey
    let title: String
    let versions: [AssemblyVersion]

    static func available(parent: CADProjectKey, solids: Int, projects: [CADChatProject],
                          items: [ReviewItem], hidden: Set<String>) -> [Self] {
        let groups = linked(parent:parent,solids:solids,projects:projects,items:items,hidden:hidden)
        return groups.count >= 2 ? groups : []
    }

    static func linked(parent: CADProjectKey, solids: Int, projects: [CADChatProject],
                          items: [ReviewItem], hidden: Set<String>) -> [Self] {
        guard solids > 1 else { return [] }
        let visible = projects.filter { !hidden.contains(LibraryEntry.design($0.id)) && $0.link?.run != nil }
        let children = Dictionary(grouping:visible,by:{ $0.link?.parent })
        let branches = (children[parent] ?? []).filter { $0.link?.kind == .subsystem }
        guard !branches.isEmpty else { return [] }
        let runs = items.filter { !hidden.contains(LibraryEntry.review($0.id)) }
        let groups = branches.compactMap { root -> Self? in
            var nodes = [root], versions = [AssemblyVersion]()
            var seen = Set([parent])
            while let node = nodes.popLast() {
                guard seen.insert(node.id).inserted else { continue }
                for (i,item) in ChatWorkspace.versions(runs,key:node.id).enumerated().reversed() {
                    guard node.link?.submittedRuns?.contains(item.id) != false,
                          let revision = item.revision else { continue }
                    let label = item.versionLabel ?? item.title
                    let version = "V\(i+1) · " + label
                    versions.append(.init(project:node.id.project,branch:node.id.branch,
                                          run:item.id,revision:revision,
                                          label:node.id == root.id || node.title == label
                                            ? version : node.title + " · " + version))
                }
                nodes += (children[node.id] ?? []).filter { $0.link?.kind == .prototype }
                    .sorted { $0.title > $1.title }
            }
            return versions.isEmpty ? nil : Self(id:root.id,title:root.title,versions:versions)
        }
        return groups.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
    }
}

struct AssemblyRecord: Codable {
    let parent: AssemblyVersion
    let selections: [AssemblyVersion]
    let choices: [String]
    let summary: String
    let details: [String]
    var review: CandidateReview?
    static let scope = "Geometry only. Each joint moves separately. Check real loads, tolerances and operation before use."
}

struct AssemblyReport: Decodable {
    let status, summary: String
    let details: [String]
    var seed: DesignSeed?
    var review: CandidateReview?
}

struct AssemblyPicker: View {
    let groups: [AssemblyGroup]
    @Binding var picks: [CADProjectKey:AssemblyVersion]
    let report: AssemblyReport?

    private func choice(_ version: AssemblyVersion?, in group: AssemblyGroup) -> some View {
        let selected = picks[group.id] == version
        return Button {
            picks[group.id] = version
        } label: {
            HStack(spacing:9) {
                Image(systemName:selected ? "checkmark.circle.fill" : "circle")
                    .foregroundStyle(selected ? OutpacePalette.teal : Color.secondary)
                Text(version?.label ?? "Keep as shown").lineLimit(2).multilineTextAlignment(.leading)
                Spacer()
            }.padding(.vertical,5).padding(.horizontal,9).contentShape(Rectangle())
                .background(selected ? OutpacePalette.teal.opacity(0.12) : Color.clear,in:RoundedRectangle(cornerRadius:6))
        }.buttonStyle(.plain).accessibilityValue(selected ? "Selected" : "Not selected")
    }

    var body: some View {
        VStack(alignment:.leading, spacing:10) {
            Text("Pick versions for a separate assembly. Each brings all CAD edits since it was copied.")
                .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    ForEach(groups) { group in
                        VStack(alignment:.leading,spacing:1) {
                            Text(group.title).font(.headline).padding(.bottom,3)
                            choice(nil,in:group)
                            ForEach(group.versions) { version in choice(version,in:group) }
                        }
                    }
                }.padding(.trailing,9)
            }.frame(height:264)
            Divider()
            if let report {
                let clean = report.seed != nil && report.status == "checked"
                Label(report.summary,systemImage:clean ? "checkmark.circle" : "exclamationmark.triangle")
                    .font(.headline).foregroundStyle(clean ? OutpacePalette.teal : Color.orange)
                    .fixedSize(horizontal:false,vertical:true)
                ScrollView {
                    Text(report.details.joined(separator:"\n")).textSelection(.enabled)
                        .font(.callout).frame(maxWidth:.infinity,alignment:.leading)
                }.frame(height:94)
                Text(clean ? AssemblyRecord.scope : "Change a version and check again. Your original designs are unchanged.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            } else {
                Text("Checks connections, overlaps, selected service gaps and sampled joint motion.")
                    .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            }
        }
    }
}

extension DesignSeed {
    static func copy(item:ReviewItem, revision:String, parent:CADProjectKey, title:String) async throws -> DesignSeed {
        let data = try await DesktopWorkflowCommand.run([
            "action":"design_copy", "title":title, "project":parent.project,
            "branch":parent.branch,"run":item.id,"revision":revision
        ])
        return try JSONDecoder().decode(DesignSeed.self,from:data)
    }
}

/// Both entry points must check exactly the same input and open only the result
/// from that check. Include the "keep" choices in the human-readable receipt.
struct AssemblyPlan: Equatable {
    let owner: CADProjectKey
    let start: AssemblyVersion
    let title: String
    let selected: [AssemblyVersion]
    let choices: [String]

    static func title(for name:String, existing:Set<String>) -> String {
        var proposal = "Final " + String(name.prefix(69))
        var number = 1
        while existing.contains(proposal) {
            number += 1
            proposal = "Final \(number) · " + String(name.prefix(55))
        }
        return proposal
    }

    init(item:ReviewItem, revision:String, parent:CADProjectKey, title:String,
         groups:[AssemblyGroup], picks:[CADProjectKey:AssemblyVersion]) {
        owner = parent
        start = AssemblyVersion(project:parent.project,branch:parent.branch,run:item.id,
                                revision:revision,label:item.versionLabel ?? item.title)
        self.title = title
        selected = groups.compactMap { picks[$0.id] }
        choices = groups.map { group in
            guard let version = picks[group.id] else { return group.title + " · As shown" }
            let suffix = " · " + group.title
            let label = version.label.hasSuffix(suffix) ? String(version.label.dropLast(suffix.count)) : version.label
            return group.title + " · " + label
        }
    }

    func check() async throws -> AssemblyReport {
        guard !selected.isEmpty else {
            return AssemblyReport(status:"blocked",summary:"Select a submitted version.",details:["Keep as shown leaves the original assembly unchanged."])
        }
        var request = start.pin
        request["title"] = title
        request["selections"] = selected.map(\.pin)
        var result = try await GoalMCP().checkAssembly(request)
        result.seed?.assembly = AssemblyRecord(parent:start,selections:selected,choices:choices,
                                               summary:result.summary,details:result.details,review:result.review)
        return result
    }

    func candidate(_ report:AssemblyReport?) -> DesignSeed? {
        guard let report, report.status == "checked", let seed = report.seed, seed.option.ready,
              seed.assembly?.parent == start, seed.assembly?.selections == selected,
              seed.assembly?.choices == choices, seed.option.label == title else { return nil }
        return seed
    }

    func message(_ report:AssemblyReport) -> String {
        let inputs = choices.map { "- " + $0 }.joined(separator:"\n")
        let result = candidate(report) == nil
            ? (report.details.first.map { $0 + "\n\n" } ?? "") + "Switch a version below and check again."
            : "Open the separate candidate to review each goal and accept or hold the changes. The main design stays unchanged."
        return "**\(report.summary)**\n\n\(inputs)\n\n\(result)"
    }
}
