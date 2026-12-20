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
    var proposed: Set<String>?
    let apply: (ShopInventory)->Void
    @Environment(\.dismiss) private var dismiss
    @State private var error: String?
    @State private var busy = false
    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            Text("My equipment").font(.title2.bold())
            Text("Tell chat what you own or add a row here. Select the circle for your preferred machine across projects on this Mac.")
                .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if let proposed {
                Text(proposed.isEmpty ? "Already listed. Review the saved details below." : "New from chat · Review the highlighted rows, then save.")
                    .foregroundStyle(OutpacePalette.teal)
            }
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
            HStack {
                Text("Default   Name").frame(width:259,alignment:.leading)
                Text("Process").frame(width:152,alignment:.leading)
                Text("Bed W × D (mm)")
            }.font(.caption).foregroundStyle(.secondary)
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    ForEach($draft.machines) { $machine in
                        HStack(spacing:8) {
                            choice(machine.id)
                            TextField("Equipment name",text:$machine.name).frame(width:217)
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
                        }.padding(4).background(proposed?.contains(machine.id) == true ? OutpacePalette.teal.opacity(0.16) : Color.clear,in:RoundedRectangle(cornerRadius:6))
                    }
                }.padding(3)
            }
            Button("Add equipment",systemImage:"plus") {
                let row=ShopMachine()
                draft.machines.insert(row,at:0)
            }.disabled(draft.machines.count >= 64)
            if draft.machines.count > 64 {
                Text("Keep up to 64 entries. Remove unused rows to save.").foregroundStyle(.orange)
            } else if draft.machines.contains(where:{$0.process == "print" && ($0.width <= 0 || $0.depth <= 0)}) {
                Text("Enter your printer’s bed width and depth in millimeters to save.").foregroundStyle(.orange)
            }
            Text("The Bambu Studio preset can slice. Custom printers use bed dimensions only for a centered 3MF. Other machines set the file format. Supplier files are for quotes. Nothing is sent.")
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
                    .disabled(busy || draft.machines.count > 64 || draft.machines.contains{
                        $0.name.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || $0.name.count>100 ||
                        !(1...20000).contains($0.width) || !(1...20000).contains($0.depth)
                    })
            }
        }.padding(22).frame(width:650,height:535).background(OutpacePalette.surface).environment(\.colorScheme,.dark)
    }
    private func choice(_ id:String) -> some View {
        Button { draft.selected=id } label: {
            Image(systemName:draft.active?.id == id ? "largecircle.fill.circle" : "circle")
                .foregroundStyle(OutpacePalette.teal)
        }.buttonStyle(.plain).help("Use first in Make")
    }
}

struct SuggestedMachine: Codable, Equatable {
    let name, process: String
    let width, depth: Double?
    var label: String { name + " · " + ManufacturingChooser.title(process) }
}

extension ShopInventory {
    static let changed = Notification.Name("outpace.workshopChanged")

    mutating func add(_ suggestions: [SuggestedMachine]) -> Set<String> {
        let originalDefault = active?.id
        var added = Set<String>()
        for row in suggestions {
            guard !machines.contains(where: {
                $0.process == row.process && $0.name.localizedCaseInsensitiveCompare(row.name) == .orderedSame
            }) else { continue }
            let machine = ShopMachine(name:row.name, process:row.process,
                width:row.process == "print" ? row.width ?? 0 : 256,
                depth:row.process == "print" ? row.depth ?? 0 : 256)
            machines.insert(machine, at:added.count)
            added.insert(machine.id)
        }
        if active?.id != originalDefault { selected = originalDefault }
        return added
    }
}

struct EquipmentReview: View {
    let suggestions: [SuggestedMachine]
    let saved: (ShopInventory)->Void
    @State private var draft: ShopInventory?
    @State private var added = Set<String>()
    @State private var error: String?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Group {
            if let draft {
                EquipmentEditor(draft:draft, proposed:suggestions.isEmpty ? nil : added) { value in
                    saved(value)
                    NotificationCenter.default.post(name:ShopInventory.changed,object:value)
                }
            } else if let error {
                VStack { Text(error); Button("Close") { dismiss() } }.padding()
            } else { ProgressView("Reading My equipment…").padding(40) }
        }.task {
            do {
                var current = try await GoalMCP().workshop()
                added = current.add(suggestions)
                draft = current
            } catch { self.error = error.localizedDescription }
        }
    }
}
