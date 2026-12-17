import SwiftUI

/// The app renders bounded data, never provider-supplied drawing code.
struct OperatingReview: Codable, Equatable {
    struct Limit: Codable, Equatable {
        let label, kind, basis, condition: String
        var quote: String?
        var filename: String?
        var page: Int?
        var mm: Double?
        var degrees: Double?
        func value(_ units: DisplayUnits) -> String {
            if let mm { return units.length(mm) }
            if let degrees { return degrees.formatted() + "°" }
            return basis == "unknown" ? "Unknown" : condition
        }
        var source: String {
            if let filename, let page { return "\(filename) · p. \(page)" + (basis == "ocr" ? " · OCR, verify" : "") }
            switch basis {
            case "user": return "Your input"
            case "assumption": return "Assumption"
            case "brief": return "Saved brief · verify"
            default: return "Needs input"
            }
        }
    }
    struct Choice: Codable, Equatable {
        let label, consequence: String
        var view: UseScene? = nil
        var route: Route?
        var focus_step: Int?
        enum Route: String, Codable { case crossing, detour, both }
        var path: Route? {
            if let route { return route }
            // Only migrate known labels on older cards. Do not guess from order or prose.
            switch label.lowercased() {
            case "require the trench route", "require the trench crossing": return .crossing
            case "allow a detour", "require the bump crossing and keep the trench optional": return .detour
            case "require both routes": return .both
            default: return nil
            }
        }
    }
    var view: UseScene? = nil
    var setting: String? = nil
    var interfaces: [String]? = nil
    let job, scene: String
    let steps: [String]
    let limits: [Limit]
    let question: String
    let choices: [Choice]
    var brief_version: Int
    var answer: String?
    var decision: String? {
        guard let answer else { return nil }
        let facts = limits.map { $0.label + " " + $0.value(.metric) + " (" + $0.source + ")" }
        return String(([question, answer, job, setting ?? "", (interfaces ?? []).joined(separator:", ")] + facts)
            .filter { !$0.isEmpty }.joined(separator: "\n").unicodeScalars.prefix(4800))
    }

    // Older studies have no discovery receipt. Only use explicitly labelled values
    // from that project's saved brief. Never infer a field size from the season.
    static func legacy(_ history: CADChatHistory, _ document: WorkflowDocument) -> Self? {
        guard let plan = history.goalBrief, history.flowStudies?.isEmpty == false else { return nil }
        let text = document.notes.isEmpty ? history.brief ?? "" : document.notes
        guard plan.summary.localizedCaseInsensitiveContains("trench"),
              text.localizedCaseInsensitiveContains("trench") else { return nil }
        var items = [Limit]()
        func capture(_ expression: String, _ label: String, _ kind: String, _ condition: String) {
            guard let re=try? NSRegularExpression(pattern:expression,options:.caseInsensitive),
                  let first=re.firstMatch(in:text,range:NSRange(text.startIndex...,in:text)),
                  let r=Range(first.range(at:1),in:text), let value=Double(text[r]), value.isFinite, value>0,
                  let q=Range(first.range,in:text) else {return}
            items.append(Limit(label:label,kind:kind,basis:"brief",condition:condition,
                               quote:String(text[q]),mm:kind=="slope" ? nil:value,degrees:kind=="slope" ? value:nil))
        }
        capture(#"trench opening[^.\n]{0,35}[\d.]+ mm wide by ([\d.]+) mm tall"#,"Trench height","height","Check the loaded robot and allow for tolerances.")
        capture(#"trench opening[^\d\n]{0,35}([\d.]+) mm wide"#,"Opening width","width","Check bumpers and alignment.")
        capture(#"([\d.]+) mm FUEL sphere"#,"Ball diameter","diameter","Check the feed path with worn balls.")
        capture(#"BUMP has ([\d.]+)°"#,"Ramp","slope","Test traction and ground clearance.")
        capture(#"HUB front lip[^\d\n]{0,30}([\d.]+) mm"#,"Hub lip","target_height","Check the scoring path.")
        return Self(job:plan.mission,scene:"robot_field",steps:["Collect","Cross the field","Score"],
            limits:items,question:"Does the robot need to fit under the trench?",
            choices:[Choice(label:"Require the trench route",consequence:"Keep the robot low, including its load.",route:.crossing),
                     Choice(label:"Allow a detour",consequence:"Make room for more balls. Check traction and trip time.",route:.detour)],
            brief_version:document.brief_version)
    }
}

struct OperatingCard: View {
    @ObservedObject var chat: CADChatState
    let report: OperatingReview
    let canGenerate: Bool
    let stale: Bool
    let submit: (String) -> Void
    let refresh: (String) -> Void
    let previousChoice: String?
    var compare: (() -> Void)?
    @Binding var picked: String?
    @Binding var custom: String
    @Binding var overview: Bool
    let examples: RouteExamples?
    let displayed: ([String:String]?) -> Void

    private var diagramState: [String:String] {
        let choice = overview ? nil : report.choices.first { $0.label==selection }
        var info = ["selected":choice?.label ?? "", "units":units.rawValue]
        if let path = choice?.path {
            info["route"] = path.rawValue
            if let examples,examples.matches(report) {
                info["layout"] = path == .detour ? examples.high.id : examples.low.id
            }
        }
        return info
    }
    @AppStorage(DisplayUnits.key) private var units = DisplayUnits.metric
    private var selection: String {
        let input = custom.trimmingCharacters(in: .whitespacesAndNewlines)
        if !input.isEmpty { return input }
        if let chosen = picked ?? report.answer { return chosen }
        return report.choices.first { $0.label == previousChoice }?.label ?? ""
    }
    private var accent: Color { OutpacePalette.teal }

    private var recheck: some View {
        Button("Recheck environment",systemImage:"arrow.clockwise") { refresh(selection) }
            .buttonStyle(.borderedProminent)
            .disabled(!canGenerate)
            .help("Review current goals and references with the selected model")
            .accessibilityIdentifier("recheck-environment")
    }

    var body: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:15) {
                HStack {
                    Label("Environment",systemImage:"map").font(.title3.bold())
                    Spacer()
                    if report.choices.contains(where: { $0.label == selection }) {
                        Button(overview ? "Show choice" : (report.scene == "robot_field" ? "Field overview" : "Overview")) {
                            overview.toggle()
                        }
                    }
                    if !stale {
                        Button("Recheck",systemImage:"arrow.clockwise") { refresh(selection) }
                            .disabled(!canGenerate).help("Read the current goals and references again")
                    }
                }
                if stale {
                    VStack(alignment:.leading,spacing:8) {
                        Label("The project changed since this review.", systemImage:"exclamationmark.triangle")
                            .font(.headline).foregroundStyle(.orange)
                        Text("You can still pick a direction. Check the latest brief and references before generating comparisons.")
                            .font(.callout).fixedSize(horizontal:false,vertical:true)
                        recheck
                    }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
                        .background(.orange.opacity(0.09),in:RoundedRectangle(cornerRadius:10))
                }
                EnvironmentDescription(report:report)
                OperatingScene(report:report,selection:overview ? "" : selection,examples:examples)
                    .onChange(of:diagramState,initial:true) { _, value in displayed(value) }
                    .onDisappear { displayed(nil) }
                Text(report.question).font(.title3.bold()).fixedSize(horizontal:false,vertical:true)
                VStack(spacing:7) {
                    ForEach(report.choices.indices,id:\.self) { i in
                        let choice=report.choices[i]
                        let selected=selection==choice.label
                        Button {
                            overview=false
                            picked=choice.label
                            custom=""
                        } label: {
                            HStack(spacing:12) {
                                Image(systemName:selected ? "checkmark.circle.fill":"circle")
                                    .foregroundStyle(selected ? accent:.secondary)
                                VStack(alignment:.leading,spacing:3) {
                                    HStack {
                                        Text(choice.label).font(.body.weight(.semibold))
                                        if choice.label == report.answer {
                                            Text("Saved").font(.caption.bold()).foregroundStyle(.secondary)
                                        } else if selected {
                                            Text("Preview").font(.caption.bold()).foregroundStyle(accent)
                                        }
                                    }
                                    Text(choice.consequence).font(.callout).foregroundStyle(.secondary)
                                }.fixedSize(horizontal:false,vertical:true)
                                Spacer(minLength:0)
                            }.padding(12)
                            .background(selected ? accent.opacity(0.1):Color.white.opacity(0.035),in:RoundedRectangle(cornerRadius:10))
                            .overlay { RoundedRectangle(cornerRadius:10).stroke(selected ? accent:Color.white.opacity(0.13)) }
                            .contentShape(Rectangle())
                        }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : []).accessibilityIdentifier("operating-choice-\(i)")
                    }
                }
                MultilineEntry(title:"Or give your own direction",text:$custom)
                    .onChange(of:custom) { _, text in
                        if !text.isEmpty { overview = false; picked = nil }
                    }
                if !canGenerate {
                    VStack(alignment:.leading,spacing:7) {
                        if !chat.history.queue.isEmpty {
                            Label(chat.queuePaused ? "Chat is paused. Preview either choice now." : "Chat has pending messages. You can still preview either choice.",systemImage:"bubble.left")
                                .font(.headline)
                            Text("To generate comparisons, resume the queue or edit the queued message to return it to Chat without sending.")
                                .fixedSize(horizontal:false,vertical:true)
                            ChatQueueBar(chat:chat,expanded:true)
                        } else {
                            Label(chat.running ? "Preview either choice while Chat finishes." : "Preview either choice. Finish the current operation before generating comparisons.",systemImage:"info.circle")
                        }
                    }.font(.callout).padding(10).frame(maxWidth:.infinity,alignment:.leading)
                    .background(accent.opacity(0.09),in:RoundedRectangle(cornerRadius:9))
                }
                HStack {
                    if let compare {Button("View saved comparison",action:compare)}
                    Spacer()
                    if stale {
                        recheck.controlSize(.large)
                    } else {
                        Button("Generate comparisons") { submit(selection) }
                            .disabled(!canGenerate || selection.isEmpty || selection.utf8.count>2600)
                            .buttonStyle(.borderedProminent).controlSize(.large)
                            .accessibilityIdentifier("generate-after-choice")
                    }
                }
                if custom.utf8.count > 2600 {
                    Text("Direction exceeds 2,600 UTF-8 bytes. Shorten it before sending.").foregroundStyle(.orange)
                }
            }.padding(20).frame(maxWidth:940).textSelection(.enabled)
        }
        .frame(maxWidth:.infinity,maxHeight:.infinity)
        .background(OutpacePalette.surface)
    }
}
