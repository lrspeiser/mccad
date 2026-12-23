import SwiftUI
import SceneKit

struct SketchStroke {
    enum Tool: String, CaseIterable {
        case pen, line, box, oval, arrow, text, select
        var symbol: String {
            switch self {
            case .select: return "cursorarrow.motionlines"
            case .text: return "textformat"
            case .pen: return "pencil.tip"
            case .line: return "line.diagonal"
            case .box: return "rectangle"
            case .oval: return "oval"
            case .arrow: return "arrow.up.right"
            }
        }
    }
    enum Ink: String, CaseIterable {
        case blue, red, green
        var color: Color {
            switch self {
            case .blue: return Color(red: 0.067, green: 0.357, blue: 0.878)
            case .red: return Color(red: 0.886, green: 0.227, blue: 0.161)
            case .green: return Color(red: 0, green: 0.525, blue: 0.373)
            }
        }
    }
    let id = UUID()
    let tool: Tool
    let ink: Ink
    var points: [CGPoint]
    var view: BoardFace?
    var depth: CGFloat?
    var endDepth: CGFloat?
    var label = ""
    var labelAt: CGPoint?

    mutating func drag(_ point: CGPoint) {
        guard let last = points.last, hypot(last.x-point.x, last.y-point.y) >= 1 else { return }
        if tool != .pen && points.count == 2 { points[1] = point }
        else if points.count < 2048 { points.append(point) }
    }

    var packet: JSONObject {
        var result: JSONObject = ["tool": tool.rawValue, "color": ink.rawValue, "points": points.map { [$0.x, $0.y] }]
        if let view { result["view"] = view.rawValue }
        if let depth { result["depth"] = depth }
        if let endDepth { result["end_depth"] = endDepth }
        if !label.isEmpty {
            result["label"] = label
            result["label_at"] = [caption.x,caption.y]
        }
        return result
    }

    var path: Path {
        var path = Path()
        guard let a = points.first, let b = points.last else { return path }
        let rect = CGRect(x: min(a.x,b.x), y: min(a.y,b.y), width: abs(b.x-a.x), height: abs(b.y-a.y))
        switch tool {
        case .text, .select: break
        case .pen, .line: path.addLines(points)
        case .box: path.addRect(rect)
        case .oval: path.addEllipse(in: rect)
        case .arrow:
            path.addLines([a,b])
            let angle = atan2(b.y-a.y,b.x-a.x)
            for direction in [angle - 0.52, angle + 0.52] {
                path.move(to: b)
                path.addLine(to: CGPoint(x: b.x - 24*cos(direction), y: b.y - 24*sin(direction)))
            }
        }
        return path
    }
}

@MainActor final class SketchPad: ObservableObject, Identifiable {
    let key: CADProjectKey
    let base: String?
    let run: String?
    let snapshot: NSImage?
    let png: Data?
    @Published var tool: SketchStroke.Tool = .pen
    @Published var ink: SketchStroke.Ink = .blue
    @Published var drawing: SketchStroke?
    @Published var markup: Bool
    @Published var strokes: [SketchStroke] = []
    var undoStack: [[SketchStroke]] = []
    var redoStack: [[SketchStroke]] = []
    var movement: BoardMove?
    var labelEditingID: UUID?
    @Published var selected: UUID? {
        didSet { if selected != oldValue { labelEditingID=nil } }
    }
    @Published var editingLabel = false
    @Published var focus: BoardFace?
    @Published var snap = false
    @Published var showModel = true
    @Published var board: BoardImages?
    var currentBackground: Data? { markup ? png : showModel ? board?.png : nil }
    @Published var pinForFollowUps = false
    @Published var note: String
    @Published var feature = ""
    @Published var drivers: [String:[String:Double]] = [:]
    @Published var values: [String:String] = [:]
    @Published var constrained = false
    @Published var reference: [Double] = []
    @Published var notice: String?
    var placement: (thread:String, revision:Int)?
    var viewOnly = false

    init(key:CADProjectKey, thread:String, revision:Int) {
        self.key=key
        placement=(thread,revision)
        base=nil
        run=nil
        png=nil
        snapshot=nil
        markup=false
        note=""
        busy=true
    }
    @Published var busy = false
    @Published var problem: String?
    var size: CGSize { markup ? snapshot!.size : CGSize(width: BoardFace.sideLength, height: BoardFace.sideLength) }

    init(chat: CADChatState, state: ReviewState, readOnly:Bool = false) throws {
        viewOnly = readOnly
        key = chat.history.key
        base = chat.history.revision
        note = chat.draft
        run = state.active?.id
        if let item = state.active {
            guard readOnly || (item.projectID == key.project && item.branch == key.branch),
                  !item.iteration, state.comparison == nil, state.delta.allSatisfy({ $0 == 0 }),
                  let view = state.model?.drawingView, view.window != nil else {
                throw ReviewError.invalid("Open the current design or an option in the single viewer and finish any pending move first.")
            }
            let image = view.snapshot()
            let scale = 1280 / max(image.size.width, image.size.height, 1)
            let target = CGSize(width: round(image.size.width*scale), height: round(image.size.height*scale))
            guard min(target.width,target.height) >= 64,
                  let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(target.width),
                      pixelsHigh: Int(target.height), bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                      isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
                  let context = NSGraphicsContext(bitmapImageRep: bitmap) else {
                throw ReviewError.invalid("Enlarge the model view before drawing.")
            }
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = context
            image.draw(in: CGRect(origin: .zero, size: target))
            NSGraphicsContext.restoreGraphicsState()
            guard let data = bitmap.representation(using: .png, properties: [:]) else {
                throw ReviewError.invalid("Could not capture the current design.")
            }
            png = data
            let background = NSImage(size: target)
            background.addRepresentation(bitmap)
            snapshot = background
            markup = false
            if let model = state.model {
                do { board = try BoardImages(model) }
                catch { markup = true; problem = error.localizedDescription }
            }
        } else {
            focus = .top
            snapshot = nil
            png = nil
            markup = false
        }
    }

    func drag(from start: CGPoint, to end: CGPoint, on face: BoardFace? = nil) {
        if drawing == nil { drawing = SketchStroke(tool: tool, ink: ink, points: [start], view: markup ? nil : face ?? .front) }
        drawing?.drag(end)
    }

    func finishStroke() {
        if let drawing { append(drawing) }
        drawing = nil
    }

    func append(_ stroke: SketchStroke) {
        guard stroke.tool == .text || (stroke.points.count >= 2 && stroke.points.contains(where: { $0 != stroke.points.first })) else { return }
        guard strokes.count < 128 && strokes.reduce(stroke.points.count, { $0+$1.points.count }) <= 16384 else {
            problem = "Drawing limit reached. Undo a stroke or send this sketch first."
            return
        }
        checkpoint()
        strokes.append(stroke)
        selected=stroke.id
        problem = nil
    }

    func submit(chat: CADChatState, state: ReviewState, provider: CADChatProvider, model: String) async -> Bool {
        guard !busy, !strokes.isEmpty else { return false }
        guard strokes.allSatisfy({ $0.tool != .text || !$0.label.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty }) else {
            problem = "Finish the empty text note or delete it."
            return false
        }
        busy = true
        defer { busy = false }
        var packet: JSONObject = ["action":"sketch", "project":key.project, "branch":key.branch,
            "width":Int(size.width), "height":Int(size.height), "strokes":strokes.map(\.packet)]
        if let base { packet["base"] = base }
        if let run, let png = currentBackground {
            packet["viewed_run"] = run
            packet["background_png"] = png.base64EncodedString()
        }
        do {
            let data = try await DesktopWorkflowCommand.run(packet)
            guard let response = try JSONSerialization.jsonObject(with: data) as? JSONObject,
                  let handle = response["sketch"] as? String else {
                throw ReviewError.invalid("Could not save the sketch.")
            }
            guard key == chat.history.key, base == chat.history.revision, run == state.active?.id,
                  !chat.running, chat.history.queue.isEmpty else {
                throw ReviewError.invalid("The file or preview changed. Reopen Sketch & Chat on the current model.")
            }
            let text = note.trimmingCharacters(in: .whitespacesAndNewlines)
            let fallback = currentBackground != nil ? "Preview the change marked on this design." : "Build a first CAD draft from my sketch."
            guard chat.sendSketch(handle, text: text.isEmpty ? fallback : text, pin: pinForFollowUps, provider: provider,
                                  model: model, viewing: run, selected: state.part, edge: state.topology) else {
                throw ReviewError.invalid(chat.error ?? "Connect your chat account and try again.")
            }
            state.followAgent = true
            return true
        } catch { problem = error.localizedDescription; return false }
    }
}

struct SketchAttachment: View {
    let url: URL
    @State private var image: NSImage?
    @State private var expanded = false
    var body: some View {
        HStack {
            Spacer()
            if let image {
                Button { expanded = true } label: {
                    Image(nsImage: image).resizable().scaledToFit().frame(maxWidth: 172, maxHeight: 90)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }.buttonStyle(.plain).help("Review this sketch")
                .popover(isPresented: $expanded) {
                    Image(nsImage: image).resizable().scaledToFit().frame(width: min(980, (NSScreen.main?.visibleFrame.width ?? 1000) - 120)).padding()
                }
            } else { Label("Sketch", systemImage: "pencil.and.outline").font(.caption) }
        }.task(id: url) { image = NSImage(contentsOf: url) }
    }
}
