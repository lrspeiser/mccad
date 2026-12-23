import AppKit
import SceneKit
import SwiftUI

enum BoardFace: String, CaseIterable, Identifiable {
    case front, side, top
    var id: String { rawValue }
    var title: String { self == .side ? "Side" : rawValue.capitalized }
    var axes: String { self == .front ? "Width × height" : self == .side ? "Depth × height" : "Width × depth" }
    var preset: CameraPreset { self == .front ? .front : self == .side ? .right : .top }

    static let sideLength: CGFloat = 720
    static let end = sideLength - 1
    static func clamp(_ n: CGFloat) -> CGFloat { min(end, max(0, n)) }

    // Pixel coordinates on a shared cube, +Z up and +Y away from the front.
    func xyz(_ p: CGPoint, _ depth: CGFloat) -> SIMD3<Double> {
        switch self {
        case .front: return [p.x, depth, Self.end-p.y]
        case .side: return [depth, p.x, Self.end-p.y]
        case .top: return [p.x, Self.end-p.y, depth]
        }
    }
    func project(_ v: SIMD3<Double>) -> CGPoint {
        switch self {
        case .front: return CGPoint(x: v.x, y: Self.end-v.z)
        case .side: return CGPoint(x: v.y, y: Self.end-v.z)
        case .top: return CGPoint(x: v.x, y: Self.end-v.y)
        }
    }
    func hidden(_ v: SIMD3<Double>) -> CGFloat {
        switch self { case .front: return v.y; case .side: return v.x; case .top: return v.z }
    }
}

extension SketchStroke {
    func endpoints(in face: BoardFace) -> [CGPoint] {
        guard let view, view != face, tool != .text, tool != .arrow,
              let a = points.first, let b = points.last else { return [] }
        let d = depth ?? BoardFace.end/2
        if tool == .line {
            return [face.project(view.xyz(a,d)),face.project(view.xyz(b,endDepth ?? d))]
        }
        let projected = points.map { face.project(view.xyz($0,d)) }
        return [projected.min { $0.x + $0.y < $1.x + $1.y }!,
                projected.max { $0.x + $0.y < $1.x + $1.y }!]
    }
    var caption: CGPoint {
        if let labelAt { return labelAt }
        let p = points.last ?? .zero
        if tool == .text { return p }
        return CGPoint(x: max(8,min(480,p.x-36)),y: p.y < 72 ? p.y+30 : p.y-65)
    }
    func distance(to p: CGPoint, on face: BoardFace?) -> CGFloat {
        let source = view == face
        if source && (!label.isEmpty || tool == .text) {
            let area = CGRect(x:caption.x-12, y:caption.y-12, width:min(300,CGFloat(label.count)*15+32), height:54)
            if area.contains(p) { return 0 }
        }
        if source && (tool == .box || tool == .oval) {
            return path.strokedPath(StrokeStyle(lineWidth: 34)).contains(p) ? 1 : .infinity
        }
        let pts = source ? points : face.map { endpoints(in: $0) } ?? []
        var nearest:CGFloat = .infinity
        for (a,b) in zip(pts,pts.dropFirst()) {
            let dx = b.x-a.x, dy=b.y-a.y
            let t = max(0,min(1,((p.x-a.x)*dx + (p.y-a.y)*dy)/max(0.001,dx*dx+dy*dy)))
            nearest = min(nearest, hypot(p.x-a.x-t*dx,p.y-a.y-t*dy))
        }
        return nearest
    }
}

// Offscreen cameras keep the original model, visible layers and viewing angle intact.
@MainActor struct BoardImages {
    let views: [BoardFace:NSImage]
    var iso: NSImage?
    let png: Data
    init(_ model: ReviewScene) throws {
        let length = Int(BoardFace.sideLength)
        guard let device = MTLCreateSystemDefaultDevice(),
              let bitmap = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:length*3,pixelsHigh:length,
                    bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,
                    bytesPerRow:0,bitsPerPixel:0), let context = NSGraphicsContext(bitmapImageRep:bitmap) else {
            throw ReviewError.invalid("Could not prepare the three views.")
        }
        let renderer = SCNRenderer(device:device,options:nil)
        renderer.scene = model.scene
        let camera = SCNNode()
        camera.camera = SCNCamera()
        let bounds = model.modelBounds
        let center = (bounds.lo+bounds.hi)/2
        let size = bounds.hi-bounds.lo
        let span = max(size.x, size.y, size.z, 0.001)
        camera.camera?.usesOrthographicProjection = true
        camera.camera?.orthographicScale = Double(span)*0.67
        camera.camera?.zNear = Double(span)*0.01
        camera.camera?.zFar = Double(span)*10
        renderer.pointOfView = camera
        renderer.autoenablesDefaultLighting = true
        let square = CGSize(width:length,height:length)
        var captures: [BoardFace:NSImage] = [:]
        for (index,face) in BoardFace.allCases.enumerated() {
            camera.simdPosition = center + face.preset.direction*(3*span)
            camera.simdLook(at:center,up:face.preset.up,localFront:[0,0,-1])
            let image = renderer.snapshot(atTime:0,with:square,antialiasingMode:.multisampling4X)
            captures[face] = image
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = context
            let rect = CGRect(x:index*length,y:0,width:length,height:length)
            NSColor.white.setFill()
            rect.fill()
            image.draw(in:rect,from:.zero,operation:.sourceOver,fraction:0.80)
            NSGraphicsContext.restoreGraphicsState()
        }
        guard let data = bitmap.representation(using:.png,properties:[:]) else {
            throw ReviewError.invalid("Could not encode the three model views.")
        }
        png = data
        views = captures
        camera.simdPosition = center + CameraPreset.isometric.direction*(2*span)
        camera.simdLook(at:center,up:CameraPreset.isometric.up,localFront:[0,0,-1])
        camera.camera?.orthographicScale = Double(span)*0.78
        iso = renderer.snapshot(atTime:0,with:square,antialiasingMode:.multisampling4X)
    }
}

extension SketchPad {
    var selectedIndex: Int? { strokes.firstIndex { $0.id == selected } }
    func checkpoint() {
        if undoStack.count == 64 { undoStack.removeFirst() }
        undoStack.append(strokes)
        redoStack.removeAll()
    }
    func undo() -> Bool {
        guard !busy, let prior = undoStack.popLast() else { return false }
        redoStack.append(strokes)
        strokes = prior
        selected = nil
        return true
    }
    func redoStroke() {
        guard let next = redoStack.popLast() else { return }
        undoStack.append(strokes)
        strokes = next
        selected = nil
    }
    func erase(all: Bool = false) {
        guard all || selectedIndex != nil else { return }
        checkpoint()
        if all { strokes = [] } else { strokes.removeAll { $0.id == selected } }
        selected = nil
    }
    func hit(_ p: CGPoint, face: BoardFace?) -> Int? {
        var best: CGFloat = 21
        var hit: Int?
        for i in strokes.indices.reversed() {
            let distance = strokes[i].distance(to:p,on:face) + (strokes[i].view == face ? 0 : 3)
            if distance < best { best = distance; hit = i }
        }
        return hit
    }
    func addText(at p: CGPoint, on face: BoardFace?) {
        if let i = hit(p,face:face) {
            selected = strokes[i].id
        } else {
            append(SketchStroke(tool:.text,ink:ink,points:[p],view:face))
        }
        editingLabel = true
        tool = .select
    }
    func beginMove(at p: CGPoint, on face: BoardFace?) {
        guard let i = hit(p,face:face) else { selected=nil; return }
        selected = strokes[i].id
        let original = strokes[i]
        let labelOnly = original.view == face && !original.label.isEmpty &&
            CGRect(x:original.caption.x-8,y:original.caption.y-8,width:min(CGFloat(original.label.count)*15+35,300),height:54).contains(p)
        let ends = face.map { original.endpoints(in:$0) } ?? []
        let endpoint = original.tool == .line ? ends.indices.first { hypot(p.x-ends[$0].x,p.y-ends[$0].y)<18 } : nil
        movement = BoardMove(index:i,original:original,labelOnly:labelOnly,end:endpoint)
    }
    func move(from a: CGPoint, to b: CGPoint, on face: BoardFace?) {
        guard var action = movement, strokes.indices.contains(action.index), hypot(a.x-b.x,a.y-b.y)>1 else { return }
        if !action.started { checkpoint(); action.started=true; movement=action }
        var s = action.original
        if let source = s.view, let face, source != face {
            let d = source.hidden(face.xyz(b,0))
            if let end = action.end {
                let initial = s.depth ?? BoardFace.end/2
                s.depth = end==0 ? d : initial
                s.endDepth = end==1 ? d : s.endDepth ?? initial
            } else {
                let initial = s.depth ?? BoardFace.end/2
                let final = s.endDepth ?? initial
                let delta = min(BoardFace.end-max(initial,final),max(-min(initial,final),d-source.hidden(face.xyz(a,0))))
                s.depth = initial+delta
                if s.endDepth != nil { s.endDepth = final+delta }
            }
        } else {
            let pts = action.labelOnly ? [s.caption] : s.points
            let dx = min(size.width-1-(pts.map(\.x).max() ?? 0),max(-(pts.map(\.x).min() ?? 0), b.x-a.x))
            let dy = min(size.height-1-(pts.map(\.y).max() ?? 0),max(-(pts.map(\.y).min() ?? 0), b.y-a.y))
            func shifted(_ p:CGPoint) -> CGPoint { CGPoint(x:p.x+dx,y:p.y+dy) }
            if action.labelOnly && s.tool != .text { s.labelAt = shifted(s.caption) }
            else {
                s.points = pts.map(shifted)
                if let labelAt = s.labelAt {
                    s.labelAt=CGPoint(x:min(size.width-1,max(0,labelAt.x+dx)),y:min(size.height-1,max(0,labelAt.y+dy)))
                }
            }
        }
        strokes[action.index] = s
    }
    func updateLabel(_ label: String) {
        guard let i=selectedIndex else { return }
        if labelEditingID != selected { checkpoint(); labelEditingID=selected }
        strokes[i].label = String(label.prefix(240))
        if label.isEmpty { strokes[i].labelAt=nil }
    }
}

struct BoardMove {
    let index:Int
    let original:SketchStroke
    let labelOnly:Bool
    let end:Int?
    var started=false
}

let boardAccent = Color(red:0.01,green:0.5,blue:0.51)

struct SketchChatSheet: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var pad: SketchPad
    let running:Bool
    let rebuild: () -> Void
    let send: () -> Void
    @FocusState private var typing: Bool

    var body: some View {
        VStack(alignment:.leading,spacing:8) {
            HStack {
                Label("Drawing",systemImage:"pencil.and.outline").font(.headline)
                if pad.busy || running {
                    ProgressView().controlSize(.small)
                    Text(running ? "Rebuilding…" : "Working…").font(.caption)
                }
                Spacer()
                if !pad.markup, pad.board != nil {
                    Toggle("Show model",isOn:$pad.showModel).toggleStyle(.switch).controlSize(.small)
                }
                if pad.snapshot != nil {
                    Picker("Surface",selection:$pad.markup) {
                        Text("Whiteboard").tag(false)
                        Text("Mark up view").tag(true)
                    }.labelsHidden().pickerStyle(.segmented).frame(width:244)
                        .disabled(!pad.strokes.isEmpty)
                        .help("Clear this drawing before switching surfaces.")
                        .onChange(of:pad.markup) { _, _ in pad.redoStack=[]; pad.undoStack=[]; pad.focus=nil }
                }
            }
            ScrollView(.horizontal,showsIndicators:false) { controls }
            if !pad.markup && (pad.newDrawing || !pad.drivers.isEmpty) {
                DrivingRow(pad:pad,rebuild:rebuild)
            }
            GeometryReader { proxy in
                let width = max(1, (proxy.size.width-24)/3)
                let height = proxy.size.height
                if pad.markup {
                    BoardPanel(pad:pad,face:nil,rebuild:rebuild).frame(width:proxy.size.width,height:height)
                } else if let face = pad.focus {
                    HStack(spacing:12) {
                        BoardPanel(pad:pad,face:face,rebuild:rebuild).frame(width:width*2+12)
                        VStack(spacing:8) {
                            ForEach(BoardFace.allCases.filter { $0 != face }) { other in
                                BoardPanel(pad:pad,face:other,rebuild:rebuild).frame(height:(height-8)/2)
                            }
                        }.frame(width:width)
                    }
                } else if let image=pad.board?.iso, pad.showModel, proxy.size.width < height*2.25 {
                    VStack(spacing:8) {
                        HStack(spacing:8) {
                            BoardPanel(pad:pad,face:.top,rebuild:rebuild)
                            VStack(spacing:0) {
                                Label("3D CAD",systemImage:"cube").font(.headline)
                                    .frame(maxWidth:.infinity,alignment:.leading).padding(.horizontal,12).frame(height:34)
                                Image(nsImage:image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius:7))
                                    .frame(maxWidth:.infinity,maxHeight:.infinity)
                            }
                            .padding(4).background(.quaternary.opacity(0.5),in:RoundedRectangle(cornerRadius:10))
                        }.frame(height:(height-8)/2)
                        HStack(spacing:8) {
                            BoardPanel(pad:pad,face:.front,rebuild:rebuild)
                            BoardPanel(pad:pad,face:.side,rebuild:rebuild)
                        }.frame(height:(height-8)/2)
                    }
                } else {
                    HStack(spacing:12) {
                        ForEach(BoardFace.allCases) { face in
                            BoardPanel(pad:pad,face:face,rebuild:rebuild).frame(width:width,height:height)
                        }
                    }
                }
            }.frame(minHeight:100,maxHeight:.infinity)
            if !pad.markup {
                HStack(spacing:8) {
                    Capsule().fill(Color.blue).frame(width:22,height:3)
                    Text("Your stroke")
                    Text("┄┄").font(.body.bold())
                    Text("Linked projection")
                    Spacer()
                    Text("Drag a dashed line with Move to set depth.")
                }.font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing:9) {
                if let i = pad.selectedIndex {
                    let s = pad.strokes[i]
                    Text((s.view?.title ?? "View") + " · " + s.tool.rawValue.capitalized)
                        .font(.callout.weight(.medium)).foregroundStyle(s.ink.color)
                    TextField("What does this mark represent?",text:Binding(
                        get:{ pad.selectedIndex.map { pad.strokes[$0].label } ?? "" },
                        set:{ pad.updateLabel($0) }),axis:.vertical).lineLimit(1...4)
                    .textFieldStyle(.roundedBorder).focused($typing)
                    .onSubmit { typing=false }
                    Button("Delete",systemImage:"trash") { pad.erase() }
                } else {
                    Label("Draw a line or shape, then type its meaning here. Use Text to write anywhere.",systemImage:"text.cursor")
                        .font(.callout).foregroundStyle(.secondary)
                }
            }.frame(minHeight:28)
            if pad.placement != nil {
                HStack {
                    Text("STEP reference · " + measures.sizes(pad.reference))
                        .font(.callout.monospacedDigit()).textSelection(.enabled)
                    Spacer()
                    Button("Save markup") { Task { await pad.saveStep() } }.disabled(pad.board == nil)
                }
            } else if !pad.viewOnly {
                HStack {
                    TextField("Optional note for chat",text:$pad.note,axis:.vertical)
                        .lineLimit(2...6).textFieldStyle(.roundedBorder)
                    Toggle(isOn:$pad.pinForFollowUps) {
                        Label(pad.pinForFollowUps ? "Pinned" : "Pin",
                              systemImage:pad.pinForFollowUps ? "pin.fill" : "pin")
                    }
                    .toggleStyle(.button).fixedSize()
                    .accessibilityLabel("Pin markup for follow-ups in this chat")
                    .accessibilityIdentifier("pin-markup")
                    .help("Include this drawing with later messages in this chat until you unpin or change revisions.")
                    Button("Generate with chat",action:send)
                        .disabled(pad.strokes.isEmpty || pad.note.utf8.count>4000)
                        .keyboardShortcut(.return,modifiers:.command)
                }
            }
            if let issue = pad.problem {
                Text(issue).font(.callout).foregroundStyle(.red).textSelection(.enabled)
            } else {
                Text(pad.notice ?? (pad.placement != nil ? "Reference dimensions only. Markup does not resize STEP components." :
                    pad.viewOnly ? "Review drawing · temporary annotations" :
                    pad.constrained ? (pad.newDrawing ? "First outline defines stock. Top ovals inside it cut through. Density defaults to 1 g/cm³." :
                    "Press Return to rebuild the selected feature. Apply the preview to save it.") :
                    (pad.pinForFollowUps ? "This drawing will stay pinned in this chat." :
                    "Sent once with Generate with chat. Pin to include in follow-ups.")))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(12).frame(maxWidth:.infinity,maxHeight:.infinity)
        .disabled(pad.busy || running)
        .onChange(of:pad.editingLabel) { _, edit in
            if edit {
                DispatchQueue.main.async { typing=true; pad.editingLabel=false }
            }
        }
        .onChange(of:typing) { _, value in if !value { pad.labelEditingID=nil } }
        .onChange(of:pad.selected) { _, _ in if !pad.editingLabel { typing=false } }
    }

    private var controls: some View {
        HStack(spacing:5) {
            ForEach(SketchStroke.Tool.allCases,id:\.self) { tool in
                let title = tool == .select ? "Move" : tool == .pen ? "Free draw" : tool.rawValue.capitalized
                Button { pad.tool=tool; typing=false } label: {
                    Label(title,systemImage:tool.symbol).labelStyle(.iconOnly).font(.system(size:15,weight:.medium))
                        .frame(width:18)
                        .padding(.horizontal,7).frame(height:30)
                        .background(tool==pad.tool ? boardAccent : Color.clear,in:RoundedRectangle(cornerRadius:6))
                        .foregroundStyle(tool==pad.tool ? Color.white : .primary)
                }.buttonStyle(.plain).help(tool == .text ? "Click a line to label it, or click empty space for a note." : title)
            }
            Divider().frame(height:22)
            ForEach(SketchStroke.Ink.allCases,id:\.self) { item in
                Button { pad.ink=item } label: {
                    Circle().fill(item.color).frame(width:19,height:19)
                        .overlay { if item==pad.ink { Image(systemName:"checkmark").font(.caption.bold()).foregroundStyle(.white) } }
                }.buttonStyle(.plain).help(item.rawValue.capitalized).accessibilityLabel(item.rawValue.capitalized)
            }
            Spacer()
            if !pad.markup { Toggle("Snap",isOn:$pad.snap).toggleStyle(.checkbox).help("Snap to the grid") }
            Button("Undo",systemImage:"arrow.uturn.backward") { _=pad.undo() }.disabled(pad.undoStack.isEmpty).labelStyle(.iconOnly)
            Button("Redo",systemImage:"arrow.uturn.forward") { pad.redoStroke() }.disabled(pad.redoStack.isEmpty)
                .labelStyle(.iconOnly).keyboardShortcut("z",modifiers:[.command,.shift])
            Button("Clear") { pad.erase(all:true) }.disabled(pad.strokes.isEmpty)
        }
    }
}

private struct BoardPanel: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    @ObservedObject var pad: SketchPad
    let face: BoardFace?
    let rebuild: () -> Void
    @State private var dragging = false

    var body: some View {
        VStack(spacing:0) {
            if let face {
                HStack {
                    Text(face.title).font(.headline)
                    Text(face.axes).font(.caption2).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.65)
                    Spacer()
                    Button {
                        pad.focus = pad.focus == face ? nil : face
                    } label: {
                        Image(systemName:pad.focus == face ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")
                    }.buttonStyle(.plain).help(pad.focus == face ? "Show equal views" : "Enlarge this view")
                }.padding(.horizontal,12).frame(height:34)
            }
            if let face, pad.constrained && !pad.values.isEmpty {
                let keys = face == .front ? ["width","height"] : face == .side ? ["depth","height"] : ["width","depth","diameter"]
                HStack(spacing:4) {
                    ForEach(keys.filter { pad.values[$0] != nil },id:\.self) { key in
                        Text(key == "diameter" ? "Ø" : String(key.prefix(1)).uppercased())
                            .font(.caption.bold()).foregroundStyle(.secondary)
                        LengthField(placeholder:measures.symbol,mm:Binding(get:{pad.values[key] ?? ""},set:{pad.values[key]=$0}))
                            .font(.callout.monospacedDigit().weight(.semibold)).foregroundStyle(.primary)
                            .textFieldStyle(.plain).multilineTextAlignment(.center)
                            .frame(minWidth:26,maxWidth:54)
                            .padding(.vertical,3)
                            .background(boardAccent.opacity(0.23),in:RoundedRectangle(cornerRadius:4))
                            .onSubmit(rebuild)
                            .help("Change "+key+" in "+measures.symbol+" and press Return to rebuild")
                    }
                }.padding(.bottom,4)
            }
            GeometryReader { geo in
                let scale = min(geo.size.width/pad.size.width,geo.size.height/pad.size.height)
                drawing(scale:scale)
                    .frame(width:pad.size.width*scale,height:pad.size.height*scale)
                    .background(Color.white).clipShape(RoundedRectangle(cornerRadius:7))
                    .contentShape(Rectangle()).gesture(gesture(scale:scale))
                    .position(x:geo.size.width/2,y:geo.size.height/2)
            }
        }
        .padding(4).background(.quaternary.opacity(0.5),in:RoundedRectangle(cornerRadius:10))
        .overlay { RoundedRectangle(cornerRadius:10).stroke(pad.drawing != nil && pad.drawing?.view == face ? boardAccent : Color.secondary.opacity(0.24)) }
    }

    private func drawing(scale: CGFloat) -> some View {
        Canvas { context,size in
            context.scaleBy(x:scale,y:scale)
            let area=CGRect(origin:.zero,size:pad.size)
            if let face {
                if pad.showModel, let image = pad.board?.views[face] {
                    context.opacity=0.8
                    context.draw(Image(nsImage:image),in:area)
                    context.opacity=1
                }
                var dots=Path()
                for x in stride(from:24,to:720,by:24) {
                    for y in stride(from:24,to:720,by:24) {
                        dots.addEllipse(in:CGRect(x:x-1,y:y-1,width:3,height:3))
                    }
                }
                context.fill(dots,with:.color(.gray.opacity(pad.snap ? 0.6 : 0.23)))
            } else if let image=pad.snapshot { context.draw(Image(nsImage:image),in:area) }
            let strokes=pad.strokes+[pad.drawing].compactMap { $0 }
            if let face {
                for stroke in strokes where stroke.view != face {
                    let ends=stroke.endpoints(in:face)
                    guard let a=ends.first,let b=ends.last else { continue }
                    let active = stroke.id == pad.selected || stroke.id == pad.drawing?.id
                    let shade = active ? stroke.ink.color.opacity(0.8) : Color(red:0.44,green:0.54,blue:0.61)
                    var path=Path()
                    path.addLines(ends)
                    context.stroke(path,with:.color(shade),style:StrokeStyle(lineWidth:active ? 4 : 3,dash:[11,8]))
                    if hypot(a.x-b.x,a.y-b.y)<1 || active {
                        for p in ends {
                            context.fill(Path(ellipseIn:CGRect(x:p.x-5,y:p.y-5,width:10,height:10)),with:.color(shade))
                        }
                    }
                }
            }
            for stroke in strokes where stroke.view == face {
                if pad.currentBackground != nil || stroke.id == pad.selected {
                    context.stroke(stroke.path,with:.color(.white),lineWidth:9)
                }
                context.stroke(stroke.path,with:.color(stroke.ink.color),style:StrokeStyle(lineWidth:4.8,lineCap:.round,lineJoin:.round))
            }
            for stroke in strokes where stroke.view == face && (!stroke.label.isEmpty || stroke.tool == .text) {
                let text = Text(stroke.label.isEmpty ? "Type below…" : stroke.label)
                    .font(.system(size: max(16,min(27,12/scale)),weight:.medium)).foregroundColor(.black)
                let resolved=context.resolve(text)
                let measured=resolved.measure(in:CGSize(width:min(pad.size.width-30,370),height:pad.size.height-24))
                let anchor=stroke.caption
                let box=CGRect(x:max(3,min(anchor.x,pad.size.width-measured.width-23)),
                               y:max(3,min(anchor.y,pad.size.height-measured.height-16)),
                               width:measured.width+17,height:measured.height+12)
                if stroke.tool != .text, let p=stroke.points.last {
                    var leader=Path()
                    leader.addLines([p,CGPoint(x:box.midX,y:box.midY)])
                    context.stroke(leader,with:.color(stroke.ink.color),lineWidth:2)
                }
                let path=Path(roundedRect:box,cornerRadius:7)
                context.fill(path,with:.color(Color(red:1,green:0.97,blue:0.83)))
                context.stroke(path,with:.color(stroke.ink.color),lineWidth:stroke.id==pad.selected ? 3:1)
                context.draw(resolved,in:box.insetBy(dx:8,dy:5))
            }
        }
    }

    private func gesture(scale:CGFloat) -> some Gesture {
        DragGesture(minimumDistance:0).onChanged { event in
            @MainActor func point(_ p:CGPoint) -> CGPoint {
                let snap=pad.snap && face != nil && pad.tool != .text && pad.tool != .select
                let factor:CGFloat = snap ? 24 : 1
                func roundPoint(_ x:CGFloat) -> CGFloat { (x/scale/factor).rounded()*factor }
                return CGPoint(x:max(0,min(pad.size.width-1,roundPoint(p.x))), y:max(0,min(pad.size.height-1,roundPoint(p.y))))
            }
            let a=point(event.startLocation), b=point(event.location)
            if !dragging {
                dragging=true
                if pad.tool == .select { pad.beginMove(at:a,on:face) }
            }
            switch pad.tool {
            case .text: break
            case .select: pad.move(from:a,to:b,on:face)
            default: pad.drag(from:a,to:b,on:face)
            }
        }.onEnded { value in
            defer { dragging=false; pad.movement=nil }
            let a=CGPoint(x:min(pad.size.width-1,max(0,value.startLocation.x/scale)),y:min(pad.size.height-1,max(0,value.startLocation.y/scale)))
            switch pad.tool {
            case .text: pad.addText(at:a,on:face)
            case .select: break
            default:
                if let drawing=pad.drawing, drawing.points.count<2 {
                    pad.selected=pad.hit(a,face:face).map { pad.strokes[$0].id }
                }
                pad.finishStroke()
            }
        }
    }
}
