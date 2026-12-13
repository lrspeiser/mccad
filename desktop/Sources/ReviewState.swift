import AppKit
import Combine
import SceneKit
import SwiftUI

private final class CADPanelFilter: NSObject, NSOpenSavePanelDelegate {
    let extensions: Set<String>

    init(_ extensions: Set<String>) { self.extensions = extensions }

    func panel(_ sender: Any, validate url: URL) throws {
        guard extensions.contains(url.pathExtension.lowercased()) else {
            throw ReviewError.invalid("Save the native project with the .mccad extension.")
        }
    }
}

struct ProjectNameConflict: Identifiable {
    let file: URL
    var id: URL { file }
}

final class ReviewState: ObservableObject {
    @Published private(set) var options: [ReviewItem] = []
    @Published private(set) var active: ReviewItem?
    @Published private(set) var model: ReviewScene?
    @Published private(set) var evidence = ReviewEvidence()
    @Published private(set) var motion: MotionReview?
    @Published private(set) var joint: JointReview?
    @Published private(set) var bom: BOMReview?
    @Published private(set) var harness: HarnessReview?
    @Published private(set) var pcb: PCBReview?
    @Published private(set) var shop: ShopReview?
    @Published private(set) var mass: MassReview?
    @Published private(set) var searchTrial: SearchTrialReview?
    @Published private(set) var geometry: GeometryReview?
    @Published private(set) var tolerances: ToleranceReview?
    private var geometryMeasurement: GeometryReview.Measurement?
    private var hitPoint: [Double]?
    @Published private(set) var structural: StructuralReview?
    @Published private(set) var structuralField: StructuralReview.Field?
    @Published private(set) var motionIndex = 0
    @Published private(set) var part: String?
    @Published private(set) var hidden: Set<String> = []
    @Published private(set) var candidates: [String] = []
    @Published private(set) var delta: [Double] = [0, 0, 0]
    @Published private(set) var cameraReset = 0
    @Published var followAgent = true
    @Published var operation: String?
    @Published var problem: String?
    @Published var projectNameConflict: ProjectNameConflict?
    private var liveIDs: Set<String> = []
    private var requested: Set<String> = []
    private var lastFocus: Double = 0

    func refresh() {
        do { try AppPaths.ensureWorkspace() }
        catch { problem = error.localizedDescription; return }
        func scan(_ location: URL, sample: Bool) -> [ReviewItem] {
            let urls = (try? FileManager.default.contentsOfDirectory(at: location,
                 includingPropertiesForKeys: [.isDirectoryKey],
                 options: [.skipsHiddenFiles, .skipsPackageDescendants])) ?? []
            return urls.compactMap { ReviewItem.load(folder: $0, sample: sample) }
        }
        let live = scan(AppPaths.workspace.appendingPathComponent("v2"), sample: false)
            .sorted { $0.date == $1.date ? $0.id > $1.id : $0.date > $1.date }
        let demos = scan(AppPaths.samples, sample: true).sorted { $0.id < $1.id }
        let current = live + demos
        if current != options { options = current }
        let newIDs = Set(live.map { $0.id }).subtracting(liveIDs)
        liveIDs = Set(live.map { $0.id })
        let call = json(AppPaths.workspace.appendingPathComponent("desktop/present.json"))
        let requestedAt = call["updated"] as? Double ?? 0
        if requestedAt > lastFocus, let id = call["run"] as? String,
           let option = live.first(where: { $0.id == id }) {
            lastFocus = requestedAt
            choose(option, accents: Set(call["highlights"] as? [String] ?? []))
        } else if followAgent, let newest = live.first(where: { newIDs.contains($0.id) }) {
            choose(newest)
        } else if active == nil, let first = current.first {
            choose(first)
        }
        publishContext()
    }

    func choose(_ item: ReviewItem, accents: Set<String> = []) {
        if active == item && model != nil {
            if requested != accents { requested = accents; redraw() }
            return
        }
        do {
            let scene = try ReviewScene(data: item.checkedViewer())
            let motionReview = try MotionReview.load(item, names: scene.names)
            let jointReview = try JointReview.load(item)
            let bill = try BOMReview.load(item)
            let trial = try SearchTrialReview.load(item)
            let exact = try GeometryReview.load(item)
            let stackReview = try ToleranceReview.load(item)
            let analysis = try StructuralReview.load(item)
            let weighing = try MassReview.load(item)
            let delivery = try ShopReview.load(item)
            let electronics = try PCBReview.load(item)
            let cabling = try HarnessReview.load(item)
            model = scene
            searchTrial = trial
            geometry = exact
            tolerances = stackReview
            geometryMeasurement = nil
            hitPoint = nil
            structural = analysis
            mass = weighing
            shop = delivery
            pcb = electronics
            harness = cabling
            structuralField = nil
            bom = bill
            motion = motionReview
            joint = jointReview
            motionIndex = 0
            if let first = motionReview?.frames.first {
                scene.applyMotion(first)
                scene.resetCamera()
            }
            active = item
            let report = ReviewEvidence(item)
            evidence = report
            part = nil
            hidden = []
            delta = [0, 0, 0]
            requested = accents
            candidates = []
            redraw()
        } catch {
            problem = error.localizedDescription
        }
    }

    func openRun(_ run: String) {
        refresh()
        if let item = options.first(where: { $0.id == run }) { choose(item) }
    }

    func showStructuralField(_ field: StructuralReview.Field?) {
        guard let active, let structural else { return }
        do {
            let data = try field.map { try active.checkedFile(active.folder.appendingPathComponent($0.file)) }
                ?? active.checkedViewer()
            let overlay = try ReviewScene(data: data)
            if field != nil && overlay.names != [structural.summary.occurrence] {
                throw ReviewError.invalid("The field does not match the selected occurrence.")
            }
            model = overlay
            structuralField = field
            select(nil)
            hidden = []
            requested = []
            redraw()
        } catch {
            problem = error.localizedDescription
        }
    }

    func showSTEP(_ name: String? = nil) {
        guard let active, operation == nil,
              let file = name.map({ active.folder.appendingPathComponent($0) }) ?? active.step
        else { return }
        openVerified(file, in: active, label: "Checking STEP", reveal: true)
    }

    func openDrawing() {
        guard let active, let drawing = active.drawing, operation == nil else { return }
        openVerified(drawing, in: active, label: "Checking drawing", reveal: false)
    }

    func showBOMFile(_ name: String) {
        guard let active, bom != nil, operation == nil else { return }
        openVerified(active.folder.appendingPathComponent(name), in: active,
                     label: "Checking worksheet", reveal: true)
    }

    func showShopFile(_ name: String) {
        guard let active, shop != nil, operation == nil else { return }
        openVerified(active.folder.appendingPathComponent(name), in: active,
                     label: "Checking shop file", reveal: true)
    }

    func showHarnessRoute(_ route: HarnessReview.Candidate) {
        guard let active, harness != nil else { return }
        do {
            let data = try route.viewer_file.map {
                try active.checkedFile(active.folder.appendingPathComponent($0))
            } ?? active.checkedViewer()
            model = try ReviewScene(data: data)
            select(nil)
            hidden = []
            requested = []
            redraw()
        } catch { problem = error.localizedDescription }
    }

    func showHarnessCuts() {
        guard let active, harness?.status == "clear", operation == nil else { return }
        openVerified(active.folder.appendingPathComponent("harness-cuts.csv"), in: active,
                     label: "Checking cut list", reveal: true)
    }

    func showPCBFile(_ name: String) {
        guard let active, pcb != nil, operation == nil else { return }
        openVerified(active.folder.appendingPathComponent(name), in: active,
                     label: "Checking board file", reveal: true)
    }

    private func openVerified(_ file: URL, in item: ReviewItem, label: String, reveal: Bool) {
        operation = label
        DispatchQueue.global(qos: .userInitiated).async {
            var failure: String?
            do { _ = try item.checkedFile(file) }
            catch { failure = error.localizedDescription }
            let result = failure
            DispatchQueue.main.async {
                self.operation = nil
                self.problem = result
                guard result == nil else { return }
                if reveal { NSWorkspace.shared.activateFileViewerSelecting([file]) }
                else if !NSWorkspace.shared.open(file) { self.problem = "Could not open the drawing PDF." }
            }
        }
    }

    func setMotionIndex(_ index: Int) {
        guard let motion, motion.frames.indices.contains(index) else { return }
        motionIndex = index
        delta = [0, 0, 0]
        requested = index == motion.sampleIndex ? Set(motion.sample.occurrences) : []
        model?.applyMotion(motion.frames[index])
        redraw()
    }

    func select(_ key: String?) {
        if let key, model?.names.contains(key) != true { return }
        part = key
        hitPoint = nil
        delta = [0, 0, 0]
        redraw()
    }

    func pick(_ key: String?, _ position: SCNVector3?) {
        let hasTranslation = delta.contains { $0 != 0 }
        select(key)
        if let position, part == key, key != nil, !hasTranslation, motion == nil {
            hitPoint = [Double(position.x) * 1000, -Double(position.z) * 1000, Double(position.y) * 1000]
            publishContext()
        }
    }

    func inspectMeasurement(_ measurement: GeometryReview.Measurement) {
        geometryMeasurement = measurement
        requested = measurement.occurrences
        delta = [0, 0, 0]
        redraw()
    }

    func offset(_ axis: Int, _ millimetres: Double) {
        guard part != nil, millimetres.isFinite, (-1000...1000).contains(millimetres) else { return }
        hitPoint = nil
        delta[axis] = millimetres
        redraw()
    }

    func resetPreview() {
        delta = [0, 0, 0]
        redraw()
    }

    func toggleHide() {
        guard let part else { return }
        if !hidden.insert(part).inserted { hidden.remove(part) }
        redraw()
    }

    func showAll() {
        hidden.removeAll()
        redraw()
    }

    func resetCamera() {
        model?.resetCamera()
        cameraReset += 1
    }

    func highlight(_ occurrences: [String]) {
        requested = Set(occurrences)
        redraw()
    }

    func redraw() {
        candidates = model?.update(active: part,
            cadOffset: SIMD3(Float(delta[0]), Float(delta[1]), Float(delta[2])),
            highlighted: requested.union(evidence.reportedClashes), hidden: hidden) ?? []
        if let geometryMeasurement, let witness = geometryMeasurement.witness_mm {
            model?.showMeasurement(witness, passed: geometryMeasurement.passed)
        }
        publishContext()
    }

    private func publishContext() {
        guard let active else { return }
        var state: JSONObject = [
            "title": active.title, "candidate_clashes": Array(candidates.prefix(40)),
            "offset_mm": delta,
            "updated": Date().timeIntervalSince1970
        ]
        if let part { state["part"] = part }
        if let project = active.editableProject { state["project"] = project; state["branch"] = active.branch }
        if let hitPoint { state["hit_mm"] = hitPoint }
        if let motion { state["motion_time_s"] = motion.frames[motionIndex].at_s }
        if !active.sample { state["run"] = active.id }
        if let revision = active.revision { state["revision"] = revision }
        if let bytes = try? JSONSerialization.data(withJSONObject: state) {
            try? bytes.write(to: AppPaths.workspace.appendingPathComponent("desktop/selection.json"),
                options: .atomic)
        }
    }

    func copyChange() {
        guard let active, let part else { return }
        let numbers = delta.map { $0.formatted(.number.precision(.fractionLength(0...2))) }.joined(separator: ", ")
        let description = """
        Use McCAD’s desktop_context to inspect my current selection. Review \(active.title) at \(active.revision ?? active.id).
        Check a translation of occurrence \(part) by [\(numbers)] mm in CAD X, Y, Z. Run the exact CAD fit check and present the new revision if the change passes.
        """
        putOnClipboard(description)
    }

    func openCAD() {
        guard operation == nil else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = []
        panel.title = "Open CAD"
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.begin { [weak self] result in
            guard result == .OK, let chosen = panel.url else { return }
            self?.openCADFile(chosen)
        }
    }

    func openCADFile(_ file: URL, copyName: String? = nil) {
        let suffix = file.pathExtension.lowercased()
        if suffix == "mccad" {
            var arguments = ["--project", "open", file.path]
            if let copyName { arguments += ["--as", copyName] }
            runCADOperation("Opening " + file.lastPathComponent, arguments, projectFile: file)
        } else if suffix == "kicad_pcb" {
            runCADOperation("Importing " + file.lastPathComponent, ["--project", "board", file.path])
        } else if ["step", "stp", "iges", "igs", "brep"].contains(suffix) {
            runCADOperation("Importing " + file.lastPathComponent, ["--install", file.path])
        } else {
            problem = "Choose a STEP, IGES, BREP, .mccad or .kicad_pcb file."
        }
    }

    func saveProject() {
        guard operation == nil, let project = active?.editableProject,
              let revision = active?.revision else { return }
        let panel = NSSavePanel()
        let filter = CADPanelFilter(["mccad"])
        panel.delegate = filter
        panel.isExtensionHidden = false
        panel.nameFieldStringValue = project + ".mccad"
        panel.title = "Save editable project"
        guard withExtendedLifetime(filter, { panel.runModal() }) == .OK,
              let file = panel.url else { return }
        saveProjectFile(file, project: project, revision: revision, replace: true)
    }

    func saveProjectFile(_ file: URL, project: String, revision: String, replace: Bool = false) {
        var args = ["--project", "save", project, revision, file.path]
        if replace { args.append("--replace") }
        runCADOperation("Saving " + file.lastPathComponent, args)
    }

    private func runCADOperation(_ label: String, _ arguments: [String], projectFile: URL? = nil) {
        guard operation == nil else { return }
        operation = label
        let process = Process()
        process.executableURL = Bundle.main.executableURL
        process.arguments = arguments
        let pipe = Pipe()
        process.standardOutput = FileHandle.nullDevice
        process.standardError = pipe
        DispatchQueue.global(qos: .userInitiated).async {
            var trouble: String?
            do {
                try process.run()
                let diagnostic = pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                if process.terminationStatus != 0 {
                    trouble = String(decoding: diagnostic.suffix(2400), as: UTF8.self)
                }
            } catch { trouble = error.localizedDescription }
            let outcome = trouble
            DispatchQueue.main.async {
                self.operation = nil
                if let projectFile, outcome?.contains("PROJECT_EXISTS:") == true {
                    self.projectNameConflict = ProjectNameConflict(file: projectFile)
                } else {
                    self.problem = outcome
                }
                self.refresh()
            }
        }
    }
}

func putOnClipboard(_ value: String) {
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(value, forType: .string)
}

final class PartView: SCNView {
    var selected: ((String?, SCNVector3?) -> Void)?
    var reset = -1
    private var origin: NSPoint?
    override func mouseDown(with event: NSEvent) {
        origin = event.locationInWindow
        super.mouseDown(with: event)
    }
    override func mouseUp(with event: NSEvent) {
        super.mouseUp(with: event)
        guard let start = origin else { return }
        let finish = event.locationInWindow
        if hypot(finish.x - start.x, finish.y - start.y) < 5 {
            let found = hitTest(convert(finish, from: nil), options: [.categoryBitMask: 1])
            selected?(found.first?.node.name, found.first?.worldCoordinates)
        }
        origin = nil
    }
}

struct CanvasView: NSViewRepresentable {
    let model: ReviewScene
    let reset: Int
    let select: (String?, SCNVector3?) -> Void

    func makeNSView(context: Context) -> PartView {
        let view = PartView()
        view.scene = model.scene
        view.pointOfView = model.camera
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.selected = select
        return view
    }

    func updateNSView(_ view: PartView, context: Context) {
        view.selected = select
        if view.scene !== model.scene || view.reset != reset {
            view.scene = model.scene
            view.pointOfView = model.camera
            view.reset = reset
        }
    }
}
