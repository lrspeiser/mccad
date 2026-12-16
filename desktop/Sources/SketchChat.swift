import SwiftUI
import SceneKit

struct SketchStroke {
    enum Tool: String, CaseIterable {
        case pen, line, box, oval, arrow
        var symbol: String {
            switch self {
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
    let tool: Tool
    let ink: Ink
    var points: [CGPoint]

    mutating func drag(_ point: CGPoint) {
        guard let last = points.last, hypot(last.x-point.x, last.y-point.y) >= 1 else { return }
        if tool != .pen && points.count == 2 { points[1] = point }
        else if points.count < 2048 { points.append(point) }
    }

    var packet: JSONObject {
        ["tool": tool.rawValue, "color": ink.rawValue, "points": points.map { [$0.x, $0.y] }]
    }

    var path: Path {
        var path = Path()
        guard let a = points.first, let b = points.last else { return path }
        let rect = CGRect(x: min(a.x,b.x), y: min(a.y,b.y), width: abs(b.x-a.x), height: abs(b.y-a.y))
        switch tool {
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
    @Published var redo: [SketchStroke] = []
    @Published var note: String
    @Published var busy = false
    @Published var problem: String?
    var size: CGSize { markup ? snapshot!.size : CGSize(width: 1100, height: 700) }

    init(chat: CADChatState, state: ReviewState) throws {
        key = chat.history.key
        base = chat.history.revision
        note = chat.draft
        run = state.active?.id
        if let item = state.active {
            guard item.projectID == key.project, item.branch == key.branch,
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
            markup = true
        } else {
            snapshot = nil
            png = nil
            markup = false
        }
    }

    func drag(from start: CGPoint, to end: CGPoint) {
        if drawing == nil { drawing = SketchStroke(tool: tool, ink: ink, points: [start]) }
        drawing?.drag(end)
    }

    func finishStroke() {
        if let drawing { append(drawing) }
        drawing = nil
    }

    func undo() -> Bool {
        guard !busy, let previous = strokes.popLast() else { return false }
        redo.append(previous)
        return true
    }

    func append(_ stroke: SketchStroke) {
        guard stroke.points.count >= 2, stroke.points.contains(where: { $0 != stroke.points.first }) else { return }
        guard strokes.count < 128 && strokes.reduce(stroke.points.count, { $0+$1.points.count }) <= 16384 else {
            problem = "Drawing limit reached. Undo a stroke or send this sketch first."
            return
        }
        strokes.append(stroke)
        redo = []
        problem = nil
    }

    func submit(chat: CADChatState, state: ReviewState, provider: CADChatProvider, model: String) async -> Bool {
        guard !busy, !strokes.isEmpty else { return false }
        busy = true
        defer { busy = false }
        var packet: JSONObject = ["action":"sketch", "project":key.project, "branch":key.branch,
            "width":Int(size.width), "height":Int(size.height), "strokes":strokes.map(\.packet)]
        if let base { packet["base"] = base }
        if markup, let run, let png {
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
            let fallback = markup ? "Preview the change marked on this design." : "Build a first CAD draft from my sketch."
            guard chat.sendSketch(handle, text: text.isEmpty ? fallback : text, provider: provider,
                                  model: model, viewing: run, selected: state.part, edge: state.topology) else {
                throw ReviewError.invalid(chat.error ?? "Connect your chat account and try again.")
            }
            state.followAgent = true
            return true
        } catch { problem = error.localizedDescription; return false }
    }
}

struct SketchChatSheet: View {
    @ObservedObject var pad: SketchPad
    let title: String
    let close: () -> Void
    let send: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Label("Sketch & Chat", systemImage: "pencil.and.outline").font(.title2.bold())
                Text(title).foregroundStyle(.secondary).lineLimit(1)
                Spacer()
                if pad.snapshot != nil {
                    Picker("Surface", selection: $pad.markup) {
                        Text("Mark up view").tag(true)
                        Text("Blank").tag(false)
                    }.labelsHidden().pickerStyle(.segmented).frame(width: 202)
                        .disabled(!pad.strokes.isEmpty)
                        .help("Clear the strokes before changing the background. Both edit this project.")
                        .onChange(of: pad.markup) { _, _ in pad.redo = [] }
                }
            }
            HStack(spacing: 12) {
                ForEach(SketchStroke.Tool.allCases, id: \.self) { item in
                    Button { pad.tool = item } label: {
                        Image(systemName: item.symbol).font(.system(size: 16)).frame(width: 30, height: 28)
                            .background(pad.tool == item ? Color.accentColor.opacity(0.18) : Color.clear, in: RoundedRectangle(cornerRadius: 6))
                    }.buttonStyle(.plain).help(item.rawValue.capitalized).accessibilityLabel(item.rawValue.capitalized)
                }
                Divider().frame(height: 22)
                ForEach(SketchStroke.Ink.allCases, id: \.self) { item in
                    Button { pad.ink = item } label: {
                        Circle().fill(item.color).frame(width: 20, height: 20)
                            .overlay { if item == pad.ink { Image(systemName: "checkmark").font(.caption.bold()).foregroundStyle(.white) } }
                    }.buttonStyle(.plain).help(item.rawValue.capitalized).accessibilityLabel(item.rawValue.capitalized)
                }
                Spacer()
                Button("Undo", systemImage: "arrow.uturn.backward") { _ = pad.undo() }.disabled(pad.strokes.isEmpty)
                Button("Redo", systemImage: "arrow.uturn.forward") {
                    if let next = pad.redo.popLast() { pad.strokes.append(next) }
                }.disabled(pad.redo.isEmpty).keyboardShortcut("z", modifiers: [.command,.shift])
                Button("Clear") { pad.redo += pad.strokes.reversed(); pad.strokes = [] }.disabled(pad.strokes.isEmpty)
            }
            surface
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(.quaternary.opacity(0.4), in: RoundedRectangle(cornerRadius: 10))
            TextField(pad.markup ? "What should change at the mark?" : "What are you making? Add a known dimension if you have one.",
                      text: $pad.note, axis: .vertical).lineLimit(2...4).textFieldStyle(.roundedBorder)
            if let issue = pad.problem {
                Text(issue).foregroundStyle(.red).font(.callout).textSelection(.enabled)
            }
            HStack {
                Text("Chat receives this drawing and note. Review the CAD before applying.")
                    .font(.callout).foregroundStyle(.secondary)
                Spacer()
                Button("Cancel", action: close).keyboardShortcut(.cancelAction)
                Button(pad.busy ? "Saving…" : "Start modeling", action: send)
                    .disabled(pad.strokes.isEmpty || pad.note.utf8.count > 4000)
                    .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
            }
        }
        .padding(20).frame(width: 844, height: 620).disabled(pad.busy)
        .interactiveDismissDisabled(pad.busy || !pad.strokes.isEmpty)
        .background(MoveUndoKeys { pad.undo() })
    }

    private var surface: some View {
        Canvas { context, size in
            let scale = size.width / pad.size.width
            context.scaleBy(x: scale, y: scale)
            if pad.markup, let background = pad.snapshot {
                context.draw(Image(nsImage: background), in: CGRect(origin: .zero, size: pad.size))
            }
            for stroke in pad.strokes + [pad.drawing].compactMap({ $0 }) {
                if pad.markup { context.stroke(stroke.path, with: .color(.white), lineWidth: 7) }
                context.stroke(stroke.path, with: .color(stroke.ink.color),
                               style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            }
        }
        .background(.white).clipShape(RoundedRectangle(cornerRadius: 6))
        .overlay { RoundedRectangle(cornerRadius: 6).stroke(.gray.opacity(0.4)) }
        .overlay {
            GeometryReader { geo in
                Color.clear.contentShape(Rectangle()).gesture(
                    DragGesture(minimumDistance: 0).onChanged { event in
                        @MainActor func point(_ p: CGPoint) -> CGPoint {
                            CGPoint(x: max(0, min(pad.size.width-1, p.x*pad.size.width/geo.size.width)),
                                    y: max(0, min(pad.size.height-1, p.y*pad.size.height/geo.size.height)))
                        }
                        pad.drag(from: point(event.startLocation), to: point(event.location))
                    }.onEnded { _ in pad.finishStroke() })
            }
        }.aspectRatio(pad.size, contentMode: .fit)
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
                    Image(nsImage: image).resizable().scaledToFit().frame(width: 500).padding()
                }
            } else { Label("Sketch", systemImage: "pencil.and.outline").font(.caption) }
        }.task(id: url) { image = NSImage(contentsOf: url) }
    }
}
