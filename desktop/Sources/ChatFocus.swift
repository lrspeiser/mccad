import SwiftUI

/// Live guidance, never a synthetic transcript entry. The model supplies evidence,
/// but only native, version-scoped destinations can become actions.
struct ChatFocus {
    let reason: String
    var title: String?
    var perform: (() -> Void)?

    init(_ reason: String, _ title: String? = nil, perform: (() -> Void)? = nil) {
        self.reason = reason
        self.title = title
        self.perform = perform
    }
}

struct ChatFocusCard: View {
    let focus: ChatFocus
    var reserveSpace = false

    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            Label(focus.perform == nil ? "Outpace · Focus here" : "Outpace · Suggested next",
                  systemImage:"scope").font(.callout.weight(.semibold)).foregroundStyle(OutpacePalette.teal)
            Text(focus.reason).font(.body).lineLimit(4,reservesSpace:reserveSpace).fixedSize(horizontal:false,vertical:true)
                .help(focus.reason).textSelection(.enabled)
            if let title = focus.title, let action = focus.perform {
                Button(action:action) {
                    HStack {
                        Text(title).lineLimit(2).multilineTextAlignment(.leading)
                        Spacer()
                        Image(systemName:"arrow.right")
                    }.font(.body.weight(.semibold)).frame(maxWidth:.infinity)
                        .padding(.horizontal,10).padding(.vertical,8)
                        .foregroundStyle(OutpacePalette.surface)
                        .background(OutpacePalette.teal,in:RoundedRectangle(cornerRadius:7))
                        .contentShape(Rectangle())
                }.buttonStyle(.plain)
                    .accessibilityIdentifier("chat-next-action")
            }
        }.padding(11).frame(maxWidth:.infinity,alignment:.leading)
            .background(OutpacePalette.teal.opacity(0.09),in:RoundedRectangle(cornerRadius:10))
            .accessibilityElement(children:.contain).accessibilityIdentifier("chat-focus")
    }
}

extension WorkspacePanel {
    var attention: String {
        switch self {
        case .environment: "Check where this will be used. Which clearance or limit could rule out a design?"
        case .options: "Compare the tradeoffs against your top goal. Pick the approach you want to prototype."
        case .design: "Check the shape and fit before committing to this version."
        case .simulate: "Watch the closest moving parts through the full range. Look for contact at both ends."
        case .checks: "Start with failed or unverified checks. Look for the measurement that would resolve each one."
        case .electrical: "Check unconfirmed connections and whether you can unplug a cable without removing other parts."
        case .parts: "Select the part whose material, fit or cost matters most to the design."
        case .purchasing: "Confirm quantities, specifications and missing prices before ordering."
        case .make: "Check material and equipment compatibility before using a generated file."
        case .assembly: "Check what needs to stay accessible before fastening the next part."
        case .history: "Compare the changes against the previous version before switching."
        case .files: "Open the file you want to work on."
        }
    }
}

extension ResultLink {
    var attention: String {
        if let wire = result.schematic?.first(where:\.flagged) {
            return "Check \(wire.start) → \(wire.end). \(wire.status)"
        }
        if let bed = result.bed {
            return "Check the placement of \(bed.parts.count) parts against the available build area."
        }
        if result.comparison != nil { return "Look for changes outside the part you meant to modify." }
        if result.quantity != nil { return "Check the quantity and which items are missing a price." }
        if let field = result.fields.first(where: { !$0.value.isEmpty && $0.value.count < 135 && $0.value != result.summary }) {
            return field.label + " · " + field.value
        }
        return panel.attention
    }
}

/// The transcript is already scoped to the open thread. A new request ends the
/// previous recommendation, including when it didn't produce another artifact.
extension ChatEntry {
    static func latestDestination(in entries:[ChatEntry], available:Set<String>, run:String?) -> ChatEntry? {
        for entry in entries.reversed() {
            let version:String?
            switch entry {
            case .local(let m):
                if m.role == "user" { return nil }
                version = m.cadRun
            case .activity(let event):
                if event.kind == "request" { return nil }
                version = event.run
            }
            guard available.contains(entry.id), run == nil || version == nil || version == run else {continue}
            return entry
        }
        return nil
    }
}

extension TranscriptEntry {
    var destination: String? {
        if let button { return button }
        if export != nil && !fileLibrary { return returnToMake ? "Open in Make" : "View files" }
        if action == "Return to this CAD version" { return "View CAD" }
        return nil
    }

    var menuTitle: String {
        let label = author.replacingOccurrences(of:"Outpace · ",with:"")
        let name = label == "Outpace" || label == "Outpace agent" ? "" : " · " + label
        return (destination ?? "") + name
    }
}
