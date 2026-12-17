import SwiftUI

/// A read-only projection of early design conversations. No synthetic measurements,
/// defaults or edits to the brief. Current structured decisions take precedence.
struct ChatDecisions: Equatable {
    struct Choice: Equatable {
        let title, detail, response:String
        let recommended:Bool
        let drawing:String?
        var view: UseScene?
        var marks:[CADDesignQuestion.Mark]?
        init(_ raw:String, recommended:Bool=false, drawing:String?=nil) {
            let clean=ChatDecisions.clean(raw)
            let mark=" (recommended)"
            self.recommended=recommended || clean.localizedCaseInsensitiveContains(mark)
            self.drawing=drawing
            let plain=clean.replacingOccurrences(of:mark,with:"",options:.caseInsensitive)
            let divider=[" — "," – "," - ",": "].compactMap {plain.range(of:$0)}.min {$0.lowerBound < $1.lowerBound}
            if let divider {
                title=String(plain[..<divider.lowerBound])
                let note=plain[divider.upperBound...]
                detail=note.prefix(1).uppercased()+note.dropFirst()
            } else { title=plain; detail="" }
            response=raw.replacingOccurrences(of:mark,with:"",options:.caseInsensitive)
        }
    }
    struct Decision:Equatable {
        let question:String
        let choices:[Choice]
        var response:String?
        var structured=false
        var selection:Int? {
            guard let response else {return nil}
            let answer=ChatDecisions.clean(response).lowercased()
            let matches=choices.indices.filter { i in
                let title=choices[i].title.lowercased()
                return answer==title || answer == ChatDecisions.clean(choices[i].response).lowercased() ||
                    [" — "," – "," - "].contains {answer.hasPrefix(title+$0)}
            }
            return matches.count==1 ? matches.first : nil
        }
        var selectedTitle:String? { selection.map {choices[$0].title} ?? response }
        var text:String {
            ([question]+choices.map {($0.recommended ? "Recommended · ":"")+$0.response} +
             [response.map {"Your reply · "+$0} ?? "Open question"]).joined(separator:"\n")
        }
    }
    let goal:String
    let items:[Decision]
    var current:Decision? { items.last.flatMap { $0.response == nil ? $0 : nil } }
    var answered:[Decision] { items.filter { $0.response != nil } }
    var copyText:String { ([goal]+items.map(\.text)).joined(separator:"\n\n") }
    var isCanOpener:Bool {
        goal.localizedCaseInsensitiveContains("can opener") ||
            items.contains {$0.question.localizedCaseInsensitiveContains("can opener")}
    }

    static func structured(_ question:CADDesignQuestion)->Decision {
        let choices=([question.suggestion]+question.alternatives).enumerated().map { i,value in
            var item=Choice(value,recommended:i==0,drawing:question.principles.flatMap {$0.indices.contains(i) ? $0[i] : nil})
            item.view=question.views.flatMap {$0.indices.contains(i) ? $0[i] : nil}
            item.marks=question.diagrams.flatMap {$0.indices.contains(i) ? $0[i] : nil}
            return item
        }
        return Decision(question:question.prompt,choices:choices,structured:true)
    }

    static func clean(_ line:String)->String {
        line.replacingOccurrences(of:"**",with:"").trimmingCharacters(in:.whitespacesAndNewlines)
    }
    /// Read the application's old rendered decision cards and clearly paired Markdown choices.
    /// Do not turn ordinary lists of parts or tests into design decisions.
    static func parse(_ text:String)->Decision? {
        guard text.utf8.count < 24_000, !text.contains("\u{60}\u{60}\u{60}") else {return nil}
        let lines=text.components(separatedBy:.newlines).map(clean).filter {!$0.isEmpty}
        if let suggestion=lines.firstIndex(where:{$0.hasPrefix("Suggested answer — ")}),suggestion>0 {
            var choices=[Choice(String(lines[suggestion].dropFirst("Suggested answer — ".count)),recommended:true)]
            if let other=lines.last, other.hasPrefix("Other options — ") {
                choices.append(Choice(String(other.dropFirst("Other options — ".count))))
            }
            return Decision(question:lines[suggestion-1],choices:choices,structured:true)
        }
        let bullets=lines.indices.filter {i in ["- ","* ","• "].contains(where:{lines[i].hasPrefix($0)})}
        guard (2...4).contains(bullets.count), let first=bullets.first,
              bullets.last==first+bullets.count-1,
              let question=lines[..<first].last(where:{$0.hasSuffix("?")}),question.count<=280 else {return nil}
        let choices=bullets.map {Choice(String(lines[$0].dropFirst(2)))}
        guard choices.allSatisfy({!$0.title.isEmpty && $0.title.count<=160 && $0.response.utf8.count<=1400}),
              Set(choices.map(\.title)).count==choices.count,
              choices.contains(where:\.recommended) || choices.allSatisfy({!$0.detail.isEmpty}) else {return nil}
        return Decision(question:question,choices:choices)
    }

    init?(_ history:CADChatHistory,_ doc:WorkflowDocument) {
        // Keep full reviews, imported models and CAD previews on their existing work surfaces.
        guard history.revision == nil, history.options.isEmpty, history.flowStudies?.isEmpty != false,
              history.operatingReview == nil, doc.review == nil else {return nil}
        var results=[Decision]()
        let messages=history.messages.filter {$0.iteration==nil && $0.intake==nil}
        for message in messages.suffix(48) {
            if message.role=="user" {
                if let i=results.indices.last,results[i].response==nil {
                    results[i].response=message.text
                }
            } else if message.role=="assistant",let parsed=message.decision.map(Self.structured) ?? Self.parse(message.text) {
                if results.last?.response==nil && !results.isEmpty {results.removeLast()}
                results.append(parsed)
            }
        }
        if let q=doc.decision ?? history.questions?.first {
            if results.last?.response==nil && !results.isEmpty {results.removeLast()}
            results.append(Self.structured(q))
        }
        guard !results.isEmpty else {return nil}
        let lines=doc.notes.components(separatedBy:.newlines).map(Self.clean).filter{!$0.isEmpty}
        let mission=lines.firstIndex(where:{$0.lowercased()=="## goal"}).flatMap {i in
            lines.indices.contains(i+1) && !lines[i+1].hasPrefix("#") ? lines[i+1] : nil
        }
        goal=mission ?? history.goalBrief?.mission ?? messages.first(where:{$0.role=="user"})?.text ?? "Design brief"
        items=results
    }
}

struct DecisionRail:View {
    let board:ChatDecisions
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Label("From CAD Chat",systemImage:"bubble.left").font(.headline)
                Spacer()
                CopyControl("Copy decisions",text:board.copyText)
            }
            Text(board.goal).font(.callout)
            ForEach(board.answered.indices,id:\.self) {i in
                let row=board.answered[i]
                Divider()
                Label(row.selectedTitle ?? "",systemImage:row.selection != nil ? "checkmark.circle.fill":"bubble.left")
                    .font(.headline).foregroundStyle(OutpacePalette.teal)
                if let index=row.selection,!row.choices[index].detail.isEmpty {
                    Text(row.choices[index].detail).font(.callout).foregroundStyle(.secondary)
                }
            }
            if let current=board.current {
                Divider()
                Label("Open question",systemImage:"circle.dashed").font(.headline).foregroundStyle(.orange)
                Text(current.question).font(.callout)
            }
        }.fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
    }
}

struct DecisionBoard:View {
    let board:ChatDecisions
    let environment:Bool
    var canSend=false
    var finish:(()->Void)?
    var switchPanel:(()->Void)?
    var submit:((ChatDecisions.Decision,Int)->Void)?
    @State private var preview:Int?
    private var teal:Color {OutpacePalette.teal}

    var body:some View {
        VStack(alignment:.leading,spacing:16) {
            if let switchPanel {
                HStack {
                    Label(environment ? "Environment" : "Compare options",systemImage:environment ? "map":"square.on.square")
                        .font(.title2.bold())
                    Spacer()
                    Button(environment ? "Compare options" : "See environment",action:switchPanel)
                }
            }
            Text("Concept sketches · Not to scale").font(.caption.weight(.semibold)).foregroundStyle(teal)
            if environment {
                Text(board.goal).font(.headline).textSelection(.enabled)
                DecisionContext(board:board)
            }
            if let row=board.current {
                HStack(alignment:.top) {
                    Text(row.question).font(.title3.bold()).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                    Spacer(minLength:4)
                    CopyControl("Copy question and choices",text:row.text)
                }
                cards(row,active:true)
                if let submit {
                    HStack {
                        Text(preview == nil ? "Choose a card to preview your answer." : "Preview only · No answer sent yet.")
                            .font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Button("Send choice",systemImage:"arrow.up.circle.fill") {
                            guard let preview,row.choices.indices.contains(preview) else {return}
                            submit(row,preview)
                        }.buttonStyle(.borderedProminent).disabled(!canSend || preview==nil)
                            .accessibilityIdentifier("send-design-choice")
                    }
                }
            }
            if let finish {
                HStack {
                    Text("Enough detail? Compare two ideas now. Gaps will be labeled.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                    Spacer()
                    Button("Show options now",systemImage:"arrow.right",action:finish)
                        .disabled(!canSend).accessibilityIdentifier("finish-intake")
                }
            }
            if !environment && !board.answered.isEmpty {
                Divider()
                Text("Previous choices").font(.headline)
                ForEach(Array(board.answered.indices.reversed()),id:\.self) { i in
                    let row=board.answered[i]
                    Text(row.question).font(.body.weight(.medium)).textSelection(.enabled)
                    cards(row,active:false)
                    if row.selection==nil, let answer=row.response {
                        Text("Your reply · "+answer).foregroundStyle(teal).textSelection(.enabled)
                    }
                }
            }
        }.padding(18).frame(maxWidth:.infinity,alignment:.leading)
        .onChange(of:board) { _,_ in preview=nil }
    }

    private func cards(_ row:ChatDecisions.Decision,active:Bool)->some View {
        let height:CGFloat=active && !environment ? 156 : 114
        let columns=Array(repeating:GridItem(.flexible(minimum:135),spacing:12,alignment:.top),
                          count:min(2,row.choices.count))
        return LazyVGrid(columns:columns,spacing:12) {
            ForEach(row.choices.indices,id:\.self) {i in
                let choice=row.choices[i]
                let marked=active ? preview==i : row.selection==i
                let card=VStack(alignment:.leading,spacing:9) {
                    HStack(spacing:6) {
                        if active {
                            Image(systemName:marked ? "checkmark.circle.fill":"circle").foregroundStyle(marked ? teal:Color.secondary)
                        }
                        Text(choice.title).font(.headline)
                        Spacer(minLength:0)
                        if !active && marked {Image(systemName:"checkmark.circle.fill").foregroundStyle(teal)}
                    }.fixedSize(horizontal:false,vertical:true)
                    DecisionSurface {
                        ChoicePicture(choice:choice,opener:board.isCanOpener,index:i).frame(maxWidth:.infinity).frame(height:height)
                    }
                    if !choice.detail.isEmpty {
                        Text(choice.detail).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                    }
                    HStack {
                        let status=marked ? (active ? "Preview" : "Your choice") : (active && choice.recommended ? "Suggested by Outpace" : "")
                        Text(status).font(.caption.weight(.semibold)).foregroundStyle(teal)
                        Spacer()
                    }.frame(minHeight:14)
                }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
                    .background(marked ? teal.opacity(0.1) : Color.white.opacity(0.04),in:RoundedRectangle(cornerRadius:13))
                    .overlay {RoundedRectangle(cornerRadius:13).stroke(marked ? teal:Color.white.opacity(0.14))}
                    .contentShape(Rectangle())
                if active,submit != nil {
                    Button {preview=i} label:{card}
                        .buttonStyle(.plain).accessibilityIdentifier("decision-card-\(i)")
                        .accessibilityAddTraits(marked ? .isSelected:[])
                } else { card.textSelection(.enabled) }
            }
        }
    }
}
