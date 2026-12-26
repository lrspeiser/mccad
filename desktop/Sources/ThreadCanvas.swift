import SwiftUI

extension CADChatHistory {
    /// Old conversations have no authored introduction. Describe the aim of
    /// the work without implying that a check ran or a model was changed.
    func purposeForThread(_ id: String) -> String? {
        if let text = messages.last(where: {$0.topicID == id && $0.purpose?.isEmpty == false})?.purpose {
            return text
        }
        if let name = customName(id) {
            return "Explore \(name) as part of \(displayName). This conversation shares the project’s design and files."
        }
        switch WorkspacePanel.topic(id) {
        case .checks:
            if titleForChat(id).lowercased().split(separator:" ").contains("coupon") {
                return "A coupon is a small test piece. We try faults on it to see what could jam or slip before building the full assembly."
            }
            return "Find out what could go wrong before building, what the model can rule out and what still needs a physical test."
        case .simulate: return "Try the design under different conditions to see where it might fail and which changes are worth making."
        case .electrical: return "Follow the power and signals through the design and check where a connection could fail."
        case .assembly: return "Plan how the parts go together, which tools you need and what to check before moving on."
        case .environment: return "Check where the design will be used, what it has to fit and which limits matter."
        case .options: return "Compare approaches to the same goal and see what you gain or give up with each one."
        case .parts: return "See what each part does and decide how to make or buy it."
        case .purchasing: return "Identify what to order and check quantities, cost and fit before committing."
        case .history: return "Trace what changed between versions and decide which version to keep developing."
        case .make: return "Prepare files for your equipment and check what is ready to build."
        case .design: return designLink?.purpose
        case .files: return nil
        }
    }
}

enum CanvasPage: String { case model, topic, detail }

struct CanvasTabs: View {
    let model: String?
    let topic: String?
    let detail: String?
    let current: CanvasPage
    let choose: (CanvasPage) -> Void

    private func tab(_ page:CanvasPage, _ label:String, _ icon:String) -> some View {
        let active = current == page
        return Button { choose(page) } label: {
            Label(label,systemImage:icon).lineLimit(1).fixedSize()
                .font(.callout.weight(active ? .semibold : .regular))
                .foregroundStyle(active ? OutpacePalette.teal : Color.secondary)
                .padding(.horizontal,12).frame(height:38)
                .background(active ? OutpacePalette.teal.opacity(0.09) : Color.clear)
                .overlay(alignment:.bottom) { if active { Rectangle().fill(OutpacePalette.teal).frame(height:2) } }
                .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityIdentifier("canvas-tab-" + page.rawValue)
            .accessibilityAddTraits(active ? .isSelected : [])
    }
    var body:some View {
        VStack(spacing:0) {
            ScrollView(.horizontal,showsIndicators:false) {
                HStack(spacing:0) {
                    if let model { tab(.model,model,"cube") }
                    if let topic { tab(.topic,topic,"rectangle.split.2x1") }
                    if let detail { tab(.detail,detail,"doc.text.magnifyingglass") }
                }
            }.frame(height:38)
            Divider()
        }.background(OutpacePalette.surface)
    }
}

/// One recorded motion, never a reconstruction of an unobserved pose.
struct TravelFinding {
    let names: [String]
    let at: Double
    let low: Double
    let high: Double
    let unit: String
    let overlap: Bool
    var pair:String { names.map { SceneContents.label($0) }.joined(separator:" and ") }
    init?(_ work:WorkResult) {
        guard work.tool == "preview_sweep" else {return nil}
        func field(_ key:String) -> String? { work.fields.first { $0.label == key }?.value }
        guard let a=field("Witness · Pair · 1"), let b=field("Witness · Pair · 2"),
              let stop=field("Witness · At").flatMap(Double.init), stop.isFinite, stop > 0,
              let unit=field("Unit"), ["mm","deg","rad"].contains(unit),
              let pair=field("Witness · Pair first gap loss") else {return nil}
        let range=pair.split(separator:",").compactMap {Double($0.trimmingCharacters(in:.whitespaces))}
        guard range.count == 2, range[0] >= 0, range[1] > range[0], range[1] <= stop else {return nil}
        overlap = (field("Witness · Overlap mm3").flatMap(Double.init) ?? 0) > 0
        names=[a,b];at=stop;low=range[0];high=range[1];self.unit=unit
    }
    func value(_ n:Double) -> String { n.formatted(.number.precision(.fractionLength(0...5))) }
}

/// A session can contain several experiments, some on interim geometry.
/// Never promote those results to a verdict on the visible model.
struct CheckSession {
    let report: CADChatMessage?
    let cases: [CADChatMessage]
    let travel: TravelFinding?
    let topic: String
    let purpose:String?
    init?(_ history:CADChatHistory, topic:String, run:String?) {
        guard topic=="checks" || topic=="simulate" else {return nil}
        let matching=history.messages.filter { $0.topicID==topic && ($0.cadRun == nil || $0.cadRun==run) }
        guard let last=matching.last(where: { $0.work != nil || $0.postTurn != nil }) else {return nil}
        let turn=last.postTurn ?? last.workTurn
        guard let turn else {return nil}
        self.topic=topic
        purpose=history.purposeForThread(topic)
        report=matching.last { $0.postTurn==turn }
        cases=history.messages.filter {
            $0.workTurn==turn && $0.work != nil && ($0.cadRun == nil || $0.cadRun==run) &&
            ($0.topicID==topic || (topic=="checks" && $0.work?.tool=="preview_sweep"))
        }
        guard !cases.isEmpty else {return nil}
        travel=cases.reversed().compactMap { $0.work.flatMap(TravelFinding.init) }.first
    }
}

struct CheckSessionView: View {
    let session:CheckSession
    let title:String
    let open:(ResultLink)->Void

    private func spacing(_ overlap:Bool) -> some View {
        VStack(spacing:8) {
            ZStack {
                RoundedRectangle(cornerRadius:6).fill(OutpacePalette.teal.opacity(0.72))
                    .frame(width:58,height:30).offset(x:overlap ? -18 : -36)
                RoundedRectangle(cornerRadius:6).strokeBorder(overlap ? Color.orange : .white.opacity(0.8),lineWidth:2)
                    .background(overlap ? Color.orange.opacity(0.2):Color.white.opacity(0.1),in:RoundedRectangle(cornerRadius:6))
                    .frame(width:44,height:50).offset(x:overlap ? 21 : 36)
                if overlap { Image(systemName:"xmark").bold().foregroundStyle(.white).offset(x:5) }
                else { Image(systemName:"arrow.left.and.right").font(.caption).foregroundStyle(.white).offset(x:4) }
            }
            Text(overlap ? "Parts collide" : "Room to move").font(.caption.bold())
        }.frame(maxWidth:.infinity)
    }

    private func plot(_ data:TravelFinding) -> some View {
        VStack(alignment:.leading,spacing:10) {
            Text(data.overlap ? "A possible jam" : "A tight spot").font(.headline).foregroundStyle(.orange)
            Text(data.overlap ? "In this test, the two parts overlap. That could stop the mechanism before it finishes moving." : "In this test, the two parts get closer than the design allows.")
                .fixedSize(horizontal:false,vertical:true)
            if data.overlap {
                HStack { spacing(false); spacing(true) }.padding(.top,6)
                Text("Gap illustration · Shapes and distances are schematic").font(.caption)
                    .foregroundStyle(.secondary).frame(maxWidth:.infinity)
            }
            Divider()
            Text(data.pair).font(.body.bold())
            Text("The orange band shows where the gap first becomes too small, between \(data.value(data.low)) and \(data.value(data.high)) \(data.unit) of travel.")
                .fixedSize(horizontal:false,vertical:true)
            GeometryReader { size in
                let width=size.size.width
                ZStack(alignment:.leading) {
                    Capsule().fill(.white.opacity(0.14)).frame(height:7)
                    RoundedRectangle(cornerRadius:3).fill(.orange)
                        .frame(width:max(2,width*(data.high-data.low)/data.at),height:18)
                        .offset(x:width*data.low/data.at)
                }.frame(height:20)
            }.frame(height:20)
            HStack { Text("0"); Spacer(); Text("Checked at \(data.value(data.at)) \(data.unit)") }
                .font(.caption).foregroundStyle(.secondary)
        }.padding(16).background(.white.opacity(0.045),in:RoundedRectangle(cornerRadius:12))
    }

    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:16) {
                Text(title).font(.title2.bold())
                if let purpose=session.purpose { Text(purpose).font(.title3).fixedSize(horizontal:false,vertical:true) }
                if let travel=session.travel { plot(travel) }
                if let report=session.report,let first=report.text.components(separatedBy:"\n\n").first {
                    DisclosureGroup("Design notes") {
                        Text(String(first).replacingOccurrences(of:"**",with:"")).fixedSize(horizontal:false,vertical:true).padding(.top,5)
                    }
                }
                Text("Inspect a check").font(.headline)
                Text("These are software checks from one session. Some use earlier previews or different positions. Physical tests are still needed.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                ForEach(session.cases.reversed()) { row in
                    if let result=row.work {
                        Button {open(ResultLink(row))} label: {
                            HStack(spacing:12) {
                                Image(systemName:result.tool=="preview_sweep" ? "arrow.left.and.right":"checklist")
                                    .foregroundStyle(OutpacePalette.teal)
                                VStack(alignment:.leading,spacing:4) {
                                    Text(result.title).font(.caption).foregroundStyle(.secondary)
                                    Text(result.summary.replacingOccurrences(of:"at -0 mm",with:"at 0 mm")).multilineTextAlignment(.leading).lineLimit(3)
                                        .fixedSize(horizontal:false,vertical:true)
                                }
                                Spacer()
                                Image(systemName:"chevron.right")
                            }.contentShape(Rectangle())
                        }.buttonStyle(.plain)
                        Divider()
                    }
                }
            }.textSelection(.enabled).padding(22).frame(maxWidth:740,alignment:.leading)
        }.frame(maxWidth:.infinity,maxHeight:.infinity).background(OutpacePalette.surface)
    }
}
