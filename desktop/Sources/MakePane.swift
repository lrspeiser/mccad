import SwiftUI

struct MakePane: View {
    struct Bill: Decodable {
        struct Line: Decodable, Identifiable {
            let id, item: String
            let required: Int
            let have, missing: Int?
        }
        let items: [Line]
    }
    struct Mesh: Decodable {
        let run, filename: String
        let triangles, solids: Int
    }
    let run: String?
    var filenames: [String] = []
    var thread: String? = nil
    var revision: Int? = nil
    var selected: PlacementInfo.Part? = nil
    var pending = false
    @State private var file = ""
    @State private var bill: Bill?
    @State private var busy = false
    @State private var failure: String?
    @State private var last: Mesh?
    @State private var find = ""

    private func action(_ op: String, row: Bill.Line? = nil, count: Int? = nil) async {
        guard !busy, thread != nil || run != nil else { return }
        busy = true
        defer { busy = false }
        failure = nil
        var request: JSONObject = ["action":"make", "op":op]
        request["run"] = run
        request["thread"] = thread
        request["revision"] = revision
        if op == "stl" {
            last = nil
            if thread != nil { request["target"] = selected?.id }
            else { request["filename"] = file.isEmpty ? filenames.first : file }
        } else if let row {
            request["item"] = row.id
            request["pieces"] = count
        }
        do {
            let data = try await DesktopWorkflowCommand.run(request)
            try Task.checkCancellation()
            if op == "stl" {
                last = try JSONDecoder().decode(Mesh.self, from: data)
            } else {
                bill = try JSONDecoder().decode(Bill.self, from: data)
            }
        } catch is CancellationError { return }
        catch { failure = error.localizedDescription }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Divider()
            Text("3D printing").fontWeight(.semibold)
            if thread != nil {
                Text(selected.map { $0.name + " · " + $0.id } ?? "Select one part in the viewer or Parts.")
                    .lineLimit(2).font(.callout)
            } else if filenames.count > 1 {
                Picker("Source", selection: $file) {
                    ForEach(filenames, id: \.self) { name in Text(name).tag(name) }
                }
            } else if let first = filenames.first { Text(first).font(.caption) }
            Button("Export STL for slicer") { Task { await action("stl") } }
                .disabled(busy || pending || (thread == nil ? filenames.isEmpty : selected == nil))
            Text(pending ? "Finish the move before exporting." : "Saved geometry in mm. Check scale, orientation and supports in your slicer.")
                .font(.caption).foregroundStyle(.secondary)
            if let last {
                Text("\(last.solids) solids · \(last.triangles) triangles").font(.caption)
                Button("Show STL in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([AppPaths.workspace.appendingPathComponent("v2/\(last.run)/\(last.filename)")])
                }
            }
            if let failure { Text(failure).foregroundStyle(.orange).font(.callout) }
            if busy { ProgressView().controlSize(.small) }
            Divider()
            Text("Inventory").fontWeight(.semibold)
            Text("Enter pieces on hand. A blank count means unknown. Counts are local and do not place orders.")
                .font(.caption).foregroundStyle(.secondary)
            if let bill {
                let missing = bill.items.filter { ($0.missing ?? 0) > 0 }.count
                let unknown = bill.items.filter { $0.have == nil }.count
                Text("\(bill.items.count) lines · \(missing) short · \(unknown) unknown").font(.caption.bold())
                if bill.items.count > 8 {
                    TextField("Filter parts", text: $find).textFieldStyle(.roundedBorder)
                }
                LazyVStack(alignment: .leading, spacing: 10) {
                    ForEach(bill.items.filter { find.isEmpty || $0.item.localizedCaseInsensitiveContains(find) }) { row in
                        StockRow(row: row) { quantity in
                            Task { await action("count", row: row, count: quantity) }
                        }.disabled(busy)
                    }
                }
            }
        }.task {
            file = filenames.first ?? ""
            await action("inventory")
        }.onChange(of: selected?.id) { _, _ in last = nil }
        .onChange(of: file) { _, _ in last = nil }
    }
}

private struct StockRow: View {
    let row: MakePane.Bill.Line
    let save: (Int?) -> Void
    @State private var value = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Divider()
            Text(row.item).font(.callout.weight(.medium)).lineLimit(2).help(row.item)
            HStack {
                Text("Need \(row.required)").font(.caption)
                Spacer()
                if let missing = row.missing {
                    Text(missing > 0 ? "Short \(missing)" : "In stock").foregroundStyle(missing > 0 ? Color.orange : .teal)
                } else { Text("Uncounted").foregroundStyle(.secondary) }
            }.font(.caption)
            HStack {
                TextField("On hand", text: $value).textFieldStyle(.roundedBorder)
                Button("Save") { save(Int(value)) }
                    .disabled(value == (row.have.map(String.init) ?? "") || (!value.isEmpty && !(0...1_000_000_000).contains(Int(value) ?? -1)))
            }.controlSize(.small)
        }.onChange(of: row.have, initial: true) { _, count in value = count.map(String.init) ?? "" }
    }
}
