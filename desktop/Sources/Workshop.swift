import SwiftUI

struct BedArea: Codable, Equatable {
    let width, depth: Double
    var exclude: [[Double]] = []
    var printer: String?
    var label: String { "\(width.formatted()) × \(depth.formatted()) mm" }
}

struct ShopMachine: Codable, Identifiable, Equatable {
    var id = UUID().uuidString
    var name = ""
    var process = "print"
    var width = 256.0
    var depth = 256.0
    var title: String {
        name + (process == "print" ? " · \(width.formatted()) × \(depth.formatted()) mm" : " · " + ManufacturingChooser.title(process))
    }
}

struct ShopInventory: Codable, Equatable {
    var machines: [ShopMachine]
    var selected: String?
    var studio: BedArea?
    var printers: [ShopMachine] {
        var result = machines.filter{$0.process == "print"}
        if let studio, let name = studio.printer {
            result.insert(ShopMachine(id:"studio", name:name, width:studio.width,depth:studio.depth),at:0)
        }
        return result
    }
    var active: ShopMachine? {
        if let selected { return (printers+machines).first{$0.id == selected} }
        return printers.first
    }
}

struct PlateLayout: Decodable {
    let run: String
    let area: BedArea
    let parts: [String]
    let paths: [String:[[[Double]]]]
    let receipt: ManufacturingReceipt?
}

struct EquipmentEditor: View {
    @State var draft: ShopInventory
    let apply: (ShopInventory)->Void
    @Environment(\.dismiss) private var dismiss
    @State private var error: String?
    @State private var busy = false
    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            Text("My equipment").font(.title2.bold())
            Text("Choose what to use first across projects on this Mac. Sizes are in millimeters.").foregroundStyle(.secondary)
            if let studio = draft.studio {
                HStack {
                    choice("studio")
                    Label(studio.printer ?? "Bambu Studio",systemImage:"printer")
                    Spacer()
                    Text(studio.label)
                }
                Text("From Bambu Studio · Change the slicer preset there, then refresh Make.").font(.caption).foregroundStyle(.secondary)
            }
            Divider()
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    ForEach($draft.machines) { $machine in
                        HStack(spacing:8) {
                            choice(machine.id)
                            TextField("Equipment name",text:$machine.name).frame(minWidth:140)
                            Picker("Type", selection:$machine.process) {
                                ForEach(ManufacturingChooser.methods,id:\.0) { item in Text(item.1).tag(item.0) }
                            }.labelsHidden().frame(width:152)
                            if machine.process == "print" {
                                TextField("Width",value:$machine.width,format:.number).frame(width:62).help("Bed width in mm")
                                Text("×")
                                TextField("Depth",value:$machine.depth,format:.number).frame(width:62).help("Bed depth in mm")
                            } else { Spacer() }
                            Button {
                                if draft.selected == machine.id { draft.selected = nil }
                                draft.machines.removeAll{$0.id == machine.id}
                            } label: {Image(systemName:"minus.circle")}.buttonStyle(.plain).help("Remove from My equipment")
                        }
                    }
                }.padding(3)
            }
            Button("Add equipment",systemImage:"plus") {
                let row=ShopMachine()
                draft.machines.append(row)
                draft.selected=row.id
            }.disabled(draft.machines.count >= 64)
            Text("Custom printers use a centered 3MF without machine settings. Only the detected preset can slice locally.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if let error { Text(error).foregroundStyle(.orange) }
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Save equipment") {
                    busy = true
                    Task { @MainActor in
                        defer { busy = false }
                        do {
                            try await GoalMCP().saveWorkshop(draft)
                            apply(draft)
                            dismiss()
                        } catch { self.error = error.localizedDescription }
                    }
                }.keyboardShortcut(.defaultAction)
                    .disabled(busy || draft.machines.contains{
                        $0.name.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || $0.name.count>100 ||
                        !(1...20000).contains($0.width) || !(1...20000).contains($0.depth)
                    })
            }
        }.padding(22).frame(width:650,height:456).background(OutpacePalette.surface).environment(\.colorScheme,.dark)
    }
    private func choice(_ id:String) -> some View {
        Button { draft.selected=id } label: {
            Image(systemName:draft.active?.id == id ? "largecircle.fill.circle" : "circle")
                .foregroundStyle(OutpacePalette.teal)
        }.buttonStyle(.plain).help("Use first in Make")
    }
}
