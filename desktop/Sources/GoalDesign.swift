import SwiftUI
import AppKit

struct ProductGoal: Codable, Equatable {
    var outcome = ""
    var test = ""
    var required = false
}

struct GoalBrief: Codable, Equatable {
    var mission = ""
    var objectives = [ProductGoal()]
    var choice = ""

    var valid: Bool {
        !mission.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty && mission.unicodeScalars.count <= 600 &&
        choice.unicodeScalars.count <= 300 && (1...10).contains(objectives.count) &&
        objectives.allSatisfy { !$0.outcome.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty &&
            $0.outcome.unicodeScalars.count <= 220 && $0.test.unicodeScalars.count <= 220 }
    }

    var packet: JSONObject {
        ["mission":mission, "objectives":objectives.map { ["outcome":$0.outcome, "test":$0.test, "required":$0.required] as JSONObject }, "choice":choice]
    }

    var chatRequest: String {
        // The complete ranked plan is also sent as structured context.
        let text=summary.utf8.count <= 3850 ? summary : mission
        return text+"\n\nCompare design options against these goals."
    }

    var summary: String {
        ([mission] + objectives.enumerated().map { i, row in
            "\(i+1). \(row.outcome)" + (row.required ? " (required)" : "") + (row.test.isEmpty ? "" : " · \(row.test)")
        } + (choice.isEmpty ? [] : ["Preferred direction · "+choice])).joined(separator:"\n")
    }
}

struct GoalEvidence: Codable {
    var rank: Int
    var outcome, status, test: String
    var required: Bool
    var details: [String]
}

struct GoalReview: Codable {
    struct Flag: Codable, Identifiable {
        let id, kind: String
        let diameter_mm, bore_mm, center_material_mm, distance_to_bore_mm: Double
        let entry, point: [Double]
        var title: String {
            let display = DisplayUnits.preferred
            let hole = "Ø\(display.number(diameter_mm)) → Ø\(display.length(bore_mm))"
            return kind == "open_into_bore" ? "\(id)  ·  \(hole)  ·  Open" :
                "\(id)  ·  \(hole)  ·  \(display.length(center_material_mm)) of material"
        }
    }
    struct Access: Codable { let status: String; let scope: String }
    struct Overlay: Codable { let unmatched_fraction: Double; let scope: String; let view:String }
    let run, scope, proposal: String
    let flags: [Flag]
    let threshold: Double
    let partial: Bool
    let access: Access?
    let overlay: Overlay?
    var turn: String?
}

private func goalMM(_ value:Double) -> String {
    value.formatted(.number.precision(.fractionLength(0...3)))
}

enum GoalTask: String {
    case discover, plan, compare, build, test, revise, make
}

enum GoalArea: String, CaseIterable, Identifiable {
    case goals = "Goals", options = "Options", pages = "Mark up", test = "Test", output = "Deliver"
    var id: String { rawValue }
    var icon: String {
        switch self {
        case .goals: return "target"
        case .options: return "rectangle.split.2x1"
        case .pages: return "pencil.tip"
        case .test: return "checkmark.shield"
        case .output: return "shippingbox"
        }
    }
}

struct GoalStudio: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var chat: CADChatState
    @ObservedObject var workflow: WorkflowState
    let provider: CADChatProvider
    let model: String
    let visible: String?
    let open: (String) -> Void
    let section: (WorkflowTab) -> Void
    let sketch: (() -> Void)?
    let environment: (() -> Void)?
    @Environment(\.dismiss) private var dismiss
    @State private var openingReview = false
    let current: ReviewItem?
    @State private var plan: GoalBrief
    @State private var area: GoalArea
    @State private var note = ""
    @State private var problem = ""
    @State private var scenario = "Geometry & fit"
    private let chooseConcept: ((WorkflowConcept)->Void)?
    private let key: CADProjectKey
    private let scenarios = ["Geometry & fit","Tool access","Motion & clearance","Strength","Thermal","Throughput"]
    init(chat:CADChatState,workflow:WorkflowState,provider:CADChatProvider,model:String,visible:String?,
         current:ReviewItem?=nil,area:GoalArea,open:@escaping (String)->Void,section:@escaping (WorkflowTab)->Void,sketch:(()->Void)?, environment:(()->Void)? = nil,chooseConcept:((WorkflowConcept)->Void)?=nil) {
        self.chooseConcept=chooseConcept
        self.environment = environment
        self.current=current; self.chat=chat; self.workflow=workflow; self.provider=provider; self.model=model; self.visible=visible
        self.open=open;self.section=section;self.sketch=sketch;key=chat.history.key
        var initial=chat.history.goalBrief ?? GoalBrief()
        if chat.history.goalBrief == nil {
            initial.mission=String((chat.draft.isEmpty ? workflow.document.notes : chat.draft).prefix(600))
        }
        _plan=State(initialValue:initial)
        _area=State(initialValue:area)
    }
    private var locked:Bool { chat.running || !chat.history.queue.isEmpty || workflow.busy || chat.history.key != key }
    private var needsEnvironment: Bool {
        if provider == .codex && chat.history.mode == .agent {return false}
        let history = chat.history
        if plan != history.goalBrief { return history.revision == nil }
        if let review = history.operatingReview {
            return review.answer == nil || review.brief_version != workflow.document.brief_version
        }
        return history.revision == nil && history.options.isEmpty && history.flowStudies?.isEmpty != false
    }
    private func save() -> Bool {
        guard plan.valid else { problem="Enter the mission and each objective. Use up to 600 characters for the mission, 220 per objective or test and 300 for the direction.";return false }
        guard chat.saveGoals(plan) else { problem=chat.error ?? "Wait for the current chat turn to finish.";return false }
        problem=""
        return true
    }
    private func launch(_ task:GoalTask,_ message:String,additional:String="") {
        guard !locked else { return }
        if task != .plan && !save() { area = .goals; return }
        let text=[message,additional,note].filter{ !$0.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty }.joined(separator:"\n")
        guard chat.goalTurn(task,text:text,provider:provider,model:model,viewing:visible) else {
            problem=chat.error ?? "Check your chat account or finish the current turn.";return
        }
        dismiss()
    }
    var body: some View {
        VStack(alignment:.leading, spacing:0) {
            HStack {
                Image(systemName:"target").font(.title).foregroundStyle(Color.accentColor)
                VStack(alignment:.leading) {
                    Text("Goal Based Design").font(.title2.bold())
                    Text(chat.history.displayName).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Close"){dismiss()}.keyboardShortcut(.cancelAction)
                Button("Save goals") { if save() { dismiss() } }.disabled(locked || !plan.valid)
            }.padding(18)
            Divider()
            HStack(alignment:.top,spacing:0) {
                VStack(alignment:.leading,spacing:5) {
                    ForEach(GoalArea.allCases) { item in
                        Button { area=item;problem="" } label: {
                            Label(item.rawValue,systemImage:item.icon)
                                .frame(maxWidth:.infinity,alignment:.leading).padding(.horizontal,10).padding(.vertical,8)
                                .background(area==item ? Color.accentColor.opacity(0.15) : Color.clear, in:RoundedRectangle(cornerRadius:7))
                        }.buttonStyle(.plain).fontWeight(area==item ? .semibold : .regular)
                    }
                    Spacer()
                    Text("Changes stay in preview until you apply an option.").font(.caption).foregroundStyle(.secondary)
                }.padding(12).frame(width:152).background(.quaternary.opacity(0.4))
                Divider()
                VStack(alignment:.leading,spacing:12) {
                    ZStack {
                        GoalPages(workflow:workflow,comment:$note,sketch:sketch.map { action in
                            { if plan.valid && !save(){return}; dismiss(); DispatchQueue.main.async { action() } }
                        },submit:{ text in launch(.revise,text) },canSend:plan.valid && !locked)
                        .opacity(area == .pages ? 1 : 0).allowsHitTesting(area == .pages).accessibilityHidden(area != .pages)
                        if area != .pages { ScrollView {
                            VStack(alignment:.leading,spacing:14) {
                                switch area {
                                case .goals: priorities
                                case .options: choices
                                case .test: tests
                                case .output: results
                                case .pages: EmptyView()
                                }
                            }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,7)
                        } }
                    }
                    if !problem.isEmpty {Text(problem).foregroundStyle(.red).textSelection(.enabled)}
                    Divider()
                    TextField("Comment or change request for chat",text:$note,axis:.vertical)
                        .lineLimit(2...6).textFieldStyle(.roundedBorder)
                    HStack {
                        if area == .goals {
                            Button("Suggest priorities") {
                                launch(.plan,"Propose ranked outcomes, hard limits and explicit acceptance tests for this product. Ask about the most important tradeoff.",additional:plan.summary)
                            }.disabled(plan.mission.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                        }
                        if area == .test {
                            Button("Run test in chat") { runTest() }.buttonStyle(.borderedProminent)
                        } else if area == .output {
                            Button("Prepare handoff") {
                                launch(.test,"Review this design against my goals. Summarize blockers, report the tests and assumptions, and prepare available CAD, drawing and BOM outputs. Do not apply or publish.")
                            }
                        }
                        Spacer()
                        if needsEnvironment && (area == .goals || area == .options) {
                            if let environment, plan == chat.history.goalBrief,
                               chat.history.operatingReview?.brief_version == workflow.document.brief_version {
                                Button("Review decision") { dismiss(); environment() }.buttonStyle(.borderedProminent)
                            } else {
                                Button("Check environment") {
                                    launch(.discover,"Check the operating environment and the decision that most affects this design.")
                                }.buttonStyle(.borderedProminent)
                            }
                        } else if area == .goals || area == .options {
                            Button("Generate comparisons") { launch(.compare,"Compare two distinct options under these ranked goals. Show the tradeoffs and tests, and stage editable previews when the brief is sufficient.") }
                        }
                        if area != .pages && !needsEnvironment {
                            Button("Generate CAD") { launch(.build,"Build the preferred design against my ranked objectives. Verify the result and stage a reversible preview.") }
                                .buttonStyle(.borderedProminent)
                        }
                    }.disabled(locked)
                }.padding(18)
            }
        }.frame(minWidth:830,idealWidth:940,maxWidth:1200,minHeight:580,idealHeight:680,maxHeight:960)
        .background(Color(nsColor:.windowBackgroundColor))
        .onChange(of:chat.history.key) { _,value in if value != key {dismiss()} }
    }

    private var priorities:some View {
        Group {
            Text("What must this product accomplish?").font(.title3.bold())
            TextField("Who uses it, under what conditions, and what should happen?",text:$plan.mission,axis:.vertical)
                .lineLimit(2...4).textFieldStyle(.roundedBorder)
            if let proposed=chat.history.proposedGoals {
                VStack(alignment:.leading,spacing:7) {
                    Label("Suggested priorities · review before saving",systemImage:"sparkles").font(.headline)
                    Text(proposed.summary).font(.callout).textSelection(.enabled)
                    HStack {
                        Button("Use as draft"){ plan=proposed }
                        Button("Dismiss suggestion"){chat.clearGoalProposal()}
                    }
                }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(Color.accentColor.opacity(0.08),in:RoundedRectangle(cornerRadius:10))
            }
            Text("Rank objectives by importance").font(.headline)
            Text("Required limits must all pass. Use the order to settle tradeoffs among feasible designs.").foregroundStyle(.secondary)
            ForEach(plan.objectives.indices,id:\.self) { i in
                HStack(alignment:.top,spacing:10) {
                    Text("\(i+1)").font(.headline).frame(width:26,height:26).background(Color.accentColor.opacity(0.14),in:Circle())
                    VStack(alignment:.leading,spacing:6) {
                        TextField("Outcome, such as fitting a specific envelope",text:$plan.objectives[i].outcome,axis:.vertical)
                        TextField("How to test it, including units and limits",text:$plan.objectives[i].test,axis:.vertical)
                        Toggle("Required",isOn:$plan.objectives[i].required).toggleStyle(.checkbox).font(.caption)
                    }.textFieldStyle(.roundedBorder)
                    VStack {
                        Button { if i>0 {plan.objectives.swapAt(i,i-1)} } label:{Image(systemName:"chevron.up")}.disabled(i==0).help("Higher priority")
                        Button { if i+1<plan.objectives.count {plan.objectives.swapAt(i,i+1)} } label:{Image(systemName:"chevron.down")}.disabled(i+1==plan.objectives.count).help("Lower priority")
                    }.controlSize(.small)
                    Button {plan.objectives.remove(at:i)} label:{Image(systemName:"minus.circle")}
                        .buttonStyle(.borderless).disabled(plan.objectives.count<=1).help("Remove objective")
                }.padding(10).background(.quaternary,in:RoundedRectangle(cornerRadius:10))
            }
            HStack {
                Button("Add objective",systemImage:"plus"){plan.objectives.append(ProductGoal())}.disabled(plan.objectives.count>=10)
                if chat.history.goalBrief != nil {
                    Button("Clear saved goals",role:.destructive) {
                        if chat.saveGoals(nil){plan=GoalBrief()}
                    }.disabled(locked)
                }
            }
            TextField("Preferred direction or non-negotiable choice",text:$plan.choice,axis:.vertical).textFieldStyle(.roundedBorder)
        }
    }

    @ViewBuilder private var choices:some View {
        Text("Compare directions").font(.title3.bold())
        if let review=workflow.document.review {
            if workflow.document.reviewNeedsUpdate {
                Text("These concepts use an earlier brief.").foregroundStyle(.orange)
                if needsEnvironment {
                    Button("Recheck environment") {
                        launch(.discover,"Review the current operating conditions and the next decision.")
                    }.disabled(locked)
                } else {
                    Button("Refresh comparison") {
                        launch(.compare,"Update the saved concepts against the latest brief and show the tradeoffs.")
                    }.disabled(locked)
                }
            }
            ForEach(review.concepts) { concept in
                GroupBox {
                    VStack(alignment:.leading,spacing:6) {
                        ConceptSummary(concept:concept,item:nil)
                        if let chooseConcept {
                            Button("Select design") { dismiss(); chooseConcept(concept) }
                                .disabled(!chat.canChooseConcept || workflow.busy || chat.history.key != key || workflow.document.reviewNeedsUpdate)
                        } else {
                            Button("Prefer this direction") {plan.choice=String(concept.name.prefix(300))}
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                } label:{ Text(concept.name).font(.headline) }
            }
        }
        if chat.history.options.isEmpty && (workflow.document.review?.concepts.isEmpty ?? true) {
            Text("Compare options to see alternate designs, their compromises and which goals each meets.").foregroundStyle(.secondary)
        }
        if !plan.choice.isEmpty { Label("Preferred direction · "+plan.choice,systemImage:"checkmark.circle") }
        ForEach(chat.history.options) { option in
            VStack(alignment:.leading,spacing:9) {
                HStack {
                    Text(option.label).font(.headline)
                    Spacer()
                    Text(goalMM(option.mass_g)+" g").monospacedDigit()
                }
                if option.ranked_goals != plan {
                    Label("Recheck this preview against the current priorities",systemImage:"arrow.clockwise").foregroundStyle(.orange)
                }
                ForEach(option.goal_evidence ?? [],id:\.rank) { row in
                    VStack(alignment:.leading,spacing:2){
                        HStack {
                            Text("\(row.rank)  \(row.outcome)"+(row.required ? " · Required":""))
                            Spacer()
                            Text(row.status.capitalized).foregroundStyle(row.status=="passed" ? Color.green : Color.orange)
                        }
                        Text(row.details.isEmpty ? "Needs evidence · "+row.test : row.details.joined(separator:" · ")).font(.caption).foregroundStyle(.secondary)
                    }
                }
                if let pros=option.tradeoffs?.pros {ForEach(pros,id:\.self){ Label($0,systemImage:"plus.circle") }}
                if let cons=option.tradeoffs?.cons {ForEach(cons,id:\.self){ Label($0,systemImage:"minus.circle") }}
                if let problem=option.review_unavailable {Text(problem).foregroundStyle(.orange)}
                if let review=option.geometry_review { inspection(review,turn:chat.history.proposalTurn) }
                HStack {
                    Button("View CAD"){dismiss();open(option.id)}
                    Button("Select design"){dismiss();open(option.id)}
                    Spacer()
                    Button("Revise this option"){
                        guard save() else {return}
                        let task="Revise the preview “"+option.label+"” against my goals. Keep the existing design outside this change. "+note
                        if chat.goalTurn(.revise,text:task,provider:provider,model:model,viewing:option.id){ dismiss() }
                        else {problem=chat.error ?? "Could not start a design turn."}
                    }.disabled(locked || note.isEmpty || chat.history.applied != nil)
                }
            }.padding(14).background(.quaternary,in:RoundedRectangle(cornerRadius:12))
        }
    }

    @ViewBuilder private func inspection(_ r:GoalReview,turn:String?)->some View {
        VStack(alignment:.leading,spacing:8) {
            Text("Section review · XZ / YZ / XY").font(.headline)
            if let url=chat.reviewImage(turn:turn,run:r.run),let im=NSImage(contentsOf:url) {
                Button { NSWorkspace.shared.open(url) } label:{
                    Image(nsImage:im).resizable().scaledToFit().frame(maxHeight:205)
                }.buttonStyle(.plain).help("Open marked views")
            }
            if r.flags.isEmpty {Text("No flagged openings in the sampled sections.").foregroundStyle(.secondary)}
            ForEach(r.flags){flag in
                HStack{
                    VStack(alignment:.leading) {
                        Label(flag.title,systemImage:"exclamationmark.triangle").foregroundStyle(.orange)
                        Text("Location in "+measures.symbol+" · "+flag.point.map(measures.number).joined(separator:", ")).font(.caption).textSelection(.enabled)
                    }
                    Spacer()
                    Button("Review in chat"){
                        let request="Review \(flag.title) near \(flag.point.map(goalMM).joined(separator:", ")) mm in this CAD. Check whether it is intentional, explain the drawing evidence and stage a corrected preview if needed. "+note
                        guard save() else {return}
                        if chat.goalTurn(.revise,text:request,provider:provider,model:model,viewing:r.run) {dismiss()}
                        else { problem=chat.error ?? "Unable to start review." }
                    }.disabled(locked)
                }
            }
            if let access=r.access {Text("Tool access · "+access.status.capitalized+" · "+access.scope)}
            if let overlay=r.overlay {
                Text("\(overlay.view) · \(goalMM(100*overlay.unmatched_fraction))% of sampled silhouette edges away from drawing ink")
                if let url=chat.reviewImage(turn:turn,run:r.run,overlay:true),let image=NSImage(contentsOf:url) {
                    Button {NSWorkspace.shared.open(url)} label:{ Image(nsImage:image).resizable().scaledToFit().frame(maxHeight:245) }.buttonStyle(.plain)
                }
                Text(overlay.scope).font(.caption)
            }
            Text((r.partial ? "Partial coverage. " : "")+r.scope).font(.caption).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private var tests:some View {
        Text("Test a design").font(.title3.bold())
        Text("Select the visible design, describe operating conditions and choose a test. Chat will ask for missing inputs.").foregroundStyle(.secondary)
        Picker("Test",selection:$scenario) {ForEach(scenarios,id:\.self) {Text($0).tag($0)}}
        Text(testBrief).padding(12).frame(maxWidth:.infinity,alignment:.leading).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
        if let reviewed=chat.history.lastReview,reviewed.run==visible {
            inspection(reviewed,turn:reviewed.turn)
        } else if let option=chat.history.options.first(where:{$0.id==visible}),let report=option.geometry_review {
            inspection(report,turn:chat.history.proposalTurn)
        }
        if let checks=chat.history.options.first(where:{$0.id==visible})?.brief_checks?.checks {
            ForEach(checks.indices,id:\.self){ i in
                let check=checks[i]
                Text(check.label+" · "+check.status.capitalized).font(.headline)
                Text(check.detail).textSelection(.enabled)
            }
        }
        HStack {
            Button("Open engineering checks"){dismiss();section(.cad)}
            Button("Review bore openings…") {openingReview=true}
                .sheet(isPresented:$openingReview) { OpeningReview(current:current) }
        }
    }
    private var testBrief:String {
        switch scenario {
        case "Tool access":return "Sweep a cylindrical tool through the intended approach. Specify its diameter, starting coordinates, direction and travel in millimeters."
        case "Motion & clearance":return "Check a joint or moving component through its travel. Specify the range, offsets and minimum clearance."
        case "Strength":return "Estimate deformation and stress using a structural case. Specify material, supports, forces and acceptable deflection."
        case "Thermal":return "Estimate temperatures with a thermal case. Specify heat sources, cooling, materials and maximum temperature."
        case "Throughput":return "Compare service rates, buffers and interruption sensitivity in a flow study. Specify the cycle, demand and available space."
        default:return "Inspect the selected STEP for openings and thin partitions, and review fit and interference. Overlay a supplied drawing view when available."
        }
    }
    private func runTest(){
        launch(.test,"Test the current design. "+testBrief+" Use measured inputs and the relevant simulation tool. Report assumptions, failed goals and untested cases. Ask for missing inputs first. Do not create a replacement design.")
    }

    @ViewBuilder private var results:some View {
        Text("Design handoff").font(.title3.bold())
        Text("Review the approved revision before using files. A preview still needs your decision.").foregroundStyle(.secondary)
        Text(plan.summary).textSelection(.enabled)
        ForEach(chat.history.options){option in
            Text((option.id==chat.history.applied ? "Applied · " : "Preview · ")+option.label)
            if let state=option.brief_checks {Text("Brief checks · "+state.status.capitalized).font(.caption)}
        }
        Button("Copy design summary",systemImage:"doc.on.doc"){
            let options=chat.history.options.map { op in
                let lines=(op.goal_evidence ?? []).map { "\($0.rank) \($0.outcome) · \($0.status) · "+$0.details.joined(separator:" / ") }
                let warnings=(op.geometry_review?.flags ?? []).map(\.title)
                return ([op.label+" · "+(op.id==chat.history.applied ? "applied":"preview")]+lines+warnings).joined(separator:"\n")
            }
            putOnClipboard(([plan.summary]+options).joined(separator:"\n\n"))
        }
        HStack {
            Button("Files & exports",systemImage:"shippingbox"){ dismiss();section(.release) }
            Button("Parts & cost",systemImage:"list.bullet"){ dismiss();section(.parts) }
            Button("Revision history",systemImage:"clock"){ dismiss();section(.history) }
        }
    }
}
