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

/// A single, live next step. Navigation never sends a message or approves geometry.
struct ChatGuide:View {
    @ObservedObject var chat:CADChatState
    let agent:Bool
    let doc:WorkflowDocument
    let visibleRun:String?
    let inDesign:Bool
    let enabled:Bool
    let advance:((IntakeTask)->Void)?
    let open:(WorkflowTab)->Void
    let view:(String,CADIteration?)->Void

    private var history:CADChatHistory {chat.history}
    private var recent:[CADIteration] {
        history.messages.reversed().prefix(while:{$0.role != "user"}).compactMap(\.iteration)
    }

    @ViewBuilder private func card<Actions:View>(_ title:String,_ detail:String,
                                               @ViewBuilder actions:()->Actions) -> some View {
        VStack(alignment:.leading,spacing:5) {
            Text(title).font(.callout.weight(.semibold)).foregroundStyle(OutpacePalette.teal)
            Text(detail).font(.callout).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
            HStack(spacing:8) {actions()}.controlSize(.small)
        }.padding(11).frame(maxWidth:.infinity,alignment:.leading)
            .background(OutpacePalette.teal.opacity(0.08))
            .accessibilityIdentifier("chat-next-step")
    }

    var body:some View {
        if chat.running {
            if chat.progress.hasPreview,let option=history.options.first {
                card("Design · CAD preview available",option.label) {
                    Button("Inspect preview"){view(option.id,nil)}
                    Text("Queue feedback below.").font(.caption).foregroundStyle(.secondary)
                }
            } else if let step=recent.first {
                card("CAD checkpoint \(recent.count) · In progress",checkpoint(step)) {
                    if visibleRun != step.id {Button("See preview") {view(step.id,step)}}
                    Text("Queue feedback below.").font(.caption).foregroundStyle(.secondary)
                }
            } else if chat.intakeTask == .concepts {
                if let review=doc.review {
                    card("Options · Comparison saved",review.concepts.map(\.name).joined(separator:" or ")) {
                        Button("View comparison"){open(.concepts)}
                    }
                } else {
                    card("Options · Comparing two ideas",chat.progress.milestone ?? "I’ll show what each approach gives up and flag assumptions.") {}
                }
            } else if chat.intakeTask == .draft {
                card("Design · Building the first preview",chat.progress.milestone ?? "I’ll show the geometry here as it’s built. You can queue changes below.") {}
            } else if chat.progress.activity != nil && !chat.progress.savedBrief {
                EmptyView()
            } else if let milestone=chat.progress.milestone {
                card("In progress",milestone) {
                    if chat.progress.savedBrief {Button("Environment"){open(.brief)}}
                    Text("Queue a change below.").font(.caption).foregroundStyle(.secondary)
                }
            } else if history.revision == nil && history.options.isEmpty {
                card("Reviewing your request","I’ll show decisions and previews here. You can queue a change while I work.") {}
            }
        } else if !history.queue.isEmpty {
            EmptyView()
        } else if let choice=history.chosen(in:doc),visibleRun == nil,!doc.evidence.isEmpty {
            card("Design · "+choice.name,"Selected concept. Review the design before generating its CAD.") {
                Button("Open Design"){open(.model)}
                Button("Compare again"){open(.concepts)}
            }
        } else if let option=history.pendingOption(viewing:visibleRun) ?? history.pendingOption(viewing:nil) {
            let note = history.questions?.first != nil ? "An open question needs your answer before Apply." :
                (option.ready ? "Inspect the preview or tell me what to change." : "Review outstanding checks or tell me what to change.")
            card("Design · Preview ready to inspect",note) {
                Button("View design") {view(option.id,nil)}
                Button("Checks") {open(.cad)}
            }
        } else if history.applied != nil && history.revision != nil {
            card("Design · Applied","Review the checks or describe the next change.") {
                Button("Checks") {open(.cad)}
                Button("Exports") {open(.release)}
            }
        } else if let step=recent.first,history.options.isEmpty {
            card("Design · Last checkpoint",checkpoint(step)) {
                Button("View preview") {view(step.id,step)}
            }
        } else if inDesign,advance != nil {
            // The canvas already offers the build action.
            EmptyView()
        } else if let review=doc.review,!doc.reviewNeedsUpdate,history.revision==nil,history.options.isEmpty {
            if let choice=history.chosen(in:doc) {
                card("Design · \(choice.name)","Review this choice and start a CAD preview when you’re ready.") {
                    Button("Open Design"){open(.model)}.buttonStyle(.borderedProminent)
                    Button("Compare again"){open(.concepts)}
                }
            } else {
                card("Options · \(review.concepts.count) to compare","Pick a direction or go straight to a first draft.") {
                    Button("Compare options"){open(.concepts)}.buttonStyle(.borderedProminent)
                    Button("Open Design"){open(.model)}
                }
            }
        } else if agent && history.questions?.first == nil {
            // An ordinary conversation need not enter a design questionnaire.
            EmptyView()
        } else if let advance {
            let decision=ChatDecisions(history,doc)?.current != nil || history.operatingReview?.answer == nil && history.operatingReview != nil
            let next = chat.draft.isEmpty ?
                (decision ? "Answer the question, compare ideas now or start a first draft." :
                "Compare two ideas or go straight to a first draft.") : "Send or clear your draft to continue."
            card("Environment · Review so far",next) {
                Button("Show options now") {advance(.concepts)}.buttonStyle(.borderedProminent)
                    .disabled(!enabled).accessibilityIdentifier("chat-show-options-now")
                Button("Open Design"){open(.model)}
            }
        }
    }

    private func checkpoint(_ step:CADIteration)->String {
        if step.phase=="fit" || step.interference_count>0 {
            let count=step.interference_count
            let previous=recent.dropFirst().first(where:{$0.phase=="fit" || $0.interference_count>0})
            if let previous,previous.interference_count != count {
                return "Solid overlaps changed from \(previous.interference_count) to \(count). \(step.label)"
            }
            return "\(step.solids) solids · \(count) overlaps measured. \(step.label)"
        }
        return "\(step.label) · \(step.solids) solids"
    }
}
