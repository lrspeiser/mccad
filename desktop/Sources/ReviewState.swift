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
    @Published private(set) var draftProject: String?
    @Published private(set) var comparison: ViewerComparison?
    @Published private(set) var display: ModelDisplay = .solid
    private var preset: CameraPreset = .isometric
    private var projection: Projection = .perspective
    private var section: SectionPlane?
    private var baselineHidden = Set<String>()
    private var baselineHighlights = Set<String>()
    private var manualCamera = false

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
    @Published private(set) var thermal: ThermalReview?
    @Published private(set) var thermalDisplayed = false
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

    func beginDesign(project: String) {
        draftProject = project
        active = nil
        model = nil
        comparison = nil
        evidence = ReviewEvidence()
        searchTrial = nil
        geometry = nil
        tolerances = nil
        geometryMeasurement = nil
        hitPoint = nil
        structural = nil
        thermal = nil
        thermalDisplayed = false
        mass = nil
        shop = nil
        pcb = nil
        harness = nil
        structuralField = nil
        bom = nil
        motion = nil
        joint = nil
        motionIndex = 0
        part = nil
        hidden = []
        delta = [0, 0, 0]
        requested = []
        candidates = []
        problem = nil
        try? FileManager.default.removeItem(at: AppPaths.workspace.appendingPathComponent("desktop/selection.json"))
    }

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
            if draftProject == nil || draftProject == option.projectID {
                choose(option, accents: Set(call["highlights"] as? [String] ?? []))
            }
        } else if draftProject == nil, followAgent, comparison == nil,
                  let newest = live.first(where: { newIDs.contains($0.id) }) {
            choose(newest)
        } else if draftProject == nil, active == nil, let first = current.first {
            choose(first)
        }
        receiveViewerCommands(live)
        publishContext()
    }

    @discardableResult
    func choose(_ item: ReviewItem, accents: Set<String> = []) -> Bool {
        if active == item && model != nil {
            if comparison != nil { closeComparison() }
            if requested != accents { requested = accents; redraw() }
            return true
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
            let thermalReview = try ThermalReview.load(item)
            let weighing = try MassReview.load(item)
            let delivery = try ShopReview.load(item)
            let electronics = try PCBReview.load(item)
            let cabling = try HarnessReview.load(item)
            comparison = nil
            baselineHidden = []
            baselineHighlights = []
            display = .solid
            preset = .isometric
            projection = .perspective
            section = nil
            manualCamera = false
            model = scene
            searchTrial = trial
            geometry = exact
            tolerances = stackReview
            geometryMeasurement = nil
            hitPoint = nil
            structural = analysis
            thermal = thermalReview
            thermalDisplayed = false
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
            draftProject = nil
            active = item
            var report = ReviewEvidence(item)
            if let summary = thermalReview?.summary {
                let location = [summary.occurrence]
                report.checks.append(CheckRow(
                    id: "thermal-mesh", name: "Thermal mesh comparison",
                    detail: String(format: "%.4g / %.4g °C", summary.mesh_change_c, summary.mesh_tolerance_c),
                    passed: summary.status != "unresolved_mesh", occurrences: location))
                if let limit = summary.limit_c {
                    report.checks.append(CheckRow(
                        id: "thermal-limit", name: "Peak temperature",
                        detail: String(format: "%.4g / %.4g °C", summary.max_temperature_c, limit),
                        passed: summary.status == "within_limits", occurrences: location))
                }
            }
            evidence = report
            part = nil
            hidden = []
            delta = [0, 0, 0]
            requested = accents
            candidates = []
            redraw()
            return true
        } catch {
            problem = error.localizedDescription
            return false
        }
    }

    func openRun(_ run: String) {
        refresh()
        if let item = options.first(where: { $0.id == run }) { choose(item) }
    }

    func showStructuralField(_ field: StructuralReview.Field?) {
        guard let structural,
              showAnalysisField(field?.file, occurrence: structural.summary.occurrence) else { return }
        structuralField = field
    }

    func showThermalField(_ visible: Bool) {
        guard let thermal,
              showAnalysisField(visible ? ThermalReview.viewFile : nil,
                                occurrence: thermal.summary.occurrence) else { return }
        thermalDisplayed = visible
    }

    func showThermalVolume() {
        guard let active, thermal != nil, operation == nil else { return }
        openVerified(active.folder.appendingPathComponent(ThermalReview.volumeFile),
                     in: active, label: "Checking thermal field", reveal: true)
    }

    private func showAnalysisField(_ file: String?, occurrence: String) -> Bool {
        guard let active else { return false }
        do {
            let data = try file.map { try active.checkedFile(active.folder.appendingPathComponent($0)) }
                ?? active.checkedViewer()
            let overlay = try ReviewScene(data: data)
            if file != nil && overlay.names != [occurrence] {
                throw ReviewError.invalid("The field does not match the selected occurrence.")
            }
            model = overlay
            select(nil)
            hidden = []
            requested = []
            redraw()
            return true
        } catch {
            problem = error.localizedDescription
            return false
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

    func showFlatPattern(_ pattern: FlatPatternRow) {
        guard let active, operation == nil else { return }
        openVerified(active.folder.appendingPathComponent(pattern.flat_file), in: active,
                     label: "Checking flat pattern", reveal: true)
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
        guard let model else { return }
        var frame = model.modelBounds
        if let baseline = comparison?.baseline {
            for point in baseline.modelBounds.corners { frame.include(point) }
        }
        model.resetCamera(preset: preset, projection: projection, framing: frame)
        comparison?.baseline.applyCamera(model.pose)
        manualCamera = false
        cameraReset += 1
        publishContext()
    }

    func setPreset(_ value: CameraPreset) {
        preset = value
        resetCamera()
    }

    func setDisplay(_ value: ModelDisplay) {
        display = value
        model?.setDisplay(value, section: section)
        comparison?.baseline.setDisplay(value, section: section)
        redraw()
    }

    func synchronizeCamera(_ pose: ReviewCameraPose) {
        manualCamera = true
        model?.applyCamera(pose)
        comparison?.baseline.applyCamera(pose)
        publishContext()
    }

    func closeComparison() {
        comparison = nil
        baselineHidden.removeAll()
        baselineHighlights.removeAll()
        redraw()
    }

    func inspectComparison(_ names: [String]) {
        baselineHighlights = Set(names)
        requested = Set(names)
        redraw()
    }

    func pickBaseline(_ key: String?, _ position: SCNVector3?) {
        if let key, comparison?.baseline.names.contains(key) != true { return }
        baselineHighlights = key.map { [$0] } ?? []
        select(key.flatMap { model?.names.contains($0) == true ? $0 : nil })
    }

    func highlight(_ occurrences: [String]) {
        requested = Set(occurrences)
        redraw()
    }

    func redraw() {
        candidates = model?.update(active: part,
            cadOffset: SIMD3(Float(delta[0]), Float(delta[1]), Float(delta[2])),
            highlighted: requested.union(evidence.reportedClashes), hidden: hidden) ?? []
        if let baseline = comparison?.baseline {
            _ = baseline.update(active: nil, cadOffset: .zero, highlighted: baselineHighlights,
                                hidden: baselineHidden)
        }
        if section == nil, let geometryMeasurement, let witness = geometryMeasurement.witness_mm {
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
        if let model {
            var viewport: JSONObject = [
                "preset": manualCamera ? "manual" : preset.rawValue, "display": display.rawValue,
                "camera": model.pose.context, "hidden": hidden.sorted(), "highlighted": requested.sorted()
            ]
            if let section { viewport["section"] = section.context }
            if let comparison {
                viewport["baseline_run"] = comparison.report.baseline.asset.run
                viewport["baseline_camera"] = comparison.baseline.pose.context
                viewport["baseline_hidden"] = baselineHidden.sorted()
                viewport["baseline_highlighted"] = baselineHighlights.sorted()
            }
            state["viewport"] = viewport
        }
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
        process.standardOutput = pipe
        process.standardError = pipe
        DispatchQueue.global(qos: .userInitiated).async {
            var trouble: String?
            var lastLine: String?
            do {
                try process.run()
                let diagnostic = pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                if process.terminationStatus != 0 {
                    trouble = String(decoding: diagnostic.suffix(2400), as: UTF8.self)
                } else {
                    lastLine = String(decoding: diagnostic, as: UTF8.self)
                        .split(whereSeparator: \.isNewline).last.map(String.init)
                }
            } catch { trouble = error.localizedDescription }
            let outcome = trouble
            let output = lastLine
            DispatchQueue.main.async {
                self.operation = nil
                if let projectFile, outcome?.contains("PROJECT_EXISTS:") == true {
                    self.projectNameConflict = ProjectNameConflict(file: projectFile)
                } else {
                    self.problem = outcome
                }
                self.refresh()
                if let output, arguments.first == "--install",
                   let item = self.options.first(where: { $0.revision == output && $0.step?.lastPathComponent == "original.step" }) {
                    self.choose(item)
                } else if let output, arguments.first == "--project",
                          let data = output.data(using: .utf8),
                          let result = try? JSONSerialization.jsonObject(with: data) as? JSONObject,
                          let run = result["run"] as? String,
                          let item = self.options.first(where: { $0.id == run }) {
                    self.choose(item)
                }
            }
        }
    }
}

extension ReviewState {
    private func receiveViewerCommands(_ live: [ReviewItem]) {
        let directory = AppPaths.workspace.appendingPathComponent("desktop/commands")
        let files = (try? FileManager.default.contentsOfDirectory(at: directory,
                     includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? []
        let pending: [(URL, ViewerCommand)] = files.compactMap { file in
            guard file.pathExtension == "json",
                  let bytes = try? Data(contentsOf: file), bytes.count <= 512 * 1024,
                  let command = try? JSONDecoder().decode(ViewerCommand.self, from: bytes),
                  command.id == file.deletingPathExtension().lastPathComponent
            else { return nil }
            return (file, command)
        }
        for (file, command) in pending.sorted(by: { $0.1.created < $1.1.created }).prefix(24) {
            var receipt: JSONObject = ["id": command.id, "action": command.action.rawValue, "status": "applied"]
            do {
                guard command.created + 600 >= Date().timeIntervalSince1970 else {
                    throw ReviewError.invalid("This viewer command expired before the workspace opened.")
                }
                try perform(command, live: live)
                if let active { receipt["run"] = active.id }
            } catch {
                receipt["status"] = "rejected"
                receipt["error"] = error.localizedDescription
            }
            let destination = directory.appendingPathComponent(command.id + ".receipt")
            if let encoded = try? JSONSerialization.data(withJSONObject: receipt),
               (try? encoded.write(to: destination, options: .atomic)) != nil {
                try? FileManager.default.removeItem(at: file)
            }
        }
    }

    private func perform(_ command: ViewerCommand, live: [ReviewItem]) throws {
        func resolved(_ asset: ViewerAsset) throws -> ReviewItem {
            guard let item = live.first(where: { $0.id == asset.run }) else {
                throw ReviewError.invalid("The signed result is unavailable in this workspace.")
            }
            try asset.verify(item)
            return item
        }
        switch command.action {
        case .open:
            guard let target = command.target, choose(try resolved(target)) else {
                throw ReviewError.invalid("Could not open the signed model.")
            }
        case .compare:
            guard let report = command.report else { throw ReviewError.invalid("Comparison has no two models.") }
            let earlier = try resolved(report.baseline.asset)
            let later = try resolved(report.candidate.asset)
            let baseline = try ReviewScene(data: earlier.checkedViewer())
            guard choose(later) else { throw ReviewError.invalid("Could not display the comparison candidate.") }
            comparison = ViewerComparison(report: report, baseline: baseline)
            projection = .parallel
            baselineHighlights = Set(report.difference.changes
                .filter { !$0.changes.contains("added") }.map(\.occurrence))
            requested = Set(report.difference.changes
                .filter { !$0.changes.contains("removed") }.map(\.occurrence))
            resetCamera()
            redraw()
        case .highlight, .style:
            let left = comparison != nil && comparison?.report.baseline.asset.run == command.run
            guard let run = command.run, left || run == active?.id,
                  let scene = left ? comparison?.baseline : model else {
                throw ReviewError.invalid("This command refers to a model that is no longer displayed.")
            }
            if command.action == .highlight, let mode = command.mode {
                let names = Set(command.occurrences ?? [])
                guard names.isSubset(of: Set(scene.names)) else {
                    throw ReviewError.invalid("An occurrence is missing from the displayed model.")
                }
                switch mode {
                case .highlight:
                    if left { baselineHighlights = names } else { requested = names }
                case .isolate:
                    if left { baselineHidden = Set(scene.names).subtracting(names) }
                    else { hidden = Set(scene.names).subtracting(names) }
                case .clear:
                    if left { baselineHighlights.removeAll(); baselineHidden.removeAll() }
                    else { requested.removeAll(); hidden.removeAll() }
                }
                redraw()
            } else if command.action == .style, let style = command.style {
                if let names = style.hidden {
                    guard Set(names).isSubset(of: Set(scene.names)) else {
                        throw ReviewError.invalid("An occurrence is missing from the displayed model.")
                    }
                    if left { baselineHidden = Set(names) } else { hidden = Set(names) }
                }
                if let newPreset = style.preset { preset = newPreset }
                if let newProjection = style.projection { projection = newProjection }
                if let slice = style.section {
                    switch slice { case let .plane(plane): section = plane; case .off: section = nil }
                }
                setDisplay(style.display ?? display)
                if style.preset != nil || style.projection != nil { resetCamera() }
            } else {
                throw ReviewError.invalid("Malformed viewer command.")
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
    weak var review: ReviewScene?
    var cameraChanged: ((ReviewCameraPose) -> Void)?

    private func refreshCameraTarget() {
        if let target = review?.cameraTarget {
            defaultCameraController.target = SCNVector3(target.x, target.y, target.z)
        }
    }

    private func reportCamera() {
        if let cameraChanged, let camera = pointOfView {
            let point = defaultCameraController.target
            cameraChanged(ReviewCameraPose(node: camera, target: SIMD3(Float(point.x), Float(point.y), Float(point.z))))
        }
    }

    override func mouseDragged(with event: NSEvent) {
        super.mouseDragged(with: event)
        reportCamera()
    }

    override func scrollWheel(with event: NSEvent) {
        refreshCameraTarget()
        super.scrollWheel(with: event)
        reportCamera()
    }

    override func magnify(with event: NSEvent) {
        refreshCameraTarget()
        super.magnify(with: event)
        reportCamera()
    }
    var reset = -1
    private var origin: NSPoint?
    override func mouseDown(with event: NSEvent) {
        origin = event.locationInWindow
        refreshCameraTarget()
        super.mouseDown(with: event)
    }
    override func mouseUp(with event: NSEvent) {
        super.mouseUp(with: event)
        guard let start = origin else { return }
        let finish = event.locationInWindow
        if hypot(finish.x - start.x, finish.y - start.y) < 5 {
            let found = hitTest(convert(finish, from: nil), options: [
                .categoryBitMask: 1, .searchMode: SCNHitTestSearchMode.all.rawValue,
            ]).first(where: { review?.visibleHit($0) ?? true })
            selected?(found?.node.name, found?.worldCoordinates)
        } else {
            reportCamera()
        }
        origin = nil
    }
}

struct CanvasView: NSViewRepresentable {
    let model: ReviewScene
    let reset: Int
    let select: (String?, SCNVector3?) -> Void
    var cameraChanged: ((ReviewCameraPose) -> Void)? = nil

    func makeNSView(context: Context) -> PartView {
        let view = PartView()
        view.scene = model.scene
        view.pointOfView = model.camera
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.selected = select
        view.review = model
        view.cameraChanged = cameraChanged
        view.defaultCameraController.inertiaEnabled = cameraChanged == nil
        return view
    }

    func updateNSView(_ view: PartView, context: Context) {
        view.selected = select
        view.review = model
        view.cameraChanged = cameraChanged
        view.defaultCameraController.inertiaEnabled = cameraChanged == nil
        if view.scene !== model.scene || view.reset != reset {
            view.scene = model.scene
            view.pointOfView = model.camera
            view.reset = reset
        }
    }
}
