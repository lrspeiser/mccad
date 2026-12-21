import AppKit
import CryptoKit
import Foundation

typealias JSONObject = [String: Any]

func json(_ url: URL) -> JSONObject {
    guard let bytes = try? Data(contentsOf: url),
          let obj = try? JSONSerialization.jsonObject(with: bytes) as? JSONObject
    else { return [:] }
    return obj
}

enum AppPaths {
    static var workspace: URL {
        let environment = ProcessInfo.processInfo.environment
        if let override = environment["MCCAD_OUT"], !override.isEmpty {
            return URL(fileURLWithPath: override, isDirectory: true)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/McCAD/Workspace", isDirectory: true)
    }

    static var engine: URL {
        Bundle.main.resourceURL!.appendingPathComponent("Engine", isDirectory: true)
    }

    static var samples: URL {
        Bundle.main.resourceURL!.appendingPathComponent("Samples", isDirectory: true)
    }

    static func ensureWorkspace() throws {
        try FileManager.default.createDirectory(at: workspace.appendingPathComponent("desktop"),
           withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    }

    static var agentConfig: String {
        let command = Bundle.main.executableURL!.path
        var server: JSONObject = ["command": command, "args": ["--mcp"]]
        if let path = ProcessInfo.processInfo.environment["MCCAD_OUT"], !path.isEmpty {
            server["env"] = ["MCCAD_OUT": workspace.path]
        }
        let value = ["mcpServers": ["mccad": server]]
        guard let bytes = try? JSONSerialization.data(withJSONObject: value,
             options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
        else { return command }
        return String(decoding: bytes, as: UTF8.self)
    }
}

struct ReviewItem: Identifiable, Equatable {
    static let viewerNames = ["trial-wired.glb", "wired.glb", "robot.glb", "assembly.glb", "single.glb", "original.glb"]

    let id: String
    let title: String
    let subtitle: String
    let folder: URL
    let viewer: URL
    let step: URL?
    let drawing: URL?
    let revision: String?
    let editableProject: String?
    let projectID: String?
    let branch: String
    let sample: Bool
    let validationTab: WorkflowTab?
    let studyRow: StudyRow?
    let iterationPhase: String?
    var iteration: Bool { iterationPhase != nil }
    var hasCableReview:Bool = false
    var isFlowLayout: Bool {
        guard iteration, let label=json(folder.appendingPathComponent("manifest.json"))["label"] as? String else { return false }
        return label.hasPrefix("Space claim · ")
    }
    let date: Date
    var versionLabel: String? = nil

    static func load(folder: URL, sample: Bool) -> ReviewItem? {
        let manifest = json(folder.appendingPathComponent("manifest.json"))
        guard let files = manifest["sha256"] as? [String: String],
              let name = viewerNames.first(where: {
                  files[$0] != nil &&
                  FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path)
              })
        else { return nil }
        let pin = manifest["source"] as? JSONObject
        let rev = (manifest["revision"] ?? pin?["revision"] ?? manifest["source"]) as? String
        let demo = json(folder.appendingPathComponent("sample.json"))
        let provenance = json(folder.appendingPathComponent("provenance.json"))
        let run = folder.lastPathComponent
        if !sample && run.range(of: "^[a-f0-9]{32}$", options: .regularExpression) == nil {
            return nil
        }
        let title = (files["wire-review.json"] != nil ? "Electrical · routed CAD" : nil) ?? demo["title"] as? String ?? provenance["title"] as? String ?? ((provenance["project"] ?? manifest["project"]) as? String)?
            .replacingOccurrences(of: "-", with: " ")
            .capitalized ?? "CAD assembly"
        let isPreview = (manifest["status"] as? String) == "preview"
        let branch = (manifest["branch"] ?? pin?["branch"]) as? String ?? "main"
        let state = (branch == "main" ? "" : branch + " · ") + (isPreview ? "Preview" : "Revision")
        let step = isPreview ? nil : ["trial-wired.step", "wired.step", "finished.step", "drivetrain.step", "assembly.step", "original.step", "cam-remaining.step", "cam-target.step"]
            .first(where: {
                files[$0] != nil &&
                FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path)
            }).map { folder.appendingPathComponent($0) }
        let study = (manifest["native_motion"] as? JSONObject)?["status"] as? String
        let revisionLabel = rev.map { state + " " + String($0.prefix(8)) }
        let runLabel = study.map { "Motion " + $0 + " · " + String((rev ?? "").prefix(8)) }
        let drawing = ["drawing.pdf", "shop.pdf"].first { files[$0] != nil }
            .map { folder.appendingPathComponent($0) }
        let drawingLabel = drawing.map { _ in "Drawing review · " + String((rev ?? "").prefix(8)) }
        let jointLabel = (manifest["joint_check"] as? JSONObject).map { _ in
            "Fastener review · " + String((rev ?? "").prefix(8))
        }
        let bomLabel = (manifest["bom"] as? JSONObject).map { _ in
            "BOM review · " + String((rev ?? "").prefix(8))
        }
        let structure = (manifest["structural"] as? JSONObject).map { _ in
            "Structural review · " + String((rev ?? "").prefix(8))
        }
        let thermal = (manifest["thermal"] as? JSONObject).map { _ in
            "Thermal review · " + String((rev ?? "").prefix(8))
        }
        let massLabel = (manifest["status"] as? String) == "mass_review"
            ? "Mass review · " + String((rev ?? "").prefix(8)) : nil
        let shopLabel = (manifest["shop_release"] as? JSONObject).map { summary in
            let state = summary["state"] as? String
            let label = state == "published" ? "Published shop packet" : state == "blocked" ? "Blocked shop packet" : "Shop packet review"
            return label + " · " + String((rev ?? "").prefix(8))
        }
        let camLabel: String? = switch manifest["status"] as? String {
        case "revision_review" where manifest["machining_review"] != nil:
            (manifest["machining_review"] as? JSONObject)?["status"] as? String == "passed" ? "Machining replay passed" : "Machining replay blocked"
        case "cam_sequence":
            (manifest["report"] as? JSONObject)?["status"] as? String == "passed" ? "Indexed stock passed" : "Indexed stock blocked"
        case "cam_setup": "CAM setup"
        case "cam_simulation":
            (manifest["report"] as? JSONObject)?["status"] as? String == "passed" ? "CAM simulation passed" : "CAM simulation blocked"
        case "cam_posted": "Signed CAM program"
        default: nil
        }
        let pcbLabel = (manifest["eda"] as? JSONObject).map { board in
            let state = manifest["status"] as? String
            let hash = board["board_sha256"] as? String ?? ""
            if state == "ecad_review" {
                let fit = (manifest["ecad"] as? JSONObject)?["status"] as? String
                let label = fit == "conflict" ? "Board fit conflict" : "Board fit clear"
                return label + " · " + String((rev ?? hash).prefix(8))
            }
            let label = state == "eda_plan" ? "Board placement option" : "KiCad board"
            return label + " · " + String(hash.prefix(8))
        }
        let harnessLabel = ((manifest["branch_harness"] ?? manifest["harness"]) as? JSONObject).map { report in
            if let passed = report["passed"] as? Bool { return passed ? "Branch wiring passed" : "Branch wiring blocked" }
            let label = report["status"] as? String == "clear" ? "Harness route clear" : "Harness route blocked"
            return label + " · " + String((rev ?? "").prefix(8))
        }
        let searchLabel = (manifest["search_trial"] as? JSONObject).map { trial in
            let shape = (trial["architecture"] as? String ?? "Design").capitalized
            return shape + (trial["state"] as? String == "passed" ? " · Checks passed" : " · Check failed")
                + " · " + String((trial["candidate"] as? String ?? "").prefix(6))
        }
        let geometryLabel = (manifest["geometry_review"] as? JSONObject).map { _ in
            "Geometry measurements · " + String((rev ?? "").prefix(8))
        }
        let toleranceLabel = (manifest["tolerance_review"] as? JSONObject).map { _ in
            "Tolerance review · " + String((rev ?? "").prefix(8))
        }
        let hybridLabel: String? = (manifest["variant"] as? String) == "fleet-export"
            ? (((manifest["summary"] as? JSONObject)?["failures"] as? [String])?.isEmpty == true
                ? "Intake study · mounts unresolved" : "Rejected intake layout")
            : nil
        let labels: [String?] = [demo["subtitle"] as? String, hybridLabel, camLabel, toleranceLabel, geometryLabel, searchLabel, harnessLabel, pcbLabel, shopLabel, runLabel,
                                 drawingLabel, jointLabel, bomLabel, structure, thermal, massLabel, revisionLabel]
        let subtitle = files["robot-comparison.json"] != nil ? "Robot comparison" : files["image-check.json"] != nil ? "Picture reconstruction" : isPreview ? (revisionLabel ?? "Preview") : (labels.compactMap { $0 }.first ?? "Imported model")
        let project = !sample && !isPreview && rev == provenance["revision"] as? String
            ? provenance["project"] as? String : nil
        let values = try? folder.appendingPathComponent("manifest.json")
            .resourceValues(forKeys: [.contentModificationDateKey])
        return .init(id: sample ? "sample-" + run : run, title: title, subtitle: subtitle,
             folder: folder, viewer: folder.appendingPathComponent(name), step: step, drawing: drawing,
             revision: rev, editableProject: project,
             projectID: (provenance["project"] ?? manifest["project"]) as? String, branch: branch,
             sample: sample,
             validationTab: (files["trial-wiring.json"] != nil || files["wiring.json"] != nil) ? .electrical :
                (files["machining-review.json"] != nil || files["cam-sequence.json"] != nil || files["design-checks.json"] != nil || files["image-check.json"] != nil || files["robot-comparison.json"] != nil ? .cad : nil),
             studyRow: StudyRow(run: run, manifest: manifest), iterationPhase: manifest["iteration_phase"] as? String,
             hasCableReview: files["wire-review.json"] != nil,
             date: values?.contentModificationDate ?? .distantPast,
             versionLabel: isPreview ? (manifest["label"] as? String ?? title) :
                (project != nil && manifest["status"] as? String == "exploratory" ? title : nil))
    }

    var fabricationFiles: [String] {
        let files = json(folder.appendingPathComponent("manifest.json"))["sha256"] as? [String: String] ?? [:]
        return files.keys.filter { name in
            (files["export.json"] != nil && files["placements.json"] != nil &&
                ["assembly.step", "candidate.json", "export.json", "inputs.json", "placements.json"].contains(name)) ||
            ((files["robot-comparison.json"] != nil || files["image-check.json"] != nil) &&
                (["assembly.step", "image-match.png", "front-match.png", "front-mask.png", "right-match.png", "right-mask.png", "image-check.json", "image-mask.png", "source.json", "robot-comparison.json", "inputs.json"].contains(name) ||
                 (name.hasPrefix("candidate-") && (name.hasSuffix(".step") || name.hasSuffix(".csv") || name.hasSuffix(".cir"))))) ||
            name.hasPrefix("part-") && name.hasSuffix(".step") || name.hasSuffix(".dxf")
                || ["trial-wire-cut.csv", "wire-cut.csv", "inspection-plan.csv", "design-checks.json",
                    "trial-wiring.json", "wire-review.json", "wiring.json", "cam-sequence.json", "machining-review.json", "finished.step", "make.csv", "buy.csv", "family-buy.csv", "drill.csv", "shop-release.zip"].contains(name)
        }.sorted()
    }

    func checkedViewer() throws -> Data {
        try checkedFile(viewer)
    }

    func checkedFile(_ file: URL) throws -> Data {
        let manifest = json(folder.appendingPathComponent("manifest.json"))
        let files = manifest["sha256"] as? [String: String]
        let values = try file.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
        // Re-exported AP242 assemblies may exceed the preview budget. Keep the
        // smaller limit for meshes, images and other files parsed by the viewer.
        let maxBytes = (file.pathExtension.lowercased() == "step" ? 2048 : 512) * 1024 * 1024
        guard let expected = files?[file.lastPathComponent], values.isRegularFile == true,
              let length = values.fileSize, (1...maxBytes).contains(length)
        else { throw ReviewError.invalid("The bundle file is missing or exceeds the app’s size limit.") }
        let bytes = try Data(contentsOf: file, options: .mappedIfSafe)
        let actual = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        guard actual == expected else { throw ReviewError.invalid("The file no longer matches the bundle checksum.") }
        return bytes
    }
}

struct ToleranceReview: Decodable {
    struct Stack: Decodable, Identifiable {
        struct Limits: Decodable {
            let min_mm: Double?
            let max_mm: Double?
        }
        struct Interval: Decodable {
            let min_mm: Double
            let max_mm: Double
            let margin_mm: Double
            let passed: Bool
        }
        struct Statistics: Decodable {
            let within_limits_fraction: Double
            let standard_deviation_mm: Double

            var display: String {
                if standard_deviation_mm > 0 {
                    if within_limits_fraction > 0.99999 { return "> 99.999%" }
                    if within_limits_fraction < 0.00001 { return "< 0.001%" }
                }
                return String(format: "%.3f%%", 100 * within_limits_fraction)
            }
        }
        struct Contribution: Decodable, Identifiable {
            let quantity: String
            let span_mm: Double
            var id: String { quantity }
        }

        let id: String
        let nominal_mm: Double
        let limits: Limits
        let worst_case: Interval
        let statistics: Statistics?
        let sensitivity: [Contribution]
    }

    struct Quantity: Decodable {
        let id: String
        let measurement: GeometryReview.Measurement?
    }

    let stack_checks: [Stack]
    let quantities: [Quantity]
    let worst_case_checks_passed: Bool

    func occurrences(for stack: Stack) -> [String] {
        let ids = Set(stack.sensitivity.map(\.quantity))
        return Array(quantities.filter { ids.contains($0.id) }
            .reduce(into: Set<String>()) { result, quantity in
                if let measured = quantity.measurement { result.formUnion(measured.occurrences) }
            }).sorted()
    }

    static func load(_ item: ReviewItem) throws -> ToleranceReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["tolerance_review"] != nil else { return nil }
        return try JSONDecoder().decode(Self.self,
            from: item.checkedFile(item.folder.appendingPathComponent("tolerance-review.json")))
    }
}

struct GeometryReview: Decodable {
    struct Operand: Decodable {
        struct Reference: Decodable {
            let occurrence: String?
        }
        let reference: Reference?
    }

    struct Measurement: Decodable, Identifiable {
        let id: String
        let metric: String
        let value: Double?
        let unit: String
        let passed: Bool?
        let min_value: Double?
        let max_value: Double?
        let size_mm: [Double]?
        let witness_mm: [[Double]]?
        let first: Operand
        let second: Operand?

        var occurrences: Set<String> {
            Set([first.reference?.occurrence, second?.reference?.occurrence].compactMap { $0 })
        }

        var display: String {
            if let value {
                if unit == "mm" || metric == "radius" {
                    return DisplayUnits.preferred.length(value) + (metric == "radius" ? " radius" : "")
                }
                let suffix = unit == "deg" ? "°" : " " + unit
                return String(format: "%.5g", value) + suffix
            }
            return DisplayUnits.preferred.sizes(size_mm ?? [])
        }
    }

    let measurements: [Measurement]
    let checks_passed: Bool

    static func load(_ item: ReviewItem) throws -> GeometryReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["geometry_review"] != nil else { return nil }
        return try JSONDecoder().decode(Self.self,
            from: item.checkedFile(item.folder.appendingPathComponent("geometry-review.json")))
    }
}

struct SearchTrialReview: Decodable {
    struct Check: Decodable {
        let metric: String
        let actual: Double
        let limit: Double
        let comparison: String
        let passed: Bool

        enum CodingKeys: String, CodingKey {
            case metric, actual, limit, passed
            case comparison = "operator"
        }
    }

    struct Attempt: Decodable {
        let verification: [Check]
    }

    let id: String
    let state: String
    let attempt: Attempt

    static func load(_ item: ReviewItem) throws -> SearchTrialReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["search_trial"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("search-trial.json")
        return try JSONDecoder().decode(Self.self, from: item.checkedFile(file))
    }
}

struct MotionReview {
    struct Pose: Decodable {
        let origin: [Float]
        let rotation: [[Float]]

        var valid: Bool {
            origin.count == 3 && origin.allSatisfy(\.isFinite) && rotation.count == 3 &&
                rotation.allSatisfy { $0.count == 3 && $0.allSatisfy(\.isFinite) }
        }
    }

    struct Frame: Decodable {
        let at_s: Double
        let poses: [String: Pose]
    }

    struct Sample: Decodable {
        let occurrences: [String]
        let at_s: Double
        let distance_mm: Double
        let minimum_mm: Double
        let common_volume_mm3: Double?
    }

    private struct Trace: Decodable {
        let frames: [Frame]
    }

    private struct Report: Decodable {
        let revision: String
        let status: String
        let pair_count: Int
        let query_count: Int
        let witness: Sample?
        let tightest_sample: Sample
        let certified_lower_gap_mm: Double?
    }

    let frames: [Frame]
    private let report: Report
    var status: String { report.status }
    var pairCount: Int { report.pair_count }
    var queryCount: Int { report.query_count }
    var sample: Sample { report.witness ?? report.tightest_sample }
    var lowerGap: Double? { report.certified_lower_gap_mm }
    var sampleIndex: Int { frames.firstIndex(where: { $0.at_s == sample.at_s }) ?? 0 }

    static func load(_ item: ReviewItem, names: [String]) throws -> MotionReview? {
        let file = item.folder.appendingPathComponent("motion-frames.json")
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["native_motion"] != nil else { return nil }
        let decoder = JSONDecoder()
        let trace = try decoder.decode(Trace.self, from: item.checkedFile(file))
        let report = try decoder.decode(Report.self,
            from: item.checkedFile(item.folder.appendingPathComponent("motion.json")))
        let expected = Set(names)
        guard report.revision == item.revision, (2...242).contains(trace.frames.count),
              trace.frames.allSatisfy({ frame in
                  frame.at_s.isFinite && Set(frame.poses.keys) == expected &&
                      frame.poses.values.allSatisfy(\.valid)
              }),
              zip(trace.frames, trace.frames.dropFirst()).allSatisfy({ $0.0.at_s < $0.1.at_s }),
              trace.frames.contains(where: { $0.at_s == (report.witness ?? report.tightest_sample).at_s })
        else { throw ReviewError.invalid("The motion trace does not match the CAD revision.") }
        return MotionReview(frames: trace.frames, report: report)
    }
}

struct JointReview: Decodable {
    struct Issue: Decodable, Identifiable {
        let code: String
        let occurrences: [String]
        var id: String { ([code] + occurrences).joined(separator: "/") }
        var title: String { JointReview.title(code) }
    }

    struct FitSite: Decodable, Identifiable {
        let id: String
        let bolt: String
        let issues: [Issue]
    }

    struct Fit: Decodable {
        let grip_mm: Double?
        let issues: [Issue]
        let sites: [FitSite]
    }

    struct Check: Decodable {
        let mode: String
        let demand: Double
        let capacity: Double
        let units: String
        let utilization: Double?
        let passed: Bool
        let required: Bool
        let occurrence: String?
        var title: String { JointReview.title(mode) }
    }

    struct ResultSite: Decodable, Identifiable {
        let site: String
        let bolt: String
        let modes: [Check]
        var id: String { site }
        var controlling: Check? {
            modes.filter(\.required).max {
                ($0.utilization ?? .infinity) < ($1.utilization ?? .infinity)
            }
        }
    }

    struct Result: Decodable, Identifiable {
        let load: String
        let scenario: String
        let status: String
        let missing: [String]
        let sites: [ResultSite]
        var id: String { scenario + "/" + load }
        var title: String { JointReview.title(scenario) + " · " + JointReview.title(load) }
    }

    let status: String
    let fit: Fit
    let cases: [Result]
    var issues: [Issue] { fit.issues + fit.sites.flatMap(\.issues) }

    static func title(_ label: String) -> String {
        switch label {
        case "within_inputs": return "Within supplied limits"
        case "over_limit": return "Capacity exceeded"
        case "fit_failed": return "Fit check flagged"
        case "retention_unverified": return "Retention unverified"
        case "linear_shear_tension": return "Combined shear and tension"
        default: return label.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    static func load(_ item: ReviewItem) throws -> JointReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["joint_check"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("joint-check.json")
        let bytes = try item.checkedFile(file)
        return try JSONDecoder().decode(JointReview.self, from: bytes)
    }
}

struct BOMReview: Decodable {
    struct Summary: Decodable {
        let batch: Int
        let occurrences_per_unit: Int
        let issue_count: Int
        let orders_needing_review: Int
    }

    struct Part: Decodable, Identifiable {
        let id: String
        let name: String
        let quantity: Int
        let method: String
        let occurrences: [String]
        let issues: [String]
    }

    struct Offer: Decodable {
        let item: String
        let product_url: URL
        let currency: String?
        let pack_qty: Int?
        let lead_days: Int?
    }

    struct Demand: Decodable {
        let ref: String
        let purpose: String
    }

    struct Order: Decodable, Identifiable {
        let vendor: String
        let sku: String
        let offer: Offer
        let pieces_needed: Int
        let on_hand_pieces: Int
        let order_packs: Int?
        let cost_minor: Int?
        let flags: [String]
        let inputs: [Demand]
        var id: String { vendor + "/" + sku }
        var supplier: String {
            ["gobilda": "goBILDA", "andymark": "AndyMark", "mcmaster": "McMaster-Carr",
             "wcp": "WestCoast Products", "rev": "REV Robotics", "adafruit": "Adafruit"][vendor]
                ?? vendor.capitalized
        }
    }

    struct StockPool: Decodable {
        let id: String
        let part_ids: [String]
    }

    let summary: Summary
    let parts: [Part]
    let orders: [Order]
    let stock: [StockPool]?

    static func load(_ item: ReviewItem) throws -> BOMReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["bom"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("bom.json")
        return try JSONDecoder().decode(BOMReview.self, from: item.checkedFile(file))
    }
}

struct HarnessReview: Decodable {
    struct Issue: Decodable {
        let code: String
        let occurrences: [String]
        let actual_mm: Double?
        let required_mm: Double?
        let detail: String?
        var title: String {
            switch code {
            case "harness_cable_interference": "Cable interference"
            case "harness_plug_interference": "Plug withdrawal blocked"
            case "harness_cable_clearance": "Cable clearance below limit"
            case "bend_radius_below_limit": "Bend radius below limit"
            case "pin_net_mismatch": "Pin net mismatch"
            default: code.replacingOccurrences(of: "_", with: " ").capitalized
            }
        }
    }
    struct Bend: Decodable {
        let radius_mm: Double
    }
    struct Candidate: Decodable, Identifiable {
        let id: String
        let length_mm: Double?
        let bends: [Bend]?
        let nearest_clearance_mm: Double?
        let bend_radius_mm: Double
        let viewer_file: String?
        let step_file: String?
        let issues: [Issue]
    }
    let status: String
    let selected: String?
    let candidates: [Candidate]
    let plug_service_travel_mm: Double

    static func load(_ item: ReviewItem) throws -> HarnessReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["harness"] != nil, (manifest["sha256"] as? [String: String])?["harness-fit.json"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("harness-fit.json")
        let report = try JSONDecoder().decode(HarnessReview.self, from: item.checkedFile(file))
        for row in report.candidates {
            let slug = row.id.range(of: "^[a-z][a-z0-9_]{0,47}$", options: .regularExpression) != nil
            let stem = report.selected == row.id ? "assembly" : "route-" + row.id
            guard slug,
                  row.viewer_file == nil || row.viewer_file == stem + ".glb",
                  row.step_file == nil || row.step_file == stem + ".step"
            else { throw ReviewError.invalid("The harness report contains invalid route filenames.") }
        }
        return report
    }
}

struct PCBReview: Decodable {
    struct Issue: Decodable {
        let code: String
        let occurrences: [String]
        let overlap_mm3: Double?
        let ref: String?
        var title: String {
            switch code {
            case "solid_interference": "Solid interference"
            case "connector_access_blocked": "Connector access blocked"
            case "mounting_hole_mismatch": "Mounting hole mismatch"
            default: code.replacingOccurrences(of: "_", with: " ").capitalized
            }
        }
    }
    struct Mount: Decodable {
        let hole: String
        let occurrence: String
        let passed: Bool
        let radial_gap_mm: Double?
    }
    let status: String
    let issues: [Issue]
    let mounting: [Mount]
    let checked_envelopes: [String]

    static func load(_ item: ReviewItem) throws -> PCBReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["eda"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("ecad-fit.json")
        return try JSONDecoder().decode(PCBReview.self, from: item.checkedFile(file))
    }
}

struct ShopReview: Decodable {
    struct Summary: Decodable {
        let state: String
        let profile: String
        let blocking_count: Int
        let exception_count: Int
    }
    struct Issue: Decodable {
        let id: String
        let target: String?
        let severity: String
        struct Measurement: Decodable {
            let actual_mm: Double
            let nominal_mm: Double
            let tolerance_mm: Double
        }
        let measurement: Measurement?

        var title: String {
            switch id {
            case "dimension_x_outside_tolerance": "X span outside tolerance"
            case "dimension_y_outside_tolerance": "Y span outside tolerance"
            case "dimension_z_outside_tolerance": "Z span outside tolerance"
            case "assembly_geometry_unresolved": "Assembly geometry unresolved"
            case "supplier_availability_unverified": "Supplier availability unverified"
            case "supplier_lead_time_unknown": "Supplier lead time unknown"
            default: id.replacingOccurrences(of: "_", with: " ").capitalized
            }
        }
    }
    struct File: Decodable {
        let name: String
    }
    struct Publication: Decodable {
        let reviewer: String
        let scope: String
    }
    struct Bill: Decodable {
        struct Part: Decodable {
            let id: String
            let occurrences: [String]
        }
        let parts: [Part]
    }
    struct Contents: Decodable {
        let summary: Summary
        let issues: [Issue]
        let files: [File]
        let engineering_records: [EngineeringRecord]?
        let evidence_claims: [EvidenceClaim]?
    }
    struct EngineeringRecord: Decodable, Identifiable {
        struct Scope: Decodable {
            let kind: String
            let id: String?
        }
        let id: String
        let title: String
        let scope: Scope
        let disposition: String
        let files: [String: String]
    }
    struct EvidenceClaim: Decodable, Identifiable {
        let id: String
        let satisfied: Bool
    }

    let contents: Contents
    let published: Publication?
    let parts: [Bill.Part]

    static func load(_ item: ReviewItem) throws -> ShopReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard let summary = manifest["shop_release"] as? JSONObject else { return nil }
        func read<T: Decodable>(_ file: String, as type: T.Type) throws -> T {
            try JSONDecoder().decode(type, from: item.checkedFile(item.folder.appendingPathComponent(file)))
        }
        let contents = try read("shop-packet.json", as: Contents.self)
        let published = summary["state"] as? String == "published" ? try read("shop-release.json", as: Publication.self) : nil
        let bill = try read("bom.json", as: Bill.self)
        return ShopReview(contents: contents, published: published, parts: bill.parts)
    }
}

struct MassReview: Decodable {
    struct Grade: Decodable {
        let name: String
        let source: String
    }
    struct Stock: Decodable {
        let sku: String
        let thickness_mm: Double
    }
    struct Part: Decodable, Identifiable {
        let id: String
        let material: Grade?
        let stock: Stock?
        let finish: String?
        let mass_g: Double?
        let issues: [String]
    }

    let status: String
    let mass_g: Double?
    let known_mass_g: Double
    let max_mass_g: Double?
    let mass_range_g: [Double]?
    let center_mm: [Double]?
    let missing_mass_count: Int
    let occurrences: [Part]

    var title: String {
        switch status {
        case "within_limit": "Within mass limit"
        case "over_limit": "Mass limit exceeded"
        case "incomplete": "Missing mass data"
        case "uncertain": "Mass range crosses limit"
        default: "Mass properties"
        }
    }

    static func load(_ item: ReviewItem) throws -> MassReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["mass_review"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("mass.json")
        return try JSONDecoder().decode(MassReview.self, from: item.checkedFile(file))
    }
}

struct StructuralReview: Decodable {
    struct Field: Decodable, Identifiable {
        let kind: String
        let file: String
        let unit: String
        let maximum: Double
        let visual_displacement_scale: Double
        let colors: [[Double]]
        var id: String { kind }
        var title: String { kind == "stress" ? "Von Mises" : "Displacement" }
    }

    struct Results: Decodable {
        let displacement_max_mm: Double
        let sampled_von_mises_peak_mpa: Double
        let reaction_n: [Double]
        let views: [Field]
    }

    struct Limit: Decodable, Identifiable {
        let metric: String
        let demand: Double
        let limit: Double
        let passed: Bool
        var id: String { metric }
    }

    struct Load: Decodable, Identifiable {
        let id: String
        let status: String
        let fine: Results
        let relative_change: [String: Double]
        let limits: [Limit]
    }

    struct Summary: Decodable {
        let occurrence: String
        let status: String
        let fine_tetrahedra: Int
    }

    let summary: Summary
    let loads: [Load]

    static func status(_ value: String) -> String {
        switch value {
        case "within_limits": return "Within declared limits"
        case "over_limit": return "Limit exceeded"
        case "unresolved_mesh": return "Mesh comparison unresolved"
        default: return "Solved"
        }
    }

    static func load(_ item: ReviewItem) throws -> StructuralReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["structural"] != nil else { return nil }
        let file = item.folder.appendingPathComponent("analysis-result.json")
        let review = try JSONDecoder().decode(StructuralReview.self, from: item.checkedFile(file))
        guard !review.loads.isEmpty,
              review.loads.flatMap(\.fine.views).allSatisfy({ view in
                  view.file.range(of: "^[a-z][a-z0-9_-]{0,75}\\.glb$", options: .regularExpression) != nil &&
                      view.maximum.isFinite && view.colors.allSatisfy {
                          $0.count == 4 && $0.allSatisfy { (0...1).contains($0) }
                      }
              })
        else { throw ReviewError.invalid("The structural result contains invalid display fields.") }
        return review
    }
}

struct ThermalReview: Decodable {
    struct Summary: Decodable {
        let occurrence: String
        let status: String
        let max_temperature_c: Double
        let limit_c: Double?
        let mesh_change_c: Double
        let mesh_tolerance_c: Double
    }

    struct Field: Decodable {
        let min_c: Double
        let max_c: Double
        let colors: [[Double]]
    }

    struct Mesh: Decodable {
        struct HeatBalance: Decodable {
            let heat_in_w: Double
            let convection_out_w: Double
            let thermostat_out_w: Double
            let imbalance_w: Double
        }

        let tetrahedra: Int
        let heat_balance: HeatBalance
    }

    static let viewFile = "thermal-view.glb"
    static let volumeFile = "thermal-field.vtu"
    let summary: Summary
    let view: Field
    let fine: Mesh

    static func load(_ item: ReviewItem) throws -> ThermalReview? {
        let manifest = json(item.folder.appendingPathComponent("manifest.json"))
        guard manifest["thermal"] != nil else { return nil }
        let data = try item.checkedFile(item.folder.appendingPathComponent("thermal-result.json"))
        let result = try JSONDecoder().decode(ThermalReview.self, from: data)
        guard result.view.min_c <= result.view.max_c,
              !result.view.colors.isEmpty,
              result.view.colors.allSatisfy({ rgba in
                  rgba.count == 4 && rgba.allSatisfy { (0...1).contains($0) }
              })
        else { throw ReviewError.invalid("The thermal result contains an invalid color scale.") }
        return result
    }
}

enum ReviewError: LocalizedError {
    case invalid(String)
    var errorDescription: String? {
        switch self { case let .invalid(message): return message }
    }
}

func csv(_ url: URL) -> [[String: String]] {
    guard let raw = try? String(contentsOf: url, encoding: .utf8) else { return [] }
    var rows: [[String]] = [], row: [String] = []
    var field = "", quoted = false
    var i = raw.startIndex
    while i < raw.endIndex {
        let c = raw[i]
        raw.formIndex(after: &i)
        if c == "\"" {
            if quoted && i < raw.endIndex && raw[i] == "\"" {
                field += "\""
                raw.formIndex(after: &i)
            } else { quoted.toggle() }
        } else if c == "," && !quoted {
            row.append(field); field = ""
        } else if (c == "\n" || c == "\r" || c == "\r\n") && !quoted {
            if !row.isEmpty || !field.isEmpty { rows.append(row + [field]) }
            row = []; field = ""
        } else { field.append(c) }
    }
    if !row.isEmpty || !field.isEmpty { rows.append(row + [field]) }
    guard let header = rows.first, Set(header).count == header.count else { return [] }
    return rows.dropFirst().compactMap { values in
        guard values.count == header.count else { return nil }
        return Dictionary(uniqueKeysWithValues: zip(header, values))
    }
}

struct SketchDimensionRow: Identifiable {
    let name: String
    let value: Double
    let unit: String
    let formed: Bool
    let section: Int?

    init(id: String, value: Double, unit: String = "mm", formed: Bool = false, section: Int? = nil) {
        self.name = id
        self.value = value
        self.unit = unit
        self.formed = formed
        self.section = section
    }

    var id: String { section.map { name + "." + String($0) } ?? name }
    var title: String {
        let label = name.replacingOccurrences(of: "_deg", with: "").replacingOccurrences(of: "_", with: " ")
        return section.map { "Section " + String($0) + " " + label } ?? label
    }
    var unitSuffix: String { unit == "deg" ? "°" : unit == "ratio" ? "" : " mm" }
}

struct FeatureStepRow: Identifiable {
    let id: String
    let operation: String
    let suppressed: Bool

    var title: String { id.replacingOccurrences(of: "_", with: " ") }
}

struct FlatPatternRow: Decodable, Identifiable {
    struct Bend: Decodable, Identifiable {
        let bend: Int
        let angle_deg: Double
        let line_x_mm: Double

        var id: Int { bend }
    }

    struct Hole: Decodable {
        let flange: Int
    }

    let part: String
    let flat_file: String
    let flat_step: String?
    let flat_length_mm: Double
    let width_mm: Double
    let bend_angle_deg: Double?
    let bends: [Bend]?
    let holes: [Hole]?

    var id: String { part }
}

struct FeatureRow: Identifiable {
    let id: String
    let operation: String
    let dimensions: [SketchDimensionRow]
    let steps: [FeatureStepRow]

    init(id: String, member: JSONObject, formedDimensions: [JSONObject] = []) {
        self.id = id
        operation = member["op"] as? String ?? "feature"
        steps = (member["steps"] as? [JSONObject] ?? []).compactMap { step in
            guard let name = step["id"] as? String, let op = step["operation"] as? JSONObject,
                  let kind = op["kind"] as? String else { return nil }
            return FeatureStepRow(id: name, operation: kind, suppressed: step["suppressed"] as? Bool ?? false)
        }
        switch operation {
        case "sketch_extrude":
            let path = member["path"] as? JSONObject
            let constraints = path?["constraints"] as? [String: JSONObject] ?? [:]
            dimensions = constraints.keys.sorted().compactMap { name in
                guard let value = constraints[name]?["value"] as? Double else { return nil }
                return SketchDimensionRow(id: name, value: value)
            }
        case "rectangle_extrude", "cylinder":
            let origin = member["origin"] as? [Double] ?? []
            let size = member["size"] as? [Double] ?? []
            var rows = zip(["x", "y"], origin).map { SketchDimensionRow(id: $0, value: $1) }
            rows += zip(["width", "depth"], size).map { SketchDimensionRow(id: $0, value: $1) }
            if let radius = member["radius"] as? Double {
                rows.append(SketchDimensionRow(id: "radius", value: radius))
            }
            dimensions = rows
        default:
            dimensions = formedDimensions.compactMap { row in
                guard let field = row["name"] as? String, let unit = row["unit"] as? String,
                      let value = row["value"] as? Double else { return nil }
                return SketchDimensionRow(id: field, value: value, unit: unit,
                                          formed: true, section: row["section"] as? Int)
            }
        }
    }
}

struct JointCoordinateRow: Identifiable {
    let id: String
    let unit: String
    let value: Double
    let limits: [Double]?

    var symbol: String { unit == "deg" ? "°" : " mm" }
}

struct MateRow: Identifiable {
    let id: String
    let kind: String
    let parent: String
    let child: String
    let checkOnly: Bool
    let coordinates: [JointCoordinateRow]

    var title: String { id.replacingOccurrences(of: "_", with: " ") }
}

struct CheckRow: Identifiable {
    let id: String
    let name: String
    let detail: String
    let passed: Bool
    var occurrences: [String] = []
}

struct Purchase: Identifiable {
    let id: String
    let name: String
    let qty: String
    let cost: String
    let vendor: URL?
}

struct ReviewEvidence {
    var checks: [CheckRow] = []
    var mates: [MateRow] = []
    var degreesOfFreedom: Int?
    var features: [FeatureRow] = []
    var flatPatterns: [FlatPatternRow] = []
    var purchase: [Purchase] = []
    var reportedClashes: [String] = []
    var mass: Double?
    var solids: Int?
    var sag: Double?

    init(_ item: ReviewItem? = nil) {
        guard let path = item?.folder else { return }
        let manifest = json(path.appendingPathComponent("manifest.json"))
        let report = json(path.appendingPathComponent("decision.json"))
        let properties = json(path.appendingPathComponent("properties.json"))
        let sourceCheck = json(path.appendingPathComponent("source-check.json"))
        let plan = json(path.appendingPathComponent("plan.json"))
        let source = plan["model"] as? JSONObject
        let members = source?["features"] as? [String: JSONObject] ?? [:]
        let formed = plan["formed_dimensions"] as? [String: [JSONObject]] ?? [:]
        features = (plan["order"] as? [String] ?? members.keys.sorted()).map {
            FeatureRow(id: $0, member: members[$0] ?? [:], formedDimensions: formed[$0] ?? [])
        }
        struct FlatPatterns: Decodable { let parts: [FlatPatternRow] }
        if let bytes = try? item?.checkedFile(path.appendingPathComponent("flat-patterns.json")),
           let report = try? JSONDecoder().decode(FlatPatterns.self, from: bytes) {
            flatPatterns = report.parts
        }
        let kinematics = plan["kinematics"] as? JSONObject
        degreesOfFreedom = kinematics?["degrees_of_freedom"] as? Int
        let joints = kinematics?["joints"] as? [String: JSONObject] ?? [:]
        mates = joints.keys.sorted().compactMap { name in
            guard let mate = joints[name], let kind = mate["kind"] as? String,
                let parent = mate["parent"] as? String, let child = mate["child"] as? String
            else { return nil }
            let coordinates = (mate["coordinates"] as? [JSONObject] ?? []).compactMap { row -> JointCoordinateRow? in
                guard let axis = row["axis"] as? String, let value = row["value"] as? Double,
                    let unit = row["unit"] as? String else { return nil }
                return JointCoordinateRow(id: axis, unit: unit, value: value, limits: row["limits"] as? [Double])
            }
            return MateRow(id: name, kind: kind, parent: parent, child: child,
                           checkOnly: mate["check_only"] as? Bool ?? false, coordinates: coordinates)
        }
        let key = report["selected"] as? String
        let winner = (report["attempts"] as? [JSONObject] ?? []).first {
            $0["id"] as? String == key
        }
        checks = (winner?["verification"] as? [JSONObject] ?? []).enumerated().compactMap { i, c in
            guard let name = c["metric"] as? String, let actual = c["actual"] as? Double,
                let limit = c["limit"] as? Double, let ok = c["passed"] as? Bool
            else { return nil }
            let relation = c["operator"] as? String == ">=" ? "≥" : "≤"
            return CheckRow(id: "\(i)-\(name)", name: name.replacingOccurrences(of: "_", with: " "),
                detail: String(format: "%.3g %@ %.3g", actual, relation, limit), passed: ok)
        }
        purchase = csv(path.appendingPathComponent("buy.csv")).enumerated().compactMap { i, row in
            let sku = row["sku"] ?? "item"
            guard let label = row["item"] else { return nil }
            let url = URL(string: row["order_url"] ?? "")
            return Purchase(id: "\(i)-\(sku)", name: label, qty: row["quantity"] ?? "–",
                cost: row["extended_usd"] ?? "", vendor: url?.scheme == "https" ? url : nil)
        }
        if let clashes = properties["interferences"] as? [JSONObject] {
            reportedClashes = clashes.flatMap { issue in
                (issue["pair"] as? [String]) ??
                ["first", "second", "a", "b"].compactMap { issue[$0] as? String }
            }
            checks.append(CheckRow(id: "solid-interference", name: "Exact solid interference",
                detail: clashes.isEmpty ? "Clear" : "\(clashes.count.formatted()) clashing pairs",
                passed: clashes.isEmpty))
        }
        if let invalid = sourceCheck["invalid_occurrences"] as? [String], !invalid.isEmpty {
            reportedClashes += invalid
            checks.append(CheckRow(id: "import-validity", name: "Source geometry flags",
                detail: invalid.count.formatted(), passed: false))
        }
        let fit = json(path.appendingPathComponent("fit.json"))
        for (index, row) in (fit["pairs"] as? [JSONObject] ?? []).enumerated() {
            guard let occurrences = row["occurrences"] as? [String], let distance = row["distance_mm"] as? Double,
                let passed = row["passed"] as? Bool, let common = row["common_volume_mm3"] as? Double
            else { continue }
            let detail = common > 0 ? String(format: "%.3g mm³ overlap", common) :
                String(format: "%.3g mm clearance", distance)
            checks.append(CheckRow(id: "pair-\(index)", name: occurrences.joined(separator: " · "),
                                   detail: detail, passed: passed, occurrences: occurrences))
        }
        if let item, item.drawing != nil,
           let data = try? item.checkedFile(path.appendingPathComponent("drawing-report.json")),
           let drawing = (try? JSONSerialization.jsonObject(with: data)) as? JSONObject,
           let sheets = drawing["sheets"] as? [JSONObject] {
            let modelParts = source?["occurrences"] as? [String: JSONObject] ?? [:]
            for (index, sheet) in sheets.enumerated() {
                let part = sheet["target"] as? String ?? "assembly"
                let occurrences = modelParts.keys.sorted().filter { modelParts[$0]?["part"] as? String == part }
                let selected = source == nil && sheet["frame"] as? String == "part" ? [part] : occurrences
                for check in sheet["span_checks"] as? [JSONObject] ?? [] {
                    guard let axis = check["axis"] as? String, let actual = check["actual_mm"] as? Double,
                          let nominal = check["nominal_mm"] as? Double, let ok = check["passed"] as? Bool
                    else { continue }
                    let detail = String(format: "%.4g / %.4g mm", actual, nominal)
                    checks.append(CheckRow(id: "drawing-\(index)-\(axis)",
                        name: part + " " + axis.uppercased() + " span", detail: detail,
                        passed: ok, occurrences: selected))
                }
            }
        }
        mass = (manifest["mass_g"] ?? properties["mass_g"]) as? Double
        solids = manifest["solids"] as? Int
        sag = json(path.appendingPathComponent("payload-check.json"))["deck_sag_mm"] as? Double
    }
}
