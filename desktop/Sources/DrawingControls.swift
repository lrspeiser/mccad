import SwiftUI
import AppKit

extension SketchPad {
    var newDrawing: Bool { placement == nil && !viewOnly && base == nil && run == nil }
    var sortedKeys:[String] {
        let order = ["width","depth","height","diameter"]
        return values.keys.sorted { a,b in
            let i=order.firstIndex(of:a) ?? 10, j=order.firstIndex(of:b) ?? 10
            return i == j ? a < b : i < j
        }
    }

    func choose(_ name:String) {
        feature=name
        values=(drivers[name] ?? [:]).mapValues { $0.formatted(.number.locale(Locale(identifier:"en_US_POSIX")).grouping(.never).precision(.fractionLength(0...3))) }
        problem=nil
    }

    func inspect(preferred:String) async {
        guard !newDrawing, !viewOnly, placement == nil else { return }
        var packet: JSONObject = ["action":"drawing_inspect","project":key.project,"branch":key.branch]
        if let base { packet["base"]=base }
        if let run { packet["viewed_run"]=run }
        notice="Reading driving dimensions…"
        do {
            struct Report: Decodable { let features:[String:[String:Double]] }
            let data = try await DesktopWorkflowCommand.run(packet)
            drivers = try JSONDecoder().decode(Report.self,from:data).features
            notice=nil
            if let name=([preferred,"board_stock","outline"]+drivers.keys.sorted()).first(where:{drivers[$0] != nil}) {
                choose(name)
                constrained=true
            } else { notice="No editable dimensions for this model. Mark up a change for chat." }
        } catch { notice=nil; problem=error.localizedDescription }
    }

    func rebuild(chat:CADChatState,state:ReviewState) async {
        guard !busy, !chat.running, !viewOnly, placement == nil, !markup else { return }
        var numbers:[String:Double]=[:]
        for k in sortedKeys {
            let raw = (values[k] ?? "").trimmingCharacters(in:.whitespacesAndNewlines)
            if k == "diameter" && newDrawing && raw.isEmpty { continue }
            guard let n=Double(raw.replacingOccurrences(of:",",with:".")),n.isFinite else {
                problem="Enter a number for " + k
                return
            }
            if newDrawing || Double(values[k] ?? "") != drivers[feature]?[k] { numbers[k]=n }
        }
        guard !numbers.isEmpty else { return }
        busy=true
        defer { busy=false }
        do {
            var edit:JSONObject=["values":numbers]
            if newDrawing {
                guard !strokes.isEmpty else { throw ReviewError.invalid("Draw a closed contour first.") }
                let data = try await DesktopWorkflowCommand.run(["action":"sketch","project":key.project,
                    "branch":key.branch,"width":720,"height":720,"strokes":strokes.map(\.packet)])
                guard let response=try JSONSerialization.jsonObject(with:data) as? JSONObject,
                      let handle=response["sketch"] as? String else { throw ReviewError.invalid("Could not attach the drawing.") }
                edit["sketch"]=handle
            } else { edit["feature"]=feature }
            guard chat.history.key==key, chat.history.revision==base, run==state.active?.id,
                  !chat.running, chat.history.queue.isEmpty else { throw ReviewError.invalid("The displayed design changed. Reopen Drawing.") }
            problem=nil
            state.followAgent=true
            let sizes = numbers.keys.sorted().map { $0.capitalized+" "+(values[$0] ?? "") }.joined(separator:" · ")
            let label = newDrawing ? "Dimensioned part" : String((feature.replacingOccurrences(of:"_",with:" ").capitalized+" · "+sizes+" mm").prefix(80))
            chat.previewDrawing(edit,run:run,title:label)
        } catch { problem=error.localizedDescription }
    }

    func loadStep() async {
        guard let pin=placement else { return }
        defer { busy=false }
        do {
            let data=try await DesktopWorkflowCommand.run(["action":"drawing_step","thread":pin.thread,"revision":pin.revision])
            guard let response=try JSONSerialization.jsonObject(with:data) as? JSONObject,
                  let encoded=response["background_png"] as? String, let png=Data(base64Encoded:encoded) else {
                throw ReviewError.invalid("Could not project this STEP assembly.")
            }
            board=try BoardImages(strip:png)
            focus = .top
            reference=response["reference_mm"] as? [Double] ?? []
            for object in response["strokes"] as? [JSONObject] ?? [] {
                guard let name=object["tool"] as? String,let tool=SketchStroke.Tool(rawValue:name),
                      let face=object["view"] as? String,let view=BoardFace(rawValue:face),
                      let points=object["points"] as? [[Double]] else {continue}
                var s=SketchStroke(tool:tool,ink:SketchStroke.Ink(rawValue:object["color"] as? String ?? "") ?? .blue,
                                   points:points.map { CGPoint(x:$0[0],y:$0[1]) },view:view)
                s.label=object["label"] as? String ?? ""
                if let p=object["label_at"] as? [Double],p.count==2 { s.labelAt=CGPoint(x:p[0],y:p[1]) }
                s.depth=(object["depth"] as? NSNumber).map{CGFloat($0.doubleValue)}
                s.endDepth=(object["end_depth"] as? NSNumber).map{CGFloat($0.doubleValue)}
                strokes.append(s)
            }
        } catch { problem=error.localizedDescription }
    }

    func saveStep() async {
        guard let pin=placement,board != nil,!busy else { return }
        busy=true
        defer { busy=false }
        do {
            _=try await DesktopWorkflowCommand.run(["action":"drawing_step","thread":pin.thread,
                "revision":pin.revision,"strokes":strokes.map(\.packet),"include_png":false])
            problem=nil
            notice="Markup saved on STEP revision \(pin.revision)."
        } catch { problem=error.localizedDescription }
    }
}

extension BoardImages {
    init(strip:Data) throws {
        guard let sheet=NSBitmapImageRep(data:strip)?.cgImage,sheet.width==2160,sheet.height==720 else {
            throw ReviewError.invalid("Invalid STEP views.")
        }
        var found:[BoardFace:NSImage]=[:]
        for (index,face) in BoardFace.allCases.enumerated() {
            if let crop=sheet.cropping(to:CGRect(x:720*index,y:0,width:720,height:720)) {
                found[face]=NSImage(cgImage:crop,size:NSSize(width:720,height:720))
            }
        }
        views=found
        png=strip
    }
}

struct DrivingRow: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var pad:SketchPad
    let rebuild:()->Void
    var body:some View {
        HStack(spacing:8) {
            if pad.newDrawing {
                Button { pad.constrained.toggle()
                    if pad.values.isEmpty { pad.values=["width":"","depth":"","height":""] }
                } label: {
                    Label("Dimensions",systemImage:"ruler").foregroundStyle(pad.constrained ? boardAccent : .primary)
                }.help("Build a solid from closed outlines with driving dimensions.")
            } else if !pad.drivers.isEmpty {
                Picker("Feature",selection:Binding(get:{pad.feature},set:{pad.choose($0)})) {
                    ForEach(pad.drivers.keys.sorted(),id:\.self) { key in
                        Text(key.replacingOccurrences(of:"_",with:" ")).tag(key)
                    }
                }.labelsHidden().frame(maxWidth:136)
            }
            if pad.constrained {
                ScrollView(.horizontal,showsIndicators:false) {
                    HStack(spacing:8) {
                        ForEach(pad.sortedKeys,id:\.self) { key in
                            HStack(spacing:4) {
                                Text(key == "diameter" ? "Ø" : key.capitalized).font(.callout)
                                LengthField(placeholder:measures.symbol,mm:Binding(get:{pad.values[key] ?? ""},set:{pad.values[key]=$0}))
                                    .textFieldStyle(.roundedBorder).frame(width:60).onSubmit(rebuild)
                                    .accessibilityLabel(key + " in " + measures.symbol)
                            }
                        }
                        Text(measures.symbol).foregroundStyle(.secondary)
                    }
                }
                Button(pad.newDrawing ? "Build solid" : "Update CAD",action:rebuild)
                    .buttonStyle(.borderedProminent)
                    .disabled(pad.newDrawing && pad.strokes.isEmpty)
            } else if pad.newDrawing {
                Text("Set exact sizes for a closed outline or send a rough sketch to chat.").font(.caption).foregroundStyle(.secondary)
            }
        }
        .onChange(of:pad.constrained) { _,_ in syncHole() }
        .onChange(of:pad.strokes.count) { _,_ in syncHole() }
    }
    func syncHole() {
        guard pad.newDrawing,pad.constrained else { return }
        let top=pad.strokes.filter { $0.view == .top && ![.arrow,.text].contains($0.tool) }
        if top.dropFirst().filter({$0.tool == .oval}).count == 1 {
            if pad.values["diameter"]==nil { pad.values["diameter"]="" }
        } else { pad.values["diameter"]=nil }
    }
}
