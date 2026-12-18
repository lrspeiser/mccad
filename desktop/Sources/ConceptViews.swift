import SwiftUI

/// Copy the original paragraphs together, even when headings and values are separate controls.
struct CopyControl: View {
    let title, text: String
    @State private var copied = false
    init(_ title: String, text: String) { self.title = title; self.text = text }
    var body: some View {
        Button {
            putOnClipboard(text)
            copied = true
            DispatchQueue.main.asyncAfter(deadline: .now()+1.3) { copied = false }
        } label: {
            Label(copied ? "Copied" : title, systemImage: copied ? "checkmark" : "doc.on.doc")
                .labelStyle(.iconOnly).frame(width:22,height:22).contentShape(Rectangle())
        }.buttonStyle(.plain).foregroundStyle(copied ? OutpacePalette.teal : Color.secondary)
            .help(title).accessibilityLabel(title)
    }
}

struct MultilineEntry: View {
    let title: String
    @Binding var text: String
    var body: some View {
        TextEditor(text:$text).font(.body).scrollContentBackground(.hidden)
            .padding(5).frame(height:82)
            .overlay(alignment:.topLeading) {
                if text.isEmpty {
                    Text(title).foregroundStyle(.secondary).padding(10).allowsHitTesting(false)
                }
            }
            .background(.quaternary.opacity(0.5),in:RoundedRectangle(cornerRadius:8))
            .overlay { RoundedRectangle(cornerRadius:8).stroke(Color.secondary.opacity(0.4)) }
            .accessibilityLabel(title)
    }
}

extension OperatingReview.Limit {
    func copied(_ units:DisplayUnits) -> String {
        var lines = [label]
        if value(units) != condition { lines.append(value(units)) }
        lines.append(condition)
        if let quote, !quote.isEmpty {lines.append("“"+quote+"”")}
        lines.append(source)
        return lines.joined(separator:"\n")
    }
    var symbol:String {
        switch kind {
        case "height","target_height": "arrow.up.and.down"
        case "width": "arrow.left.and.right"
        case "diameter": "circle.dashed"
        case "slope": "angle"
        default: "scope"
        }
    }
}

extension OperatingReview {
    func copied(_ units:DisplayUnits) -> String {
        var sections = [job]
        if let setting { sections.append(setting) }
        if let interfaces, !interfaces.isEmpty { sections.append(interfaces.joined(separator:", ")) }
        sections.append(steps.joined(separator:" → "))
        sections += limits.enumerated().map { "\($0.offset+1) · "+$0.element.copied(units) }
        if let answer { sections.append(question+"\n"+answer) }
        return sections.joined(separator:"\n\n")
    }
}

/// The title carries the main point. Expanded text and copy retain the original wording.
struct Takeaway<Details: View>: View {
    let title: String
    var note: String? = nil
    var caution = false
    @ViewBuilder var details: Details
    @State private var expanded = false

    var body: some View {
        VStack(alignment:.leading,spacing:6) {
            Button {expanded.toggle()} label: {
                HStack(alignment:.firstTextBaseline,spacing:7) {
                    Image(systemName:expanded ? "chevron.down" : "chevron.right")
                        .font(.caption.bold()).foregroundStyle(OutpacePalette.teal).frame(width:10)
                    VStack(alignment:.leading,spacing:4) {
                        Text(title).font(.callout.weight(.semibold)).fixedSize(horizontal:false,vertical:true)
                        if let note {
                            Text(note).font(.callout.monospacedDigit())
                                .foregroundStyle(caution ? Color.orange:OutpacePalette.teal)
                        }
                    }
                    Spacer(minLength:0)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).textSelection(.disabled)
                .accessibilityValue(expanded ? "Expanded":"Collapsed")
                .help(expanded ? "Hide details":"Expand this takeaway to see the details")
            if expanded {
                VStack(alignment:.leading,spacing:6) {details}
                    .textSelection(.enabled).padding(.leading,17).fixedSize(horizontal:false,vertical:true)
            }
        }
    }
}

func firstPoint(_ text:String) -> String {
    let text=text.trimmingCharacters(in:.whitespacesAndNewlines)
    let end = text.range(of:#"[.!?](?=\s)|\n"#,options:.regularExpression)?.upperBound ?? text.endIndex
    let line = String(text[..<end]).trimmingCharacters(in:.whitespacesAndNewlines)
    if line.count <= 170 {return line}
    return line.prefix(165).split(separator:" ").dropLast().joined(separator:" ") + "…"
}

struct EnvironmentDescription: View {
    let report: OperatingReview
    var body: some View {
        let title = firstPoint(report.job)
        if report.setting?.isEmpty == false || report.interfaces?.isEmpty == false || report.job != title {
            Takeaway(title:title) {
                if title != report.job {Text(report.job).font(.callout)}
                if let setting=report.setting, !setting.isEmpty {
                    Label(setting,systemImage:"mappin.and.ellipse").font(.callout).foregroundStyle(.secondary)
                }
                if let objects=report.interfaces, !objects.isEmpty {
                    Label(objects.joined(separator:" · "),systemImage:"link").font(.callout).foregroundStyle(OutpacePalette.teal)
                }
            }.id(report.job)
        } else {Text(report.job).font(.body.weight(.medium))}
    }
}

struct EnvironmentLimits: View {
    let report:OperatingReview
    let units:DisplayUnits
    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            HStack {
                Text("Limits & sources").font(.headline)
                Spacer()
                CopyControl("Copy entire environment",text:report.copied(units))
            }
            ForEach(report.limits.indices,id:\.self) { i in
                let limit=report.limits[i]
                let value=limit.value(units)
                let note=value != limit.condition ? value : limit.source
                HStack(alignment:.top,spacing:4) {
                    Takeaway(title:limit.label,note:note,caution:limit.basis=="unknown" || limit.basis=="assumption") {
                        Text(limit.condition).font(.callout)
                        if let quote=limit.quote,!quote.isEmpty {
                            Text("“"+quote+"”").font(.caption).foregroundStyle(.secondary)
                                .padding(.leading,8).overlay(alignment:.leading) { Rectangle().fill(.teal).frame(width:2) }
                        }
                        Label(limit.source,systemImage:"doc.text").font(.caption).foregroundStyle(.secondary)
                    }.id(limit.label)
                    CopyControl("Copy limit and source",text:limit.copied(units))
                }.padding(9).frame(maxWidth:.infinity,alignment:.leading)
                    .background(Color.white.opacity(0.045),in:RoundedRectangle(cornerRadius:10))
            }
        }
    }
}

extension WorkflowConcept {
    var copied:String {
        var rows=[name]
        if let d=diagram { rows += [d.constraint,d.action,d.test] }
        rows += [approach,load_path] + benefits + tradeoffs
        for item in manufacturing {
            rows += [item.part,item.material+" · "+item.process] + item.operations + [item.inspection]
        }
        for f in failures { rows += [f.mode+" · "+f.consequence,f.effect,f.mitigation,f.validation] }
        return (rows+release_blockers).joined(separator:"\n\n")
    }
    var buildRequest: String {
        "Generate an editable CAD preview for " + name + " (concept " + id + "). Check the operating limits, link the preview to this concept and leave Apply to me."
    }
}

/// Draw only bounded primitives. A mechanism sketch is never a geometric result.
struct PrincipleSketch: View {
    let principle:String
    var body: some View {
        Canvas { context,size in
            let w=size.width,h=size.height
            let k=min(w/268,h/108)
            context.translateBy(x:(w-268*k)/2,y:(h-108*k)/2)
            context.scaleBy(x:k,y:k)
            let teal=OutpacePalette.teal,steel=Color(red:0.52,green:0.70,blue:0.80)
            let gold=Color(red:1,green:0.73,blue:0.32), base=Color(red:0.09,green:0.22,blue:0.26)
            func line(_ x:CGFloat,_ y:CGFloat,_ u:CGFloat,_ v:CGFloat,_ col:Color,_ t:CGFloat=2) {
                var path=Path()
                path.move(to:CGPoint(x:x,y:y)); path.addLine(to:CGPoint(x:u,y:v))
                context.stroke(path,with:.color(col),style:StrokeStyle(lineWidth:t,lineCap:.round))
            }
            func arrow(_ x:CGFloat,_ y:CGFloat,_ u:CGFloat,_ v:CGFloat) {
                line(x,y,u,v,gold,3)
                let a=atan2(v-y,u-x)
                for ang in [a-0.55,a+0.55] {line(u,v,u-9*cos(ang),v-9*sin(ang),gold,3)}
            }
            func wheel(_ x:CGFloat,_ y:CGFloat,_ r:CGFloat) {
                let path=Path(ellipseIn:CGRect(x:x-r,y:y-r,width:2*r,height:2*r))
                context.fill(path,with:.color(base))
                context.stroke(path,with:.color(teal),lineWidth:3)
                for i in 0..<6 {
                    let a=CGFloat(i)*CGFloat.pi/3
                    line(x,y,x+r*0.72*cos(a),y+r*0.72*sin(a),steel,2)
                }
            }
            func box(_ x:CGFloat,_ y:CGFloat,_ width:CGFloat,_ height:CGFloat,_ col:Color) {
                let path=Path(roundedRect:CGRect(x:x,y:y,width:width,height:height),cornerRadius:4)
                context.fill(path,with:.color(col.opacity(0.20)))
                context.stroke(path,with:.color(col),lineWidth:1.7)
            }
            for x in stride(from:14,through:254,by:20) {
                for y in stride(from:14,through:94,by:20) {
                    context.fill(Path(ellipseIn:CGRect(x:x,y:y,width:2,height:2)),with:.color(steel.opacity(0.18)))
                }
            }
            switch principle {
            case "rotation":
                wheel(105,54,34); wheel(163,54,23)
                line(67,34,82,19,gold,3); arrow(82,19,104,12)
                line(194,59,186,77,gold,3); arrow(186,77,164,86)
            case "lever":
                line(40,28,214,79,teal,10)
                line(145,88,168,65,steel,4);line(168,65,190,88,steel,4)
                line(124,90,199,90,steel,3);wheel(168,65,8)
                arrow(41,47,41,82);arrow(226,68,226,28)
            case "slide":
                box(26,72,216,13,steel);box(50,39,72,32,teal)
                line(82,46,82,63,steel,4);arrow(138,54,214,54)
            case "clamp":
                box(112,22,44,67,steel)
                for x in [85,162] {box(CGFloat(x),30,21,51,teal)}
                arrow(35,55,77,55);arrow(233,55,191,55)
            case "layers":
                for i in 0..<3 {box(66,29+CGFloat(i*21),136,13,i==1 ? teal:steel)}
                arrow(40,25,40,54);arrow(228,89,228,60)
            case "flow":
                for y in [32,76] {
                    line(28,CGFloat(y),105,CGFloat(y),steel,5)
                    line(105,CGFloat(y),169,y==32 ? 44:64,teal,5)
                    line(169,y==32 ? 44:64,238,y==32 ? 44:64,teal,5)
                }
                arrow(54,54,127,54);arrow(170,54,217,54)
            default:
                box(34,32,67,44,steel);box(167,32,67,44,teal)
                arrow(114,54,154,54)
            }
        }.frame(height:112).background(OutpacePalette.surface,in:RoundedRectangle(cornerRadius:10))
            .accessibilityLabel("Principle diagram · "+principle)
    }
}

struct ConceptSummary: View {
    let concept:WorkflowConcept
    let item:ReviewItem?
    var select: (() -> Void)? = nil
    var enabled = true
    var active = false
    var selectTitle: String? = nil

    @ViewBuilder private var picture: some View {
        if let item {
            OptionThumbnail(item:item)
            Text(item.isFlowLayout ? "Blocking diagram · space only":"CAD preview").font(.caption).foregroundStyle(.secondary)
        } else if let view = concept.useView {
            InUsePicture(scene:view)
        } else if let diagram=concept.diagram,diagram.principle != "other" {
            PrincipleSketch(principle:diagram.principle)
            Text("Concept sketch · "+diagram.principle.capitalized).font(.caption).foregroundStyle(.secondary)
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            if let select {
                Button(action:select) {
                    VStack(alignment:.leading,spacing:9) {
                        Text(concept.name).font(.headline).padding(.trailing,30)
                        picture
                        Label(selectTitle ?? (active ? "Open design" : "Select design"),systemImage:active ? "checkmark.circle.fill" : "arrow.right.circle")
                            .font(.callout.bold()).padding(.vertical,7).frame(maxWidth:.infinity)
                            .foregroundStyle(Color.black)
                            .background(OutpacePalette.teal,in:RoundedRectangle(cornerRadius:7))
                    }.frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
                }.buttonStyle(.plain).disabled(!enabled).opacity(enabled ? 1 : 0.55)
                    .accessibilityLabel((selectTitle ?? (active ? "Open design" : "Select design"))+" "+concept.name)
                    .accessibilityIdentifier("select-concept-"+concept.id)
                    .overlay(alignment:.topTrailing) {
                        CopyControl("Copy design details",text:concept.copied)
                    }
            } else {
                HStack(alignment:.top) {
                    Text(concept.name).font(.headline)
                    Spacer(minLength:0)
                    CopyControl("Copy design details",text:concept.copied)
                }
                picture
            }
            if let d=concept.diagram {
                Label(d.constraint,systemImage:"scope").foregroundStyle(.secondary)
                Label(d.action,systemImage:"arrow.right.circle").foregroundStyle(OutpacePalette.teal)
                Label(d.test,systemImage:"ruler").foregroundStyle(.secondary)
            } else {
                Text(concept.approach)
                Label(concept.load_path,systemImage:"arrow.triangle.branch").foregroundStyle(OutpacePalette.teal)
            }
            if let benefit=concept.benefits.first { Label(benefit,systemImage:"plus.circle") }
            if let cost=concept.tradeoffs.first { Label(cost,systemImage:"minus.circle").foregroundStyle(.orange) }
        }.font(.callout).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
    }
}

struct ConceptDetail: View {
    let concept:WorkflowConcept
    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Text(concept.name).font(.title3.bold())
                Spacer()
                CopyControl("Copy design details",text:concept.copied)
            }
            if let view = concept.useView { InUsePicture(scene:view) }
            if let diagram=concept.diagram {
                Label(diagram.constraint,systemImage:"scope")
                Text(diagram.action).foregroundStyle(OutpacePalette.teal)
                Label(diagram.test,systemImage:"ruler")
            }
            Text(concept.approach)
            Text("Load path").font(.headline)
            Text(concept.load_path)
            ForEach(concept.benefits.indices,id:\.self) { i in
                Label(concept.benefits[i],systemImage:"plus.circle")
            }
            ForEach(concept.tradeoffs.indices,id:\.self) { i in
                Label(concept.tradeoffs[i],systemImage:"minus.circle").foregroundStyle(.orange)
            }
            Divider()
            Text("Parts & production").font(.headline)
            ForEach(concept.manufacturing.indices,id:\.self) { i in
                let part=concept.manufacturing[i]
                Text(part.part).bold()
                Text(part.material+" · "+part.process).foregroundStyle(.secondary)
                Text(part.operations.joined(separator:"\n"))
                Label(part.inspection,systemImage:"ruler")
            }
            Divider()
            Text("Risks & tests").font(.headline)
            ForEach(concept.failures.indices,id:\.self) { i in
                let f=concept.failures[i]
                Text(f.mode+" · "+f.consequence).bold()
                Text(f.effect)
                Text(f.mitigation)
                Label(f.validation,systemImage:"checklist").foregroundStyle(OutpacePalette.teal)
            }
            ForEach(concept.release_blockers.indices,id:\.self) { i in
                Label(concept.release_blockers[i],systemImage:"exclamationmark.triangle").foregroundStyle(.orange)
            }
        }.font(.callout).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
    }
}

struct ConceptGallery: View {
    let review:WorkflowReviewData
    let selected:String?
    let canChoose:Bool
    let model:(String)->ReviewItem?
    var buildOnSelect = false
    let choose:((WorkflowConcept)->Void)?

    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {
                Text("Compare options").font(.title2.bold())
                Spacer()
                CopyControl("Copy comparison",text:([review.summary]+review.concepts.map(\.copied)).joined(separator:"\n\n"))
            }
            if review.summary.count > 150 && choose != nil {
                Takeaway(title:firstPoint(review.summary)) {
                    Text(review.summary).font(.callout).foregroundStyle(.secondary)
                }.id(review.summary)
            } else {
                Text(review.summary).font(.callout).foregroundStyle(.secondary)
                    .fixedSize(horizontal:false,vertical:true)
            }
            LazyVGrid(columns:[GridItem(.adaptive(minimum:choose == nil ? 335 : 235,maximum:440),spacing:12,alignment:.top)],alignment:.leading,spacing:12) {
                ForEach(review.concepts) { concept in
                    let active=concept.id==selected
                    VStack(alignment:.leading,spacing:10) {
                        ConceptSummary(concept:concept,item:model(concept.id),
                            select:choose.map { action in { action(concept) } },enabled:canChoose,active:active,
                            selectTitle:buildOnSelect ? "Choose & build CAD" : nil)
                        if choose == nil && active {
                            Label("Selected design",systemImage:"checkmark.circle.fill").foregroundStyle(OutpacePalette.teal)
                        }
                    }.padding(14).frame(maxWidth:.infinity,alignment:.leading)
                        .background(OutpacePalette.teal.opacity(active ? 0.12:0.04),in:RoundedRectangle(cornerRadius:13))
                        .overlay {RoundedRectangle(cornerRadius:13).stroke(active ? OutpacePalette.teal:Color.secondary.opacity(0.25))}
                }
            }
        }.padding(16).textSelection(.enabled)
    }
}
