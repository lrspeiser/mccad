import UniformTypeIdentifiers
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
    weak var workspace: OutpaceWorkspace?
    var productionContext: ((String, String?) -> JSONObject?)?
    private var designDiagram: [String:String]?
    private var guideStep: GuideStepView?
    func displayGuide(_ selection: GuideStepView?) {
        guideStep = selection
        publishContext()
    }

    func displayedDiagram(_ info:[String:String]?) {
        designDiagram = info
        publishContext()
    }

    @Published private(set) var openedFileID: String?
    @Published private(set) var options: [ReviewItem] = []
    @Published private(set) var active: ReviewItem?
    private var beforeGroupFocus: Set<String>?
    @Published private(set) var contents = SceneContents()
    @Published private(set) var proximity: ProximityPreview?
    @Published private(set) var model: ReviewScene? {
        didSet {
            proximity = nil
            beforeGroupFocus = nil
            contents = SceneContents()
        }
    }
    @Published private(set) var draftProject: String?
    @Published private(set) var comparison: ViewerComparison?
    @Published private(set) var display: ModelDisplay = .solid
    @Published private(set) var assemblyColors: AssemblyColors = .contrast
    @Published private(set) var scaleReference: ScaleReference = .hidden
    @Published private(set) var cadEdges: [CADReviewEdge] = []
    @Published private(set) var pickedEdge: CADReviewEdge?
    @Published private(set) var edgeLoading = false
    private var edgeRequest: UUID?
    private var preset: CameraPreset = .isometric
    private var projection: Projection = .perspective
    private var section: SectionPlane?
    private var baselineHidden = Set<String>()
    private var baselineHighlights = Set<String>()
    private var manualCamera = false
    @Published private(set) var alternateScene: String?

    @Published private(set) var evidence = ReviewEvidence()
    @Published private(set) var motion: MotionReview?
    @Published private(set) var joint: JointReview?
    @Published private(set) var bom: BOMReview?
    @Published private(set) var harness: HarnessReview?
    @Published private(set) var validation: ValidationEvidence?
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
    private var previousOffsets: [[Double]] = []
    @Published private(set) var delta: [Double] = [0, 0, 0]
    @Published private(set) var cameraReset = 0
    @Published var followAgent = true
    @Published var operation: String?
    @Published var problem: String?
    @Published var projectNameConflict: ProjectNameConflict?
    private var liveIDs: Set<String> = []
    private var requested: Set<String> = []
    private var lastFocus: Double = 0
    private var reviewingChatOption = false
    private var focusedProject: CADProjectKey?

    func showProject(_ key: CADProjectKey, item: ReviewItem?) {
        focusedProject = key
        if let item {
            if choose(item) { return }
            let diagnostic = problem
            beginDesign(project: key.project)
            problem = diagnostic
        } else {
            beginDesign(project: key.project)
        }
    }

    func showResult(_ item: ReviewItem) {
        if choose(item) { focusedProject = nil }
    }

    private func beginDesign(project: String) {
        clearCADEdges()
        reviewingChatOption = false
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
        validation = nil
        alternateScene = nil
        structuralField = nil
        bom = nil
        motion = nil
        joint = nil
        motionIndex = 0
        part = nil
        hidden = []
        previousOffsets.removeAll()
        delta = [0, 0, 0]
        requested = []
        candidates = []
        problem = nil
        publishContext()
    }

    func refresh(followResults: Bool = true, files: ((ViewerCommand) throws -> Void)? = nil,
                 preview: ((ViewerCommand) throws -> String)? = nil) {
        do { try AppPaths.ensureWorkspace() }
        catch { problem = error.localizedDescription; return }
        let previous = Dictionary(uniqueKeysWithValues: options.map { ($0.folder, $0) })
        func scan(_ location: URL, sample: Bool) -> [ReviewItem] {
            let urls = (try? FileManager.default.contentsOfDirectory(at: location,
                 includingPropertiesForKeys: [.isDirectoryKey],
                 options: [.skipsHiddenFiles, .skipsPackageDescendants])) ?? []
            return urls.compactMap { url in
                // Published trials are immutable. Avoid decoding hundreds of manifests
                // on each viewer tick. The selected geometry is still hash checked.
                if let cached = previous[url], cached.studyRow != nil { return cached }
                return ReviewItem.load(folder: url, sample: sample)
            }
        }
        let live = scan(AppPaths.workspace.appendingPathComponent("v2"), sample: false)
            .sorted { $0.date == $1.date ? $0.id > $1.id : $0.date > $1.date }
        let demos = scan(AppPaths.samples, sample: true).sorted { $0.id < $1.id }
        let current = live + demos
        if current != options { options = current }
        let newIDs = Set(live.map { $0.id }).subtracting(liveIDs)
        liveIDs = Set(live.map { $0.id })
        func isFocused(_ item: ReviewItem) -> Bool {
            guard let focusedProject else { return true }
            return item.projectID == focusedProject.project && item.branch == focusedProject.branch
        }
        let call = json(AppPaths.workspace.appendingPathComponent("desktop/present.json"))
        let requestedAt = call["updated"] as? Double ?? 0
        if followResults, requestedAt > lastFocus, let id = call["run"] as? String,
           let option = live.first(where: { $0.id == id }) {
            lastFocus = requestedAt
            if isFocused(option) && (draftProject == nil || draftProject == option.projectID) {
                let names = call["highlights"] as? [String] ?? []
                if choose(option, accents: Set(names)), let file = call["viewer_file"] as? String,
                   file != option.viewer.lastPathComponent || alternateScene != nil {
                    showReviewScene(file)
                    highlight(names)
                }
            }
        } else if followResults, draftProject == nil, followAgent, comparison == nil, !reviewingChatOption,
                  let newest = live.first(where: { !$0.iteration && $0.studyRow == nil && newIDs.contains($0.id) && isFocused($0) }) {
            choose(newest)
        } else if followResults, draftProject == nil, active == nil,
                  let first = current.first(where: { !$0.iteration && isFocused($0) }) {
            choose(first)
        }
        receiveViewerCommands(live, library: files, preview:preview)
        publishContext()
    }

    @discardableResult
    func choose(_ item: ReviewItem, accents: Set<String> = []) -> Bool {
        reviewingChatOption = false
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
            let checks = try ValidationEvidence(item)
            comparison = nil
            baselineHidden = []
            baselineHighlights = []
            display = (item.isFlowLayout || item.iterationPhase == "wireframe") ? .wireframe : .solid
            if display == .wireframe {
                let file = item.folder.appendingPathComponent("wireframe.json")
                if let data = try? item.checkedFile(file),
                   let wireframe = try? JSONDecoder().decode(CADWireframe.self, from: data) {
                    scene.loadWireframe(wireframe.polylines_mm)
                }
                scene.setDisplay(display, section: nil)
            }
            preset = .isometric
            projection = .perspective
            section = nil
            manualCamera = false
            model = scene
            contents = SceneContents.load(item,names:scene.names)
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
            validation = checks
            alternateScene = nil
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
            applyAssemblyColors()
            model?.setScaleReference(scaleReference)
            if scaleReference != .hidden { resetCamera() }
            clearCADEdges()
            part = nil
            hidden = []
            previousOffsets.removeAll()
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

    func openRun(_ run: String, iteration: CADIteration? = nil, historical: Bool = false) {
        refresh(followResults: false)
        guard let item = options.first(where: { $0.id == run }) else { return }
        // A checkpoint can grow from a detail into a whole assembly. Fit the new
        // bounds in the same preset unless the user has moved the camera.
        let continuing = active?.projectID == item.projectID && reviewingChatOption
        let pose = continuing && manualCamera ? model?.pose : nil
        let previousPreset = preset
        let previousProjection = projection
        guard choose(item, accents: Set(iteration?.highlights ?? [])) else { return }
        reviewingChatOption = historical || item.editableProject == nil
        if let pose {
            synchronizeCamera(pose)
        } else if continuing {
            preset = previousPreset
            projection = previousProjection
            resetCamera()
        }
        if iteration?.phase == "wireframe" && display != .wireframe { setDisplay(.wireframe) }
        if let changes = iteration?.changes, let errors=model?.poseDiscrepancies(changes), !errors.isEmpty {
            problem = "The view differs from this checkpoint. Check these parts before relying on the pose: " + errors.prefix(5).joined(separator:", ")
        }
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
            if file == nil { applyAssemblyColors() }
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
        var selected = name
        if selected == nil, validation?.robots != nil, let scene = alternateScene,
           scene.hasPrefix("candidate-"), validation?.scenes.contains(scene) == true {
            selected = String(scene.dropLast(4)) + ".step"
        }
        guard let active, operation == nil,
              let file = selected.map({ active.folder.appendingPathComponent($0) }) ?? active.step
        else { return }
        openVerified(file, in: active, label: "Checking STEP", reveal: true)
    }

    func showFabricationFile(_ name: String) {
        guard let active, operation == nil, active.fabricationFiles.contains(name) else { return }
        openVerified(active.folder.appendingPathComponent(name), in: active,
                     label: "Checking fabrication file", reveal: true)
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

    func showReviewScene(_ file: String) {
        guard let active, operation == nil, (validation?.scenes.contains(file) == true || file == active.viewer.lastPathComponent) else { return }
        do {
            let data = try active.checkedFile(active.folder.appendingPathComponent(file))
            let replacement = try ReviewScene(data: data)
            comparison = nil
            geometryMeasurement = nil
            model = replacement
            alternateScene = file == active.viewer.lastPathComponent ? nil : file
            applyAssemblyColors()
            replacement.setScaleReference(scaleReference)
            clearCADEdges()
            select(nil)
            hidden = []
            requested = []
            replacement.setDisplay(display, section: section)
            redraw()
        } catch { problem = error.localizedDescription }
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
        previousOffsets.removeAll()
        delta = [0, 0, 0]
        requested = index == motion.sampleIndex ? Set(motion.sample.occurrences) : []
        model?.applyMotion(motion.frames[index])
        redraw()
    }

    func select(_ key: String?) {
        if let key, model?.names.contains(key) != true { return }
        if part != key { clearCADEdges() }
        pickedEdge = nil
        part = key
        hitPoint = nil
        previousOffsets.removeAll()
        delta = [0, 0, 0]
        redraw()
    }

    func pick(_ key: String?, _ position: SCNVector3?) {
        let hasTranslation = delta.contains { $0 != 0 }
        requested.removeAll()
        select(key)
        if let position, part == key, key != nil, !hasTranslation, motion == nil {
            hitPoint = [Double(position.x) * 1000, -Double(position.z) * 1000, Double(position.y) * 1000]
            publishContext()
        }
    }

    var canShowCADEdges: Bool {
        active?.editableProject != nil && comparison == nil && motion == nil && section == nil &&
            structuralField == nil && !thermalDisplayed && harness == nil && alternateScene == nil &&
            !delta.contains { $0 != 0 }
    }

    var visibleCADEdges: [CADReviewEdge] {
        guard canShowCADEdges, let part, !hidden.contains(part) else { return [] }
        return cadEdges
    }

    var topology: CADTopologyReference? {
        visibleCADEdges.isEmpty ? nil : pickedEdge?.reference
    }

    private func clearCADEdges() {
        edgeRequest = nil
        edgeLoading = false
        cadEdges = []
        pickedEdge = nil
    }

    func toggleCADEdges() {
        if !cadEdges.isEmpty || edgeLoading {
            clearCADEdges()
            redraw()
            return
        }
        guard canShowCADEdges, let active, let project = active.editableProject, let revision = active.revision else { return }
        guard let key = part ?? (model?.names.count == 1 ? model?.names.first : nil) else {
            problem = "Select an occurrence before showing its CAD edges."
            return
        }
        select(key)
        let id = UUID()
        edgeRequest = id
        edgeLoading = true
        let request: JSONObject = [
            "source": ["kind": "native", "project": project, "revision": revision, "branch": active.branch],
            "occurrence": key
        ]
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result { try Self.readCADEdges(request) }
            DispatchQueue.main.async {
                guard self.edgeRequest == id else { return }
                self.edgeLoading = false
                self.edgeRequest = nil
                switch result {
                case .success(let edges): self.cadEdges = edges
                case .failure(let error): self.problem = error.localizedDescription
                }
                self.redraw()
            }
        }
    }

    private static func readCADEdges(_ request: JSONObject) throws -> [CADReviewEdge] {
        let process = Process()
        process.executableURL = Bundle.main.executableURL
        process.arguments = ["--geometry-edges"]
        let input = Pipe()
        let output = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = output
        let bytes = try JSONSerialization.data(withJSONObject: request) + Data([10])
        try process.run()
        try input.fileHandleForWriting.write(contentsOf: bytes)
        try input.fileHandleForWriting.close()
        let reply = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            throw ReviewError.invalid(String(decoding: reply.suffix(500), as: UTF8.self))
        }
        return try JSONDecoder().decode(CADReviewEdges.self, from: reply).edges
    }

    func pickEdge(_ reference: CADTopologyReference) {
        guard let edge = visibleCADEdges.first(where: { $0.unique && $0.reference == reference }) else { return }
        pickedEdge = edge
        hitPoint = nil
        redraw()
    }

    func inspectMeasurement(_ measurement: GeometryReview.Measurement) {
        geometryMeasurement = measurement
        requested = measurement.occurrences
        previousOffsets.removeAll()
        delta = [0, 0, 0]
        redraw()
    }

    func offset(_ axis: Int, _ millimetres: Double) {
        guard part != nil, millimetres.isFinite, (-1000...1000).contains(millimetres) else { return }
        hitPoint = nil
        guard delta[axis] != millimetres else { return }
        previousOffsets.append(delta)
        delta[axis] = millimetres
        redraw()
    }

    @discardableResult
    func undoOffset() -> Bool {
        guard part != nil, let prior = previousOffsets.popLast() else { return false }
        delta = prior
        redraw()
        return true
    }

    func resetPreview() {
        if delta.contains(where: { $0 != 0 }) { previousOffsets.append(delta) }
        delta = [0, 0, 0]
        redraw()
    }

    var canArrange:Bool {
        model != nil && motion == nil && comparison == nil && alternateScene == nil &&
            section == nil && display != .wireframe && !delta.contains(where:{ $0 != 0 }) &&
            !contents.product.isEmpty
    }

    func showMembers(_ members:Set<String>, visible:Bool) {
        guard canArrange, proximity == nil else { return }
        if !members.isDisjoint(with:contents.external) { beforeGroupFocus = nil }
        if visible { hidden.subtract(members) } else { hidden.formUnion(members) }
        requested.subtract(hidden)
        if let part, hidden.contains(part) { select(nil) } else { redraw() }
    }

    func focusProduct(_ group:SceneContents.Group?) {
        guard canArrange, proximity == nil, let model else { return }
        let members = group?.members ?? contents.product
        guard members.isSubset(of:contents.product), let box = model.combinedBounds(members) else { return }
        if group != nil {
            if beforeGroupFocus == nil { beforeGroupFocus = hidden.intersection(contents.external) }
            hidden = contents.product.subtracting(members).union(contents.external)
        } else {
            hidden = beforeGroupFocus ?? hidden.intersection(contents.external)
            beforeGroupFocus = nil
        }
        requested.removeAll()
        model.resetCamera(preset:preset,projection:projection,framing:box)
        manualCamera = false
        cameraReset += 1
        select(nil)
    }

    func placeNear(_ target:SceneContents.Group, side:ProximityPreview.Side = .nearest, gap:Double = 0) {
        guard canArrange, let active, contents.references.contains(target) else { return }
        do {
            let scene:ReviewScene
            if let current = proximity { scene = current.scene }
            else {
                scene = try ReviewScene(data:active.checkedViewer())
                scene.setAssemblyColors(nil,muted:true,references:contents.external)
                select(nil)
            }
            proximity = try scene.placeProduct(contents.product,near:target,side:side,gapMM:gap)
            cameraReset += 1
            publishContext()
        } catch { problem = error.localizedDescription }
    }

    func endPlacement() {
        guard proximity != nil else { return }
        proximity = nil
        publishContext()
    }

    func toggleHide() {
        guard let part else { return }
        if !hidden.insert(part).inserted { hidden.remove(part) }
        redraw()
    }

    /// Show a temporary subset of the actual STEP derivative. No transforms are applied.
    func cableView(_ run:String, only:Set<String>?, focus:Set<String> = [], eye:SIMD3<Float>? = nil, margin:Double = 1) {
        guard active?.id == run, let model, comparison == nil, operation == nil else {return}
        let all=Set(model.names)
        guard (only?.isSubset(of:all) ?? true), focus.isSubset(of:only ?? all) else {
            problem = "The cable parts do not match this CAD version."
            return
        }
        select(nil)
        requested=[]
        beforeGroupFocus=nil
        hidden=only.map { all.subtracting($0) } ?? []
        setAssemblyColors(.materials)
        preset = .isometric
        projection = .parallel
        resetCamera()
        if !focus.isEmpty {
            model.frameIllustration(focus:focus,aspect:0.92,eye:eye,margin:margin)
            cameraReset += 1
        }
        redraw()
    }

    func revealTiePad(_ run:String, name:String) {
        guard let active, active.id == run, operation == nil,
              name.range(of:"^pad_[1-9][0-9]{0,3}$",options:.regularExpression) != nil else {return}
        openVerified(active.folder.appendingPathComponent(name + ".stl"), in:active,
                     label:"Checking fit sample",reveal:true)
    }

    func inspectPair(_ pair:[String]) {
        guard let model,let frame=model.boundsForPair(pair) else { highlight(pair); return }
        hidden=Set(model.names).subtracting(pair)
        requested=Set(pair)
        model.resetCamera(preset:preset, projection:projection, framing:frame)
        manualCamera = false
        cameraReset += 1
        redraw()
    }
    func showAll() {
        beforeGroupFocus = nil
        hidden.removeAll()
        resetCamera()
        redraw()
    }

    func resetCamera() {
        guard let model else { return }
        var frame = model.framingBounds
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

    func setScaleReference(_ value: ScaleReference) {
        scaleReference = value
        model?.setScaleReference(value)
        resetCamera()
    }

    func setAssemblyColors(_ value: AssemblyColors) {
        assemblyColors = value
        applyAssemblyColors()
        redraw()
    }

    var mateLabel: String? {
        guard assemblyColors == .mates, let part else { return nil }
        return evidence.mates.contains { !$0.checkOnly && ($0.parent == part || $0.child == part) }
            ? "Recorded assembly mate" : "No assembly mate recorded"
    }

    private func applyAssemblyColors() {
        guard let model else { return }
        switch assemblyColors {
        case .contrast: model.setAssemblyColors(nil,muted:alternateScene == nil && comparison == nil,
                                              references:contents.external)
        case .materials: model.setAssemblyColors(nil)
        case .occurrences:
            model.setAssemblyColors(Dictionary(uniqueKeysWithValues: model.names.enumerated().map { ($0.element, $0.offset) }))
        case .mates:
            var neighbors: [String: Set<String>] = [:]
            for mate in evidence.mates where !mate.checkOnly {
                neighbors[mate.parent, default: []].insert(mate.child)
                neighbors[mate.child, default: []].insert(mate.parent)
            }
            var groups: [String: Int] = [:]
            var index = 0
            for name in model.names where neighbors[name] != nil && groups[name] == nil {
                var pending = [name]
                while let node = pending.popLast() {
                    guard groups[node] == nil else { continue }
                    groups[node] = index
                    pending.append(contentsOf: neighbors[node] ?? [])
                }
                index += 1
            }
            model.setAssemblyColors(groups)
        }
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
        requested = []
        comparison = nil
        applyAssemblyColors()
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
            highlighted: part == nil ? requested.union(evidence.reportedClashes) : requested, hidden: hidden) ?? []
        if let baseline = comparison?.baseline {
            _ = baseline.update(active: nil, cadOffset: .zero, highlighted: baselineHighlights,
                                hidden: baselineHidden)
        }
        model?.showCADEdges(visibleCADEdges, selected: topology)
        if section == nil, let geometryMeasurement, let witness = geometryMeasurement.witness_mm {
            model?.showMeasurement(witness, passed: geometryMeasurement.passed)
        }
        publishContext()
    }

    // The mounted, hidden editor must never overwrite the visible file's MCP context.
    func publishContext() {
        if let state = visibleContext() {
            writeSelection(state)
        } else {
            try? FileManager.default.removeItem(at: AppPaths.workspace.appendingPathComponent("desktop/selection.json"))
        }
    }

    // Take a fresh snapshot on Send. Never borrow a hidden editor or another file's selection.
    func chatCanvas(_ project: CADProjectKey) -> JSONObject? {
        guard let workspace else { return nil }
        if workspace.page == .assembly {
            guard let thread = workspace.assemblyID, workspace.openingTitle == nil,
                  workspace.placementKey(thread) == project else { return nil }
        } else {
            guard workspace.page == .design, focusedProject == project else { return nil }
            if let item = active, item.projectID != project.project || item.branch != project.branch { return nil }
        }
        guard var snapshot = visibleContext() else { return nil }
        snapshot.removeValue(forKey: "updated")
        var view = snapshot.removeValue(forKey: "viewport") as? JSONObject ?? [:]
        view.removeValue(forKey: "placement")
        for key in ["highlighted","hidden","baseline_highlighted","baseline_hidden"] {
            if let names = view[key] as? [String] {
                view[key + "_count"] = names.count
                view[key] = names.prefix(12).map { String($0.prefix(100)) }
            }
        }
        snapshot["viewport"] = view
        snapshot["candidate_clashes"] = Array(candidates.prefix(10))
        snapshot["recent_changes"] = Array(workspace.visibleChanges.prefix(5))
        return ["editor": workspace.page.rawValue, "panel": workspace.panel?.id ?? "collapsed", "visible": snapshot]
    }

    private func visibleContext() -> JSONObject? {
        if let workspace, workspace.page == .design, let title = workspace.canvasTopic,
           workspace.canvasPage != .model, workspace.visibleResult == nil, !workspace.visibleIllustration,
           let key=workspace.sketchChat?.history.key {
            let view:JSONObject=["editor":"design","canvas":"thread","title":title,"topic":workspace.panel?.id ?? "design"]
            return ["updated":Date().timeIntervalSince1970,"viewport":view,"title":title,
                    "project":key.project,"branch":key.branch]
        }
        if let workspace, let link = workspace.visibleResult {
            let viewport:JSONObject = ["editor":workspace.page.rawValue,"canvas":"result","topic":link.panel.id,
                "title":link.result.title,"result_run":link.run ?? "","source":link.result.tool]
            let key = workspace.page == .assembly ? workspace.placementChat.history.key : workspace.sketchChat?.history.key
            return ["updated":Date().timeIntervalSince1970,"viewport":viewport,"title":link.result.title,
                    "project":key?.project ?? "", "branch":key?.branch ?? "main"]
        }
        if let workspace, workspace.page != .design {
            var viewport: JSONObject = ["editor": workspace.page.rawValue, "canvas": workspace.drawingMode ? "drawing" : "cad"]
            var context: JSONObject = ["updated": Date().timeIntervalSince1970]
            if workspace.page == .assembly {
                context["title"] = String((workspace.openingTitle ?? workspace.assemblyName).prefix(260))
                if workspace.openingTitle == nil, let reference = workspace.placementChat.placement {
                    viewport["placement"] = reference
                    viewport["placement_project"] = workspace.placementChat.history.project
                    viewport["occurrences"] = workspace.partCount
                    viewport["preview"] = workspace.preview
                    viewport["view"] = workspace.stepView
                    viewport["wire_count"] = workspace.inspection?.wires.count ?? 0
                    if let study = workspace.study, study.target == workspace.selectedID, study.revision == workspace.placementRevision {
                        viewport["study"] = ["positions": study.options.count, "qualified": study.qualified,
                            "plane": study.view, "range_mm": study.range_mm, "gap_mm": study.gap_mm] as JSONObject
                    }
                    if let sweep = workspace.sweep, sweep.token == workspace.inspection?.token {
                        viewport["motion"] = ["method": "linear_swept_boxes", "tested": sweep.tested,
                            "possible_contacts": sweep.contacts.count, "distance_mm": sweep.distance] as JSONObject
                    }
                    context["part"] = reference["target"]
                } else { viewport["opening"] = true }
            } else {
                context["title"] = workspace.page == .trials ? "KitBot benchmarks" : "Drivetrain study"
            }
            context["viewport"] = viewport
            return context
        }
        guard let active else {
            if let focusedProject {
                return ["title": "New Project", "project": focusedProject.project,
                                "branch": focusedProject.branch, "updated": Date().timeIntervalSince1970,
                                "viewport": ["editor": "design", "empty": true, "canvas": workspace?.drawingMode == true ? "drawing" : "cad"]]
            }
            return nil
        }
        var state: JSONObject = [
            "title": active.title, "candidate_clashes": Array(candidates.prefix(40)),
            "offset_mm": delta,
            "updated": Date().timeIntervalSince1970
        ]
        if let model {
            var viewport: JSONObject = [
                "canvas": workspace?.drawingMode == true ? "drawing" : "cad",
                "preset": manualCamera ? "manual" : preset.rawValue, "display": display.rawValue,
                "offset_preview": delta.contains { $0 != 0 }, "iteration": active.iteration,
                "camera": model.pose.context, "hidden": hidden.sorted(), "highlighted": requested.sorted()
            ]
            if canArrange, workspace?.drawingMode != true, workspace?.visibleIllustration != true,
               workspace?.panel == .environment || workspace?.panel == .design || workspace?.panel == nil {
                viewport["scene_contents"] = contents.context(hidden:proximity?.hidden ?? hidden)
                if let preview = proximity, workspace?.panel == .environment {
                    viewport["placement_preview"] = preview.context
                    viewport["hidden"] = preview.hidden.sorted()
                    viewport["highlighted"] = [String]()
                    viewport["camera"] = preview.scene.pose.context
                    viewport["preset"] = "preview"
                }
            }
            if let guideStep, guideStep.run == active.id, (workspace?.panel == .make || workspace?.panel == .assembly),
               workspace?.details == false, workspace?.drawingMode == false {
                viewport["assembly_step"] = guideStep.index + 1
                viewport["step_occurrences"] = guideStep.keys.sorted()
                viewport["assembly_illustration"] = true
            }
            if comparison == nil {
                viewport["part_colors"] = assemblyColors.rawValue
                viewport["muted_count"] = model.partShades.count
                if let part, let hex = model.partShades[part] {
                    viewport["part_swatch"] = String(format:"#%06X",hex)
                    viewport["selection_swatch"] = String(format:"#%06X",PartContrast.selected)
                }
            }
            if workspace?.panel == .parts, comparison == nil, workspace?.drawingMode != true,
               let data = productionContext?(active.id, part) { viewport["production"] = data }
            if let alternateScene { viewport["review_scene"] = alternateScene }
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
        if let topology { state["topology"] = topology.context }
        if alternateScene == nil, let project = active.editableProject { state["project"] = project; state["branch"] = active.branch }
        if let hitPoint { state["hit_mm"] = hitPoint }
        if let motion { state["motion_time_s"] = motion.frames[motionIndex].at_s }
        if !active.sample { state["run"] = active.id }
        if let revision = active.revision { state["revision"] = revision }
        return state
    }

    private func writeSelection(_ state: JSONObject) {
        var state = state
        if let workspace {
            var viewport = state["viewport"] as? JSONObject ?? [:]
            viewport["panel"] = workspace.panel?.id ?? "collapsed"
            viewport["details"] = workspace.details
            if workspace.page == .design, !workspace.drawingMode, let designDiagram {
                viewport["design_diagram"] = designDiagram
            }
            viewport["unread"] = workspace.unread
            viewport["recent_changes"] = workspace.visibleChanges
            state["viewport"] = viewport
        }
        if let bytes = try? JSONSerialization.data(withJSONObject: state) {
            try? bytes.write(to: AppPaths.workspace.appendingPathComponent("desktop/selection.json"),
                options: .atomic)
        }
    }

    func copyChange() {
        guard let active, let part else { return }
        let numbers = delta.map { $0.formatted(.number.precision(.fractionLength(0...2))) }.joined(separator: ", ")
        let description = """
        Use Outpace’s desktop_context to inspect my current selection. Review \(active.title) at \(active.revision ?? active.id).
        Check a translation of occurrence \(part) by [\(numbers)] mm in CAD X, Y, Z. Run the exact CAD fit check and present the new revision if the change passes.
        """
        putOnClipboard(description)
    }

    func openCAD(stepReview:Bool = false, onOpen: ((URL) -> Void)? = nil) {
        guard operation == nil else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = []
        if stepReview { panel.allowedContentTypes = ["step","stp"].compactMap { UTType(filenameExtension:$0) } }
        panel.title = stepReview ? "Review STEP without placement" : "Open CAD"
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.begin { [weak self] result in
            guard result == .OK, let chosen = panel.url else { return }
            if let onOpen { onOpen(chosen) } else { self?.openCADFile(chosen) }
        }
    }

    func openCADFile(_ file: URL, copyName: String? = nil) {
        openedFileID = nil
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
                    self.openedFileID = item.id
                } else if let output, arguments.first == "--project",
                          let data = output.data(using: .utf8),
                          let result = try? JSONSerialization.jsonObject(with: data) as? JSONObject,
                          let run = result["run"] as? String,
                          let item = self.options.first(where: { $0.id == run }) {
                    self.openedFileID = item.id
                }
            }
        }
    }
}

extension ReviewState {
    private func receiveViewerCommands(_ live: [ReviewItem], library: ((ViewerCommand) throws -> Void)?,
                                       preview: ((ViewerCommand) throws -> String)?) {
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
            if command.action == .library && library == nil { continue }
            let select = (command.action == .workflow && command.concept != nil) || command.action == .make_guide || command.action == .cad_version
            if (command.action == .design_preview || command.action == .production || select) && preview == nil { continue }
            var receipt: JSONObject = ["id": command.id, "action": command.action.rawValue, "status": "applied"]
            do {
                guard command.created + 600 >= Date().timeIntervalSince1970 else {
                    throw ReviewError.invalid("This viewer command expired before the workspace opened.")
                }
                if command.action == .design_preview || command.action == .production || select, let preview {
                    receipt["selected"] = try preview(command)
                } else if command.action == .library {
                    try library?(command)
                    if command.operation == "empty_trash" { receipt["status"] = "awaiting_confirmation" }
                }
                else { try perform(command, live: live) }
                if workspace?.page != .assembly, let active { receipt["run"] = active.id }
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

    func showComparison(_ report: ViewerComparisonReport, earlier:ReviewItem, later:ReviewItem) throws {
        try report.baseline.asset.verify(earlier)
        try report.candidate.asset.verify(later)
        let baseline = try ReviewScene(data: earlier.checkedViewer())
        guard choose(later) else { throw ReviewError.invalid("Could not display the comparison candidate.") }
        workspace?.navigate(.design)
        comparison = ViewerComparison(report: report, baseline: baseline)
        model?.setAssemblyColors(nil)
        projection = .parallel
        baselineHighlights = Set(report.difference.changes
            .filter { !$0.changes.contains("added") }.map(\.occurrence))
        requested = Set(report.difference.changes
            .filter { !$0.changes.contains("removed") }.map(\.occurrence))
        resetCamera()
        redraw()
    }

    private func perform(_ command: ViewerCommand, live: [ReviewItem]) throws {
        if let workspace, command.action == .workflow, let target = command.panel {
            guard !workspace.inspectingSTEP else { throw ReviewError.invalid("Close the STEP inspection before switching panels.") }
            guard let section = WorkspacePanel.destination(target,placement:workspace.page == .assembly),
                  let project = command.project else { throw ReviewError.invalid("Unknown sidebar section.") }
            let key = CADProjectKey(project: project, branch: command.branch ?? "main")
            if workspace.page == .assembly, workspace.openingTitle == nil, let board = workspace.assemblyID,
               key == workspace.placementKey(board), WorkspacePanel.placementPanels.contains(section) {
                workspace.navigate(section,details:target == "exports")
                return
            }
            if workspace.page == .design, key == focusedProject, active == nil ||
                (active?.projectID == project && active?.branch == key.branch) {
                workspace.navigate(section,details:target == "exports")
                return
            }
            throw ReviewError.invalid("Open the matching file before focusing its sidebar.")
        }
        if let workspace, workspace.page != .design {
            throw ReviewError.invalid("Open the target design in Projects before sending a native viewer command.")
        }
        func resolved(_ asset: ViewerAsset) throws -> ReviewItem {
            guard let item = live.first(where: { $0.id == asset.run }) else {
                throw ReviewError.invalid("The signed result is unavailable in this workspace.")
            }
            try asset.verify(item)
            return item
        }
        switch command.action {
        case .cad_version, .make_guide, .design_preview, .production: throw ReviewError.invalid("Design preview is unavailable.")
        case .library: throw ReviewError.invalid("Projects is unavailable.")
        case .workflow:
            throw ReviewError.invalid("Open a project before choosing a panel.")
        case .open:
            guard let target = command.target, choose(try resolved(target)) else {
                throw ReviewError.invalid("Could not open the signed model.")
            }
            workspace?.navigate(.design)
        case .compare:
            guard let report = command.report else { throw ReviewError.invalid("Comparison has no two models.") }
            let earlier = try resolved(report.baseline.asset)
            let later = try resolved(report.candidate.asset)
            try showComparison(report,earlier:earlier,later:later)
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
                if style.part_colors != nil && (workspace?.page == .assembly || comparison != nil || workspace?.drawingMode == true || alternateScene != nil || structuralField != nil || thermalDisplayed) {
                    throw ReviewError.invalid("Open a single CAD assembly to switch part colors.")
                }
                if let links = style.wiring { scene.showWires(links) }
                if let names = style.hidden {
                    guard Set(names).isSubset(of: Set(scene.names)) else {
                        throw ReviewError.invalid("An occurrence is missing from the displayed model.")
                    }
                    if left { baselineHidden = Set(names) } else { hidden = Set(names) }
                }
                if let colors = style.part_colors { setAssemblyColors(colors) }
                if let newPreset = style.preset { preset = newPreset }
                if let newProjection = style.projection { projection = newProjection }
                if let slice = style.section {
                    switch slice { case let .plane(plane): section = plane; case .off: section = nil }
                }
                setDisplay(style.display ?? display)
                if style.preset != nil || style.projection != nil { resetCamera() }
                if let canvas=style.canvas, let workspace, let chat=workspace.sketchChat {
                    if canvas=="drawing" {
                        guard !left, comparison == nil, !chat.running, let active, !active.iteration else {
                            throw ReviewError.invalid("Open one stationary CAD result before drawing.")
                        }
                        MainActor.assumeIsolated { workspace.startSketch(chat,readOnly:active.projectID != chat.history.project || active.branch != chat.history.key.branch) }
                        guard workspace.drawingMode else { throw ReviewError.invalid("Cannot open Drawing in the current view.") }
                    } else if canvas=="cad" { workspace.drawingMode=false }
                }
            } else {
                throw ReviewError.invalid("Malformed viewer command.")
            }
        }
    }
}

// The isolated test host supplies a private pasteboard.
enum OutpaceClipboard {
    static var board = NSPasteboard.general
}

func putOnClipboard(_ value: String) {
    OutpaceClipboard.board.clearContents()
    OutpaceClipboard.board.setString(value, forType: .string)
}

final class PartView: SCNView {
    var selected: ((String?, SCNVector3?) -> Void)?
    var edges: [CADReviewEdge] = []
    var edgeSelected: ((CADTopologyReference) -> Void)?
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
            let pointer = convert(finish, from: nil)
            if let edge = nearestEdge(to: pointer), let edgeSelected {
                origin = nil
                edgeSelected(edge)
                return
            }
            let found = hitTest(pointer, options: [
                .categoryBitMask: 1, .searchMode: SCNHitTestSearchMode.all.rawValue,
            ]).first(where: { review?.visibleHit($0) ?? true })
            selected?(found?.node.name, found?.worldCoordinates)
        } else {
            reportCamera()
        }
        origin = nil
    }

    private func nearestEdge(to pointer: NSPoint) -> CADTopologyReference? {
        let cursor = SIMD2<Float>(Float(pointer.x), Float(pointer.y))
        var nearest: (distance: Float, depth: Float, edge: CADTopologyReference)?
        for edge in edges where edge.unique {
            let projected = edge.world.map { projectPoint($0) }
            for (a, b) in zip(projected, projected.dropFirst()) {
                guard a.z.isFinite, b.z.isFinite, (0...1).contains(a.z), (0...1).contains(b.z) else { continue }
                let start = SIMD2<Float>(Float(a.x), Float(a.y))
                let difference = SIMD2<Float>(Float(b.x - a.x), Float(b.y - a.y))
                let t = min(1, max(0, simd_dot(cursor - start, difference) / max(0.0001, simd_length_squared(difference))))
                let distance = simd_length(cursor - (start + difference * t))
                let depth = Float(a.z + (b.z - a.z) * CGFloat(t))
                guard distance <= 8 else { continue }
                if let old = nearest,
                   distance > old.distance + 1 || (abs(distance - old.distance) <= 1 && depth >= old.depth) {
                    continue
                }
                nearest = (distance, depth, edge.reference)
            }
        }
        return nearest?.edge
    }
}

struct CanvasView: NSViewRepresentable {
    let model: ReviewScene
    let reset: Int
    let select: (String?, SCNVector3?) -> Void
    var cameraChanged: ((ReviewCameraPose) -> Void)? = nil
    var edges: [CADReviewEdge] = []
    var edgeSelected: ((CADTopologyReference) -> Void)? = nil

    func makeNSView(context: Context) -> PartView {
        let view = PartView()
        view.scene = model.scene
        view.pointOfView = model.camera
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.selected = select
        view.edges = edges
        view.edgeSelected = edgeSelected
        model.drawingView = view
        view.review = model
        view.cameraChanged = cameraChanged
        view.defaultCameraController.inertiaEnabled = cameraChanged == nil
        return view
    }

    func updateNSView(_ view: PartView, context: Context) {
        model.drawingView = view
        view.selected = select
        view.edges = edges
        view.edgeSelected = edgeSelected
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
