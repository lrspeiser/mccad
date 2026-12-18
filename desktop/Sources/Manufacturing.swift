import SwiftUI
import CryptoKit
import UniformTypeIdentifiers

struct ManufacturingReceipt: Codable {
    struct File: Codable, Identifiable {
        let filename, sha256: String
        let bytes: Int
        var id: String { filename }
        var ext: String { (filename as NSString).pathExtension.lowercased() }
        var title: String {
            if ext == "zip" { return "All files · ZIP" }
            if filename.contains("-bend-layout") { return "Bend layout · DXF" }
            if filename.hasPrefix("flat-") { return "Blank · " + ext.uppercased() }
            return ext.uppercased()
        }
    }
    let run, revision, folder, label, process, warning: String
    let part: String?
    let files: [File]

    func checkedURL(_ file: File) throws -> URL {
        let base = AppPaths.workspace.resolvingSymlinksInPath().appendingPathComponent("desktop/manufacturing")
        let url = base.appendingPathComponent(folder).appendingPathComponent(file.filename)
        guard folder.range(of:#"^[0-9a-f]{32}$"#,options:.regularExpression) != nil,
              file.filename.range(of:#"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,185}$"#,options:.regularExpression) != nil,
              ["3mf","stl","step","pdf","dxf","svg","csv","zip"].contains(file.ext),
              url.resolvingSymlinksInPath().path == url.path,
              let data = try? Data(contentsOf:url,options:.mappedIfSafe), data.count == file.bytes,
              SHA256.hash(data:data).map({ String(format:"%02x",$0) }).joined() == file.sha256 else {
            throw ReviewError.invalid("File changed or unavailable. Generate it again from this CAD version.")
        }
        return url
    }
}

struct ManufacturingFiles: View {
    let receipt: ManufacturingReceipt
    @State private var error: String?
    @State private var saved: URL?
    @State private var checking = false

    private func use(_ file: ManufacturingReceipt.File, action: String) {
        checking = true
        error = nil
        Task { @MainActor in
            defer { checking = false }
            do {
                let url = try await Task.detached { [receipt] in try receipt.checkedURL(file) }.value
                if action == "show" {
                    NSWorkspace.shared.activateFileViewerSelecting([url])
                } else if action == "open" {
                    let panel = NSOpenPanel()
                    panel.allowedContentTypes = [.applicationBundle]
                    panel.directoryURL = URL(fileURLWithPath:"/Applications")
                    panel.prompt = "Open with"
                    panel.message = "Choose an app for " + file.filename
                    guard panel.runModal() == .OK, let app = panel.url else {return}
                    _ = try await NSWorkspace.shared.open([try receipt.checkedURL(file)],withApplicationAt:app,configuration:.init())
                } else {
                    let panel = NSSavePanel()
                    panel.nameFieldStringValue = file.filename
                    panel.prompt = "Save"
                    guard panel.runModal() == .OK, let dest = panel.url else {return}
                    let bytes = try Data(contentsOf:url)
                    guard SHA256.hash(data:bytes).map({String(format:"%02x",$0)}).joined() == file.sha256 else {
                        throw ReviewError.invalid("The file changed. Generate it again.")
                    }
                    try bytes.write(to:dest,options:.atomic)
                    saved = dest
                }
            } catch { self.error = error.localizedDescription }
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            Text(receipt.label + " · " + ManufacturingChooser.title(receipt.process))
                .font(.callout.bold()).fixedSize(horizontal:false,vertical:true)
            HStack {
                Menu {
                    ForEach(receipt.files) { f in Button(f.title) { use(f,action:"save") } }
                } label: { Label("Save…",systemImage:"arrow.down.to.line") }
                Menu {
                    ForEach(receipt.files.filter{$0.ext != "zip"}) { f in Button(f.title) { use(f,action:"open") } }
                } label: { Label("Open with…",systemImage:"arrow.up.right.square") }
                if let first = receipt.files.first {
                    Button { use(first,action:"show") } label: { Image(systemName:"folder") }.help("Show all files in Finder")
                }
            }.disabled(checking).controlSize(.small)
            Text(receipt.files.map(\.title).joined(separator:"  ·  ")).font(.caption).foregroundStyle(OutpacePalette.teal)
            Text(receipt.warning).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if let saved { Button("Show " + saved.lastPathComponent) { NSWorkspace.shared.activateFileViewerSelecting([saved]) }.buttonStyle(.link) }
            if let error { Text(error).font(.caption).foregroundStyle(.orange) }
        }.padding(10).background(OutpacePalette.teal.opacity(0.07),in:RoundedRectangle(cornerRadius:9))
    }
}

struct ManufacturingChooser: View {
    let project: CADProjectKey
    let report: BuildGuideReport
    let selection: String?
    let step: BuildGuideReport.Step?
    let blocked: String?
    let adapt: (String) -> Void
    var lockSelection = false
    @State private var chosen: String?
    @State private var method: String?
    @State private var receipt: ManufacturingReceipt?
    @State private var failure: String?
    @State private var working = false
    @State private var task: Task<Void,Never>?
    @State private var details = false
    @State private var material = ""
    @State private var finish = ""
    @State private var tolerance = ""

    static let methods = [("print","3D print","3MF, STL, STEP"),("router","CNC router","STEP, flat DXF"),
                          ("mill","CNC mill","PDF, STEP"),("lathe","Lathe","PDF, STEP"),
                          ("laser","Laser cut","SVG, DXF"),("waterjet","Waterjet","DXF"),
                          ("sheet","Sheet metal","DXF, STEP, PDF"),("mold","Injection mold","STEP, PDF"),
                          ("supplier","Supplier packet","ZIP + BOM")]
    static func title(_ id:String) -> String { methods.first{$0.0 == id}?.1 ?? "Assembly BOM" }
    private var items: [BuildGuideReport.Item] {
        let rows = (step.map {report.stepItems($0)} ?? report.items).filter{$0.id.hasPrefix("part:")}
        if lockSelection {
            guard let selection else { return [] }
            return rows.filter { $0.occurrences.contains(selection) }
        }
        if step?.print_step == true {
            let make = Set(report.guide?.instructions.filter{$0.route=="make"}.flatMap(\.items) ?? [])
            return rows.filter{make.contains($0.id)}
        }
        return rows
    }
    private var selected: BuildGuideReport.Item? {
        if let chosen { return items.first{$0.id==chosen} }
        if let selection, let row = items.first(where:{$0.occurrences.contains(selection)}) { return row }
        return items.count == 1 ? items.first : nil
    }
    private func clear() {
        task?.cancel()
        task = nil
        working = false
        failure = nil
        receipt = nil
        method = nil
    }
    private func pick(_ id: String?) {
        clear()
        chosen = id
        material = ""
        finish = ""
        tolerance = ""
        details = false
    }
    private func generate(_ mode:String) {
        clear()
        method = mode
        var choice = ["process":mode]
        if mode != "bom" {
            guard let selected else { return }
            choice["part"] = selected.id
            for (key,value) in [("material",material),("finish",finish),("tolerances",tolerance)] {
                let clean = value.trimmingCharacters(in:.whitespacesAndNewlines)
                if !clean.isEmpty { choice[key] = clean }
            }
        }
        working = true
        task = Task { @MainActor in
            defer { if !Task.isCancelled { working = false } }
            do {
                let result = try await GoalMCP().manufacture(project,run:report.run,choice:choice)
                try Task.checkCancellation()
                guard result.revision == report.revision else { throw ReviewError.invalid("Reload this version.") }
                receipt = result
            } catch { if !Task.isCancelled { failure = error.localizedDescription } }
        }
    }
    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            HStack {
                Label("Part files",systemImage:"cube").fontWeight(.semibold)
                Spacer()
                if step == nil && !lockSelection {
                    Button("Assembly BOM ↓") { generate("bom") }.buttonStyle(.link).disabled(working)
                        .accessibilityIdentifier("make-bom")
                }
            }
            if !items.isEmpty {
                if !lockSelection {
                    Menu {
                        ForEach(items,id:\.id) { item in Button(item.label) { pick(item.id) } }
                    } label: { Text(selected?.label ?? "Pick in CAD or choose a part") }
                    .accessibilityIdentifier("make-part")
                }
                if let selected {
                    HStack {
                        Menu {
                            ForEach(Self.methods,id:\.0) { row in Button(row.1+"  ·  "+row.2) { generate(row.0) } }
                        } label: { Text(method.flatMap{$0=="bom" ? nil : Self.title($0)} ?? "Generate files for…") }
                        .accessibilityIdentifier("make-process")
                        Button { details.toggle() } label: { Image(systemName:"slider.horizontal.3") }
                            .help("Optional material, finish and tolerances")
                    }
                    if details {
                        TextField("Material",text:$material)
                        TextField("Finish",text:$finish)
                        TextField("Critical tolerances",text:$tolerance)
                        Text("Included with drawings and quote requests. CAD stays unchanged.").font(.caption)
                    }
                    if method == nil && step?.print_step == true {
                        Button("Get 3MF, STL & STEP") { generate("print") }
                            .buttonStyle(.borderedProminent).accessibilityIdentifier("make-print-files")
                    }
                    if let method, method != "bom", !working {
                        Button("Ask Agent to adapt for "+Self.title(method)) {
                            let specs = [material,finish,tolerance].filter{!$0.isEmpty}.joined(separator:" · ")
                            adapt("Review \(selected.id) for \(Self.title(method)). \(specs) Use manufacturing_review. Show the issues and compare the current part with an editable alternative for this process. Preserve the mating interfaces, check fit, and compare mass and estimated costs for 1, 100 and 100,000. State assumptions and unknowns. Leave the original intact.")
                        }.buttonStyle(.link).disabled(blocked != nil).help(blocked ?? "Request an editable alternative in CAD Chat")
                    }
                }
            }
            if working {
                HStack { ProgressView().controlSize(.small);Text("Generating files…");Button("Cancel"){clear()} }
            } else if let receipt {
                ManufacturingFiles(receipt:receipt).id(receipt.folder)
            } else if let failure {
                Text(failure).font(.caption).foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true)
                if let method { Button("Try again") { generate(method) } }
            }
        }.onChange(of:selection) { _,_ in pick(nil) }
            .onChange(of:[material,finish,tolerance]) { _,_ in clear() }
            .onDisappear { clear() }
    }
}

/// Scope exports to the exact run and occurrence, even for repeated components.
struct SelectedPartFiles: View {
    let project: CADProjectKey
    let run, selection: String
    let blocked: String?
    let adapt: (String) -> Void
    @State private var report: BuildGuideReport?
    @State private var error: String?

    var body: some View {
        VStack(alignment:.leading) {
            if let report {
                let matches = report.items.filter { $0.id.hasPrefix("part:") && $0.occurrences.contains(selection) }
                if matches.count == 1 {
                    ManufacturingChooser(project:project,report:report,selection:selection,step:nil,
                                         blocked:blocked,adapt:adapt,lockSelection:true)
                } else { Text("No unique manufacturing part matches this selection.") }
            } else if let error { Text(error).foregroundStyle(.orange) }
            else { ProgressView("Looking up part…") }
        }.frame(maxWidth:.infinity,alignment:.leading)
            .task(id:run) {
                do {
                    let value = try await GoalMCP().buildGuide(project, run:run)
                    try Task.checkCancellation()
                    guard value.run == run else { throw ReviewError.invalid("Reopen this CAD result.") }
                    report = value
                } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
            }
    }
}
