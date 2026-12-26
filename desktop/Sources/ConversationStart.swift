import SwiftUI

extension CADChatHistory {
    // Build 71 displayed a generated instruction under the user's name.
    static let previousGoalCommand="Use my saved goals to explore design directions. Identify the important constraints as you go. Ask only if a decision changes which designs make sense."

    func showsFirstMessage(_ document:WorkflowDocument, activity: [WorkflowActivityRow]? = nil) -> Bool {
        revision == nil && messages.isEmpty && options.isEmpty && pinnedSketches == nil && queue.isEmpty &&
        questions?.isEmpty != false && operatingReview == nil && flowStudies?.isEmpty != false &&
        document.review == nil && document.decision == nil && document.evidence.isEmpty &&
        document.notes.isEmpty && (brief ?? "").isEmpty &&
        !(activity ?? document.activity ?? []).contains { $0.topic == .design || $0.origin == "design" }
    }

    // A fresh project opens in chat. The optional editor only reviews an
    // existing plan. Suggestions stay provisional until explicitly saved.
    var goalsForReview: GoalBrief? { goalBrief ?? proposedGoals }

    var openingRequest:String? {
        if let plan=goalBrief {return plan.mission}
        return messages.first(where:{$0.role=="user" && $0.intake==nil})?.text
    }
}

/// A read-only projection of this project's chat and reviewed requirements.
/// Never turns a user's request into a confirmed constraint on its own.
struct ConversationSummary:View {
    let history:CADChatHistory
    let document:WorkflowDocument
    let running:Bool
    let status:String?
    let compare: (() -> Void)?

    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:18) {
                Label("Environment",systemImage:"map").font(.title2.bold()).foregroundStyle(OutpacePalette.teal)
                let notes=document.notes.isEmpty ? (history.brief ?? "") : document.notes
                if let goals=history.goalBrief {
                    Text(goals.mission).font(.title3.weight(.medium)).fixedSize(horizontal:false,vertical:true)
                } else if !notes.isEmpty && (document.review == nil || document.reviewNeedsUpdate) {
                    ChatMarkdown(notes)
                } else if document.review == nil, let request=history.openingRequest {
                    Text(request).font(.title3.weight(.medium)).fixedSize(horizontal:false,vertical:true)
                }
                if let goals=history.goalBrief {
                    ForEach(goals.objectives.indices,id:\.self) { index in
                        HStack(alignment:.top,spacing:10) {
                            Text("\(index+1)").fontWeight(.bold).foregroundStyle(OutpacePalette.teal)
                            Text(goals.objectives[index].outcome)
                        }
                    }
                }
                if let review=document.review, !document.reviewNeedsUpdate {
                    Text(review.summary).font(.headline)
                    ForEach(review.requirements.indices,id:\.self) { i in
                        let row=review.requirements[i]
                        DisclosureGroup(row.statement) {
                            Text([row.acceptance,row.source].filter{!$0.isEmpty}.joined(separator:"\n"))
                                .font(.callout).foregroundStyle(.secondary).frame(maxWidth:.infinity,alignment:.leading)
                        }
                    }
                    if !review.concepts.isEmpty,let compare {
                        Button("View options",systemImage:"rectangle.split.2x1",action:compare).buttonStyle(.borderedProminent)
                    }
                } else if document.reviewNeedsUpdate {
                    Label("The brief changed. Earlier constraints need review.",systemImage:"clock").foregroundStyle(.orange)
                }
                if running {
                    HStack(spacing:10) {
                        ProgressView().controlSize(.small)
                        Text(status ?? "Working on your request…").font(.callout)
                    }.foregroundStyle(.secondary)
                } else if history.openingRequest == nil && notes.isEmpty && document.review == nil {
                    Text("Your goals, constraints and references will appear here as you design.").foregroundStyle(.secondary)
                }
            }.padding(30).frame(maxWidth:720,alignment:.leading).textSelection(.enabled)
        }.frame(maxWidth:.infinity,maxHeight:.infinity).background(OutpacePalette.surface)
    }
}
