import SwiftUI

/// Presentation only. Chat history, copy and resend always use the original source.
struct ChatMarkdown: View {
    struct Block: Identifiable {
        let id: Int
        var text = AttributedString()
        var heading: Int?
        var marker: String?
        var indent = 0
        var quote = false
        var code = false
        var columns: [PresentationIntent.TableColumn] = []
        var cells: [[AttributedString]] = []
    }

    // Some clients escape the opening pipe or insert paragraph breaks between rows.
    // Join only pipe rows, outside fenced code. Keep escaped pipes inside cells.
    static func normalize(_ source: String) -> String {
        var output: [String] = []
        var fence: String?
        var afterRow = false
        var blanks = 0
        for line in source.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n") {
            var trimmed = line.trimmingCharacters(in: .whitespaces)
            let marks = String(trimmed.prefix { $0 == trimmed.first && ($0 == "\u{60}" || $0 == "~") })
            if let open = fence {
                output.append(line)
                if marks.hasPrefix(open) && trimmed == marks { fence = nil }
                continue
            }
            if trimmed.isEmpty && afterRow { blanks += 1; continue }
            if marks.count >= 3 { fence = marks }
            if trimmed.hasPrefix("\\|") { trimmed.removeFirst() }
            let row = trimmed.hasPrefix("|") && trimmed.dropFirst().contains("|")
            if !row { output.append(contentsOf: repeatElement("", count: blanks)) }
            output.append(row ? trimmed : line)
            afterRow = row
            blanks = 0
        }
        return output.joined(separator: "\n")
    }

    static func blocks(_ source: String) -> [Block] {
        let fallback = [Block(id: 0, text: AttributedString(source))]
        guard let parsed = try? AttributedString(markdown: normalize(source),
            options: .init(interpretedSyntax: .full, failurePolicy: .returnPartiallyParsedIfPossible))
        else { return fallback }
        var result: [Block] = []
        for run in parsed.runs {
            var text = AttributedString(parsed[run.range])
            text.presentationIntent = nil
            if let url = text.link, !["https", "http", "mailto"].contains(url.scheme?.lowercased() ?? "") {
                text.link = nil
            }
            guard let elements = run.presentationIntent?.components, let leaf = elements.first else {
                return fallback
            }
            if case .tableCell(let col) = leaf.kind,
               let table = elements.last, case .table(let cols) = table.kind {
                guard cols.indices.contains(col), cols.count <= 64 else { return fallback }
                var row = 0
                for element in elements {
                    if case .tableRow(let number) = element.kind { row = number }
                }
                if result.last?.id != table.identity {
                    result.append(Block(id: table.identity, columns: cols))
                }
                let index = result.count - 1
                while result[index].cells.count <= row {
                    result[index].cells.append(Array(repeating: AttributedString(), count: cols.count))
                }
                result[index].cells[row][col].append(text)
            } else {
                if result.last?.id != leaf.identity {
                    var block = Block(id: leaf.identity)
                    var number: Int?
                    for element in elements {
                        switch element.kind {
                        case .header(let level): block.heading = level
                        case .codeBlock: block.code = true
                        case .blockQuote: block.quote = true
                        case .listItem(let ordinal):
                            if number == nil { number = ordinal } else { block.indent += 1 }
                        case .orderedList where block.marker == nil: block.marker = "\(number ?? 1)."
                        case .unorderedList where block.marker == nil: block.marker = "•"
                        default: break
                        }
                    }
                    result.append(block)
                }
                result[result.count - 1].text.append(text)
            }
        }
        return result.isEmpty ? fallback : result
    }

    let content: [Block]
    init(_ source: String) { content = Self.blocks(source) }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            ForEach(content) { block in
                if !block.columns.isEmpty {
                    table(block)
                } else if let level = block.heading {
                    Text(block.text).font(level == 1 ? .title2 : level == 2 ? .title3 : .headline)
                        .fontWeight(.semibold)
                } else if block.code {
                    Text(block.text).font(.system(.callout, design: .monospaced))
                        .padding(8).background(.quaternary, in: RoundedRectangle(cornerRadius: 5))
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if let marker = block.marker { Text(marker).foregroundStyle(.secondary) }
                        Text(block.text).fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.leading, CGFloat(min(block.indent, 4)) * 12 + (block.quote ? 9 : 0))
                    .overlay(alignment: .leading) {
                        if block.quote { Rectangle().fill(.tertiary).frame(width: 3) }
                    }
                }
            }
        }.textSelection(.enabled)
    }

    private func table(_ block: Block) -> some View {
        ScrollView(.horizontal) {
            Grid(horizontalSpacing: 0, verticalSpacing: 0) {
                ForEach(block.cells.indices, id: \.self) { row in
                    GridRow {
                        ForEach(block.columns.indices, id: \.self) { col in
                            let align = block.columns[col].alignment
                            Text(block.cells[row][col])
                                .font(.callout.monospacedDigit())
                                .fontWeight(row == 0 ? .semibold : .regular)
                                .fixedSize(horizontal: true, vertical: true)
                                .padding(.horizontal, 7).padding(.vertical, 6)
                                .gridColumnAlignment(align == .right ? .trailing : align == .center ? .center : .leading)
                        }
                    }
                    .background(Color.primary.opacity(row == 0 ? 0.10 : row.isMultiple(of: 2) ? 0.045 : 0))
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 6))
            .overlay { RoundedRectangle(cornerRadius: 6).stroke(.quaternary) }
        }.accessibilityIdentifier("chat-markdown-table")
    }
}
