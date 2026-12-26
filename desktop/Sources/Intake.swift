import SwiftUI

enum IntakeTask:String {
    case concepts,draft

    var request:String {
        switch self {
        case .concepts: return "I'm done with questions. Show two design options now and label assumptions."
        case .draft: return "Start designing from the review so far. Build a provisional CAD preview and label assumptions."
        }
    }

    static func isDone(_ text:String) -> Bool {
        let command=text.lowercased().replacingOccurrences(of:"’",with:"'")
            .trimmingCharacters(in:.whitespacesAndNewlines.union(CharacterSet(charactersIn:".!")))
        return ["i'm done","im done","i am done","i'm done with questions","show options now",
                "skip questions","skip the questions"].contains(command)
    }
}

extension CADChatHistory {
    func intakeGoal(_ doc:WorkflowDocument) -> String {
        let goal=goalBrief?.mission ?? operatingReview?.job ??
            messages.first(where:{$0.role=="user" && $0.intake==nil})?.text ?? doc.notes
        return String(goal.prefix(280))
    }

    func canAdvance(_ doc:WorkflowDocument) -> Bool {
        revision == nil && options.isEmpty && viewedRun == nil && pinnedSketches == nil &&
        flowStudies?.isEmpty != false && doc.evidence.isEmpty && !doc.reviewNeedsUpdate &&
        !intakeGoal(doc).trimmingCharacters(in:.whitespacesAndNewlines).isEmpty
    }
}

struct BuildingCanvas: View {
    let concept: WorkflowConcept?
    let status: String?
    var body: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:14) {
                HStack {
                    ProgressView().controlSize(.small)
                    Text(concept == nil ? "Working on your design" : "Building CAD").font(.title2.bold())
                }.foregroundStyle(OutpacePalette.teal)
                if let concept {
                    Text(concept.name).font(.headline)
                    if let scene = concept.useView { InUsePicture(scene:scene) }
                    else if let diagram = concept.diagram { PrincipleSketch(principle:diagram.principle) }
                    Text("Concept sketch · CAD will appear here").font(.caption)
                }
                Text(status ?? "Preparing the next step…").foregroundStyle(.secondary)
                Text("You can queue feedback in chat.").font(.callout)
            }.padding(24).frame(maxWidth:660,alignment:.leading).frame(maxWidth:.infinity)
        }
    }
}

struct DesignStart:View {
    let board:ChatDecisions?
    let choice:WorkflowConcept?
    let goal:String
    let concepts:[WorkflowConcept]
    let enabled:Bool
    let reason:String?
    let choose:((WorkflowConcept)->Void)?
    let start,back:()->Void

    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:16) {
                Label("Design · First CAD preview",systemImage:"cube")
                    .foregroundStyle(OutpacePalette.teal).font(.headline)
                Text("Would you like me to design based on the review so far?")
                    .font(.title2.bold()).fixedSize(horizontal:false,vertical:true)
                Text(choice?.name ?? board?.goal ?? goal).font(.headline).textSelection(.enabled)
                if let board {
                    if board.answered.isEmpty,let open=board.current {
                        Text("Still open · "+open.question).font(.callout).foregroundStyle(.secondary)
                        HStack {
                            ForEach(Array(open.choices.prefix(2).enumerated()),id:\.offset) { i,item in
                                VStack {
                                    DecisionSurface {
                                        ChoicePicture(choice:item,opener:board.isCanOpener,index:i).frame(height:110)
                                    }
                                    Text(item.title).font(.caption)
                                }
                            }
                        }
                        Text("Concept sketches · No choice confirmed").font(.caption).foregroundStyle(.secondary)
                    } else {DecisionContext(board:board)}
                    let picked=board.answered.compactMap(\.selectedTitle)
                    if !picked.isEmpty {
                        Text(picked.joined(separator:"  ·  ")).font(.callout).textSelection(.enabled)
                    }
                } else if let choice {
                    ConceptSummary(concept:choice,item:nil)
                } else if !concepts.isEmpty {
                    Text("No option selected. I’ll use a provisional direction for the first draft.")
                        .font(.callout).foregroundStyle(.secondary)
                    HStack(alignment:.top) {
                        ForEach(Array(concepts.prefix(2))) { item in
                            Button { choose?(item) } label: {
                                VStack {
                                    if let view=item.useView {
                                        InUsePicture(scene:view)
                                    } else if let d=item.diagram,d.principle != "other" {
                                        PrincipleSketch(principle:d.principle)
                                    }
                                    Label(item.name,systemImage:"arrow.right.circle").font(.headline)
                                        .foregroundStyle(OutpacePalette.teal)
                                }.frame(maxWidth:.infinity).contentShape(Rectangle())
                            }.buttonStyle(.plain).disabled(choose == nil)
                        }
                    }
                }
                Text("I’ll label assumptions and leave the model in preview. You can change it before applying.")
                    .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                ViewThatFits(in:.horizontal) {
                    HStack(spacing:12) { actions }
                    VStack(alignment:.leading,spacing:8) { actions }
                }
                if let reason {Text(reason).font(.callout).foregroundStyle(.orange)}
            }.frame(maxWidth:620,alignment:.leading).padding(24).frame(maxWidth:.infinity)
        }.frame(maxWidth:.infinity,maxHeight:.infinity)
    }

    @ViewBuilder private var actions:some View {
        Button("Yes, start designing",systemImage:"cube",action:start)
            .buttonStyle(.borderedProminent).disabled(!enabled).accessibilityIdentifier("start-first-draft")
        Button("Back to review",action:back)
    }
}
