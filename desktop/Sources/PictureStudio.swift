import AppKit
import SwiftUI

struct PictureCheck: Decodable {
    struct Elevation: Decodable {
        let view: String
        let iou: Double
        let matched_openings, expected_openings: Int
        var detail: String {
            view.capitalized + String(format: " · %.1f%% overlap · %d of %d matched openings", iou * 100, matched_openings, expected_openings)
        }
    }
    let front, right: Elevation?
    let status, mode, scope: String
    let iou, width_mm: Double
    let matched_openings, expected_openings: Int
    let assumptions: [String]
    let checks: [String: Bool]

    var detail: String {
        String(format: "%.1f%% projected overlap · %d of %d openings · %@ wide",
               iou * 100, matched_openings, expected_openings, DisplayUnits.preferred.length(width_mm))
    }
}

struct PictureDraft: Decodable {
    let run, handle, revision: String
    let can_commit: Bool
    let image_check: PictureCheck
    var label: String { image_check.right != nil ? "Three-view part" : image_check.mode == "paired" ? "Two-view part" : image_check.mode == "turned" ? "Turned profile" : "Extruded outline" }
    var detail: String { "Saved " + label.lowercased() + " from the picture tool. " + image_check.detail + (image_check.front.map { ". " + $0.detail } ?? "") + (image_check.right.map { ". " + $0.detail } ?? "") + ". " + image_check.assumptions.joined(separator: ". ") }
    var base: String?
}

struct PictureStudio: View {
    @AppStorage(DisplayUnits.key) private var measures = DisplayUnits.metric
    let project: CADProjectKey
    let base: String?
    let file: WorkflowFile?
    let files: [WorkflowFile]
    @Binding var plan: [[CGPoint]]
    @Binding var elevation: [[CGPoint]]
    @State private var frontID = ""
    @Binding var right: [[CGPoint]]
    @State private var rightID = ""
    @State private var editView = "Top"
    private var paired: Bool { mode == "paired" || mode == "three" }
    private var showingFront: Bool { paired && editView == "Front" }
    private var showingRight: Bool { mode == "three" && editView == "Right" }
    private var rightFile: WorkflowFile? {
        files.first { $0.id == rightID && $0.id != file?.id && $0.id != frontID && $0.media_type.hasPrefix("image/") }
    }
    private var frontFile: WorkflowFile? {
        files.first { $0.id == frontID && $0.id != file?.id && $0.media_type.hasPrefix("image/") }
    }
    private var loops: [[CGPoint]] {
        get { showingRight ? right : showingFront ? elevation : plan }
        nonmutating set { if showingRight { right = newValue } else if showingFront { elevation = newValue } else { plan = newValue } }
    }
    private var missing: Bool {
        (file == nil && plan.isEmpty) || (paired && frontFile == nil && elevation.isEmpty) || (mode == "three" && rightFile == nil && right.isEmpty)
    }
    let preview: (PictureDraft) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var tool = "Pen"
    @State private var stroke = [CGPoint]()
    @State private var mode = "flat"
    @State private var width = ""
    @State private var thickness = ""
    @State private var material = 1200
    @State private var holes = true
    @State private var foreground = "auto"
    @State private var threshold = ""
    @State private var error: String?
    @State private var busy = false

    private func shape(_ points: [CGPoint]) -> [CGPoint] {
        guard let a = points.first, let b = points.last, tool != "Pen" else { return points }
        if tool == "Box" {
            return [a, CGPoint(x: b.x, y: a.y), b, CGPoint(x: a.x, y: b.y)]
        }
        let center = CGPoint(x: (a.x+b.x)/2, y: (a.y+b.y)/2)
        let rx = abs(a.x-b.x)/2, ry = abs(a.y-b.y)/2
        return (0..<96).map { i in
            let angle = CGFloat(i) * .pi / 48
            return CGPoint(x: center.x + rx*cos(angle), y: center.y + ry*sin(angle))
        }
    }

    private var canvas: some View {
        Canvas { ctx, _ in
            for (i, points) in (loops + [shape(stroke)]).enumerated() {
                guard !points.isEmpty else { continue }
                var path = Path()
                path.addLines(points)
                path.closeSubpath()
                ctx.fill(path, with: .color(i == 0 ? Color.teal.opacity(0.6) : Color.white))
                ctx.stroke(path, with: .color(i == 0 ? Color.teal : Color.indigo), lineWidth: 1.5)
            }
        }
        .frame(width: 600, height: 300).background(.white)
        .contentShape(Rectangle())
        .gesture(DragGesture(minimumDistance: 0).onChanged { event in
            let p = CGPoint(x: min(596, max(3, event.location.x)), y: min(296, max(3, event.location.y)))
            if let last = stroke.last, hypot(p.x-last.x, p.y-last.y) < 1.4 { return }
            if stroke.count < 2048 { stroke.append(p) }
        }.onEnded { _ in
            if stroke.count >= (tool == "Pen" ? 3 : 2), loops.count < 17 { loops.append(shape(stroke)) }
            stroke.removeAll()
        })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(file?.filename ?? "Draw a part").font(.title2.bold()).lineLimit(1)
            if paired {
                HStack {
                    Picker("Edit", selection: $editView) {
                        Text("Top").tag("Top")
                        Text("Front").tag("Front")
                        if mode == "three" { Text("Right").tag("Right") }
                    }.pickerStyle(.segmented).frame(width: 205)
                    Picker(showingRight ? "Right reference" : "Front reference", selection: showingRight ? $rightID : $frontID) {
                        Text(showingRight ? "Draw right view" : "Draw front view").tag("")
                        ForEach(files.filter { $0.id != file?.id && (!showingRight || $0.id != frontID) && $0.media_type.hasPrefix("image/") }) { candidate in
                            Text(candidate.filename).tag(candidate.id)
                        }
                    }
                }
                Text(mode == "three" ? "Match top and front widths. Right view spans the top depth, front edge on the left." : "Show the same left and right ends in both views. Width calibrates both drawings.").font(.caption)
            }
            if let source = showingRight ? rightFile : showingFront ? frontFile : file, let image = NSImage(contentsOf: source.localFile) {
                Image(nsImage: image).resizable().scaledToFit().frame(width: 600, height: 300)
                HStack {
                    Picker("Foreground", selection: $foreground) {
                        ForEach(["auto", "dark", "light", "alpha", "ink"], id: \.self) { Text($0.capitalized) }
                    }
                    TextField("Threshold 1–254", text: $threshold).frame(width: 135)
                    Toggle("Keep holes", isOn: $holes)
                }
            } else {
                HStack {
                    Picker("Tool", selection: $tool) {
                        ForEach(["Pen", "Box", "Ellipse"], id: \.self) { Text($0) }
                    }.pickerStyle(.segmented)
                    Button("Undo") { _ = loops.popLast() }.disabled(loops.isEmpty)
                    Button("Clear") { loops = [] }.disabled(loops.isEmpty)
                }
                canvas
                Text("Drag the outline first, then draw openings inside it. Each stroke closes on release.").font(.callout)
            }
            Picker("Build", selection: $mode) {
                Text("Flat extrusion").tag("flat")
                Text("Revolve upright profile").tag("turned")
                Text("Top + front").tag("paired")
                Text("Three views").tag("three")
            }.pickerStyle(.segmented).onChange(of: mode) { _, _ in editView = "Top" }
            HStack {
                LengthField(placeholder: "Overall width (" + measures.symbol + ")", mm: $width)
                if mode == "flat" { LengthField(placeholder: "Thickness (" + measures.symbol + ")", mm: $thickness) }
                Picker("Density", selection: $material) {
                    Text("Plastic · 1200").tag(1200)
                    Text("Aluminum · 2700").tag(2700)
                    Text("Steel · 7800").tag(7800)
                }.frame(width: 212)
            }
            Text("Density in kg/m³. Leave dimensions blank for a provisional preview. Check perspective and hidden detail.").font(.caption).foregroundStyle(.secondary)
            if base != nil { Text("Applying this preview replaces the current geometry in a new revision.").foregroundStyle(.orange) }
            if let error { ScrollView { Text(error).textSelection(.enabled).foregroundStyle(.orange) }.frame(maxHeight: 65) }
            HStack {
                if busy { ProgressView().controlSize(.small); Text("Building and reopening STEP…") }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Preview CAD") { build() }.keyboardShortcut(.defaultAction).disabled(missing)
            }
        }.frame(width: 600).padding(22).disabled(busy).interactiveDismissDisabled(busy)
    }

    private func build() {
        var request: JSONObject = ["action": "picture", "project": project.project, "branch": project.branch,
            "mode": paired ? "paired" : mode, "foreground": foreground, "keep_holes": holes, "density_kg_m3": material]
        if let base { request["base"] = base }
        if let file { request["attachment"] = file.id }
        else {
            let paths = plan.map { $0.map { [Double($0.x), Double($0.y)] } }
            request["drawing"] = ["width": 600, "height": 300, "loops": paths] as JSONObject
        }
        for (key, value) in [("width_mm", width), ("thickness_mm", mode == "flat" ? thickness : ""), ("threshold", threshold)] where !value.isEmpty {
            guard let number = Double(value), number.isFinite, number > 0 else { error = "Enter positive numbers without units."; return }
            request[key] = number
        }
        if paired {
            if let frontFile {
                var front: JSONObject = ["attachment": frontFile.id, "foreground": foreground, "keep_holes": holes]
                if let t = request["threshold"] { front["threshold"] = t }
                request["front"] = front
            } else {
                let paths = elevation.map { $0.map { [Double($0.x), Double($0.y)] } }
                let drawing: JSONObject = ["width": 600, "height": 300, "loops": paths]
                request["front"] = ["drawing": drawing]
            }
        }
        if mode == "three" {
            if let rightFile {
                var input: JSONObject = ["attachment": rightFile.id, "foreground": foreground, "keep_holes": holes]
                if let t = request["threshold"] { input["threshold"] = t }
                request["right"] = input
            } else {
                let paths = right.map { $0.map { [Double($0.x), Double($0.y)] } }
                let drawing: JSONObject = ["width": 600, "height": 300, "loops": paths]
                request["right"] = ["drawing": drawing]
            }
        }
        busy = true
        error = nil
        Task {
            defer { busy = false }
            do {
                let data = try await DesktopWorkflowCommand.run(request)
                var draft = try JSONDecoder().decode(PictureDraft.self, from: data)
                draft.base = base
                dismiss()
                preview(draft)
            } catch { self.error = error.localizedDescription }
        }
    }
}
