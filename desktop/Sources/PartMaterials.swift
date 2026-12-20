import SwiftUI

struct PartMaterial: Decodable {
    struct Need: Decodable {
        let property, reason: String
    }
    let items: [String]
    let job, material, route, print_use, check: String
    let needs: [Need]
    var printLabel: String {
        switch print_use {
        case "candidate": return "Print candidate"
        case "fit_only": return "Fit model only"
        case "avoid": return "Keep off plate"
        default: return "Print suitability unknown"
        }
    }
}

extension BuildGuideReport {
    var modeled: [Item] { items.filter { $0.id.hasPrefix("part:") && !$0.occurrences.isEmpty } }
    func advice(_ row:Item) -> PartMaterial? {
        materials?.first { $0.items.contains(row.id) }
    }
    func direction(_ row:Item) -> Instruction? {
        guide?.instructions.first { $0.items.contains(row.id) }
    }
    func method(_ row:Item) -> String {
        let value = advice(row)?.route ?? direction(row)?.route ?? "review"
        switch value {
        case "stock": return "Stock"
        case "reuse": return "Reuse"
        case "reference": return "Reference"
        case "review": return "Review"
        default: return value.capitalized
        }
    }
    func offBed(_ row:Item) -> Bool {
        if let original = direction(row), ["stock","reference","buy"].contains(original.route) { return true }
        guard let review = advice(row) else { return false }
        return review.print_use != "candidate" || review.route != "print"
    }
    struct MethodSummary: Identifiable {
        let id, title: String
        let parts: [Item]
    }
    var routesSummary: [MethodSummary] {
        let grouped = Dictionary(grouping:modeled,by:method)
        return ["Print","Make","Stock","Reuse","Buy","Machine","Form","Cut","Reference","Review"].compactMap { name in
            guard let rows = grouped[name] else { return nil }
            let reference = name != "Reference" && rows.allSatisfy{direction($0)?.route == "reference"}
            let pieces = rows.reduce(0){$0 + $1.quantity}
            let typesText = rows.count == 1 ? "1 type" : "\(rows.count) types"
            let piecesText = pieces == 1 ? "1 piece" : "\(pieces) pieces"
            let title = "\(name) · \(typesText) / \(piecesText)" + (reference ? " · reference" : "")
            return MethodSummary(id:name,title:title,parts:rows)
        }
    }
    var priority: Item? {
        modeled.first { row in
            advice(row)?.needs.contains { ["edge retention","heat","electrical"].contains($0.property) } == true
        } ?? modeled.first(where:offBed) ?? modeled.first
    }
}

struct PartMaterials: View {
    let data: BuildGuideReport
    let model: ReviewScene?
    @Binding var focus: String?
    @Binding var expanded: Bool
    let blocked: String?
    let busy: Bool
    let review: () -> Void
    private var current: BuildGuideReport.Item? {
        data.modeled.first { $0.id == focus } ?? data.priority
    }

    private func move(_ n:Int) {
        let rows = data.modeled
        if let i = rows.firstIndex(where:{$0.id == current?.id}) {
            focus = rows[(i + n + rows.count) % rows.count].id
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:8) {
            HStack {
                Button { expanded.toggle() } label: {
                    Label("Parts & materials",systemImage:expanded ? "chevron.down" : "chevron.right")
                        .font(.headline)
                }.buttonStyle(.plain).accessibilityIdentifier("make-materials")
                Spacer()
                if data.materials == nil || expanded {
                    Button(data.materials == nil ? "Review materials in chat" : "Review again") {
                        expanded = true
                        review()
                    }.disabled(blocked != nil || busy)
                        .help(blocked ?? "Ask the agent what each part must withstand and how to make it")
                        .accessibilityIdentifier("make-review-materials")
                }
            }
            if data.materials_stale == true {
                Text("The brief or guide changed. Review materials again.").foregroundStyle(.orange)
            }
            if !data.routesSummary.isEmpty && (data.guide != nil || data.materials != nil) {
                Text("Suggested methods · no orders placed").font(.caption).foregroundStyle(.secondary)
                ScrollView(.horizontal,showsIndicators:true) {
                    HStack(spacing:6) {
                        ForEach(data.routesSummary) { group in
                            let active = expanded && group.parts.contains { $0.id == current?.id }
                            Button {
                                if active, let i = group.parts.firstIndex(where:{$0.id == current?.id}) {
                                    focus = group.parts[(i+1) % group.parts.count].id
                                } else {
                                    focus = group.parts.first?.id
                                }
                                expanded = true
                            } label: {
                                Text(group.title).font(.callout.weight(.medium))
                                    .foregroundStyle(active ? Color.black : OutpacePalette.teal)
                                    .padding(.horizontal,10).padding(.vertical,5)
                                    .background(active ? OutpacePalette.teal : OutpacePalette.teal.opacity(0.1),in:Capsule())
                            }.buttonStyle(.plain).help("See these parts · Click again for the next one")
                        }
                    }
                }
            }
            if data.materials == nil && !expanded {
                Text("See what each part needs to do, how to make it and what to check.").font(.callout).foregroundStyle(.secondary)
            }
            if expanded, let row = current {
                HStack(alignment:.top, spacing:12) {
                    VStack {
                        if let key = row.occurrences.first { PartThumbnail(model:model,key:key).id(key) }
                        Text(data.method(row)).fontWeight(.semibold).foregroundStyle(OutpacePalette.teal)
                    }.frame(width:104)
                    VStack(alignment:.leading,spacing:6) {
                        HStack {
                            Menu {
                                ForEach(data.modeled,id:\.id) { part in
                                    Button(part.label + " · " + data.method(part)) { focus = part.id }
                                }
                            } label: { Text(row.label) }
                            if data.modeled.count > 1 {
                                Button { move(-1) } label: { Image(systemName:"chevron.left") }.help("Previous part")
                                Button { move(1) } label: { Image(systemName:"chevron.right") }.help("Next part")
                            }
                        }
                        if let choice = data.advice(row) {
                            Text(choice.job).fontWeight(.medium)
                            Text(choice.material).foregroundStyle(OutpacePalette.teal).fontWeight(.semibold)
                            Text(choice.printLabel).foregroundStyle(choice.print_use == "candidate" ? Color.secondary : Color.orange)
                            ForEach(Array(choice.needs.enumerated()),id:\.offset) { _, need in
                                Text("**\(need.property.capitalized)** · \(need.reason)")
                            }
                            Text("**Check** · \(choice.check)")
                            Text("Suggested for this version · Verify before use").font(.caption).foregroundStyle(.secondary)
                        } else if let instruction = data.direction(row) {
                            Text(instruction.detail)
                            Text("From the assembly guide · Material properties unreviewed").font(.caption).foregroundStyle(.secondary)
                        } else {
                            Text("Review materials to see this part’s job, loads, material options and checks.")
                        }
                    }.font(.callout).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                }.padding(10).background(OutpacePalette.surface,in:RoundedRectangle(cornerRadius:10))
            } else if let row = current, let choice = data.advice(row) {
                Button { expanded = true } label: {
                    HStack {
                        Text(row.item + " · " + choice.material).lineLimit(2)
                        Spacer()
                        Text("Why?").foregroundStyle(OutpacePalette.teal)
                    }
                }.buttonStyle(.plain)
            }
        }
    }
}
