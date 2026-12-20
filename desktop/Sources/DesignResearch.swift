import AppKit
import SwiftUI

struct ResearchFinding: Codable, Equatable {
    struct Direction: Codable, Equatable {
        let label, tradeoff, sketch: String
    }
    let title, finding, source, image: String
    let choices: [Direction]
    var key: String?
    var jpeg: Data?
    var unavailable: Bool?
    var selected: String?

    var transcript: String {
        let lines = choices.map { $0.label + " — " + $0.tradeoff }
        return ([title, finding] + lines + [source] + (image.isEmpty ? [] : [image])).joined(separator: "\n")
    }
    var height: CGFloat {
        (image.isEmpty || unavailable == true ? 0 : 155) + (choices.isEmpty ? 0 : 182) + 28
    }
    static func link(_ value: String) -> URL? {
        guard let url = URL(string: value), url.scheme == "https", url.host != nil,
              url.user == nil, url.password == nil else { return nil }
        return url
    }
}

struct ResearchPanel: View {
    let card: ResearchFinding
    let enabled: Bool
    let choose: (String) -> Void
    @State private var enlarged = false

    @State private var compareLarge = false
    private func sketch(_ strokes: String, height:CGFloat = 53) -> some View {
        Canvas { context, size in
            let scale = min(size.width / 100, size.height / 50)
            context.translateBy(x: (size.width - scale * 100) / 2, y: (size.height - scale * 50) / 2)
            let lines = strokes.prefix(640).split(separator: ";")
            for (index, line) in lines.enumerated() {
                var path = Path()
                for pair in line.split(separator: " ") {
                    let xy = pair.split(separator: ",").compactMap { Int($0) }
                    guard xy.count == 2, (0...100).contains(xy[0]), (0...50).contains(xy[1]) else { continue }
                    let point = CGPoint(x: CGFloat(xy[0]) * scale, y: CGFloat(xy[1]) * scale)
                    if path.isEmpty { path.move(to: point) } else { path.addLine(to: point) }
                }
                context.stroke(path, with: .color(index == 0 && lines.count > 1 ? Color.secondary : OutpacePalette.teal),
                               style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
            }
        }.frame(height: height)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !card.image.isEmpty, card.unavailable != true {
                Group {
                    if let bytes = card.jpeg, let image = NSImage(data: bytes) {
                        Button { enlarged.toggle() } label: {
                            Image(nsImage: image).resizable().scaledToFit().frame(maxWidth: .infinity, maxHeight: 144)
                        }.buttonStyle(.plain).accessibilityLabel("Enlarge reference image")
                            .popover(isPresented: $enlarged) {
                                Image(nsImage: image).resizable().scaledToFit().frame(width: 600, height: 385).padding()
                            }
                    } else {
                        ProgressView("Loading reference…").controlSize(.small).frame(maxWidth: .infinity)
                    }
                }.frame(height: 155)
            }
            HStack {
                if let url = ResearchFinding.link(card.source) {
                    Link(destination: url) {
                        Label(url.host ?? "Source", systemImage: "arrow.up.right.square").lineLimit(1)
                    }
                }
                Spacer()
                if let url = ResearchFinding.link(card.image) {
                    Link(card.unavailable == true ? "View image at source" : "Original image", destination: url)
                }
            }.font(.caption).foregroundStyle(OutpacePalette.teal).frame(height: 28)
            if card.choices.count == 2 {
                HStack(spacing: 8) {
                    ForEach(0..<2, id: \.self) { n in
                        let option = card.choices[n]
                        let picked = card.selected == option.label
                        Button { choose(option.label) } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                sketch(option.sketch)
                                Text(option.label).font(.system(size: 13, weight: .semibold)).lineLimit(2)
                                Text(option.tradeoff).font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(3)
                                Spacer(minLength: 0)
                            }.padding(9).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                                .background(OutpacePalette.teal.opacity(picked ? 0.17 : 0.05))
                                .clipShape(RoundedRectangle(cornerRadius: 9))
                                .overlay(RoundedRectangle(cornerRadius: 9).stroke(OutpacePalette.teal.opacity(picked ? 1 : 0.35)))
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain).disabled(!enabled || picked)
                            .accessibilityIdentifier("research-choice-" + String(n))
                            .help("Reply with “" + option.label + "”")
                    }
                }.frame(height: 155)
                HStack {
                Button { compareLarge.toggle() } label: { Label("Enlarge", systemImage:"plus.magnifyingglass") }
                    .buttonStyle(.borderless).popover(isPresented:$compareLarge) {
                        HStack(alignment:.top, spacing:16) {
                            ForEach(0..<2,id:\.self) { i in
                                let option=card.choices[i]
                                VStack(alignment:.leading, spacing:10) {
                                    Text(option.label).font(.headline)
                                    sketch(option.sketch,height:170).background(OutpacePalette.surface)
                                    Text(option.tradeoff).fixedSize(horizontal:false,vertical:true)
                                }.frame(width:330)
                            }
                        }.padding()
                    }
                Text(card.selected.map { "You chose “" + $0 + "”" } ?? "Concept sketches · Choose one or reply below")
                    .lineLimit(1).font(.caption).foregroundStyle(.secondary).frame(height: 27)
                }
            }
        }.tint(OutpacePalette.teal)
    }
}
