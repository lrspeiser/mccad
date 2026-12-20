import CryptoKit
import Foundation
import SceneKit
import simd

enum CameraPreset: String, Decodable, CaseIterable {
    case isometric, top, front, right

    var title: String { rawValue.capitalized }

    var direction: SIMD3<Float> {
        switch self {
        case .isometric: SIMD3(1.12, 0.94, 1.15)
        case .top: SIMD3(0, 1, 0)
        case .front: SIMD3(0, 0, 1)
        case .right: SIMD3(1, 0, 0)
        }
    }

    var up: SIMD3<Float> {
        self == .top ? SIMD3(0, 0, -1) : SIMD3(0, 1, 0)
    }
}

enum Projection: String, Decodable {
    case parallel, perspective
}

enum ModelDisplay: String, Decodable {
    case solid, wireframe
}

enum AssemblyColors: String, CaseIterable, Decodable {
    case contrast = "Muted contrast"
    case materials = "Original colors"
    case occurrences = "Color by occurrence"
    case mates = "Color by mate group"
}

enum ScaleReference: String, CaseIterable {
    case hidden = "Hide scale reference"
    case card = "Reference card (86 × 54 mm)"
    case person = "Standing figure (1.75 m)"
}

struct SectionPlane: Decodable, Equatable {
    enum Axis: String, Decodable, CaseIterable { case x, y, z }
    enum Side: String, Decodable { case lower, upper }
    let axis: Axis
    let at_mm: Double
    let keep: Side

    var worldNormal: SIMD3<Float> {
        switch axis {
        case .x: SIMD3(1, 0, 0)
        case .y: SIMD3(0, 0, -1)
        case .z: SIMD3(0, 1, 0)
        }
    }

    func contains(_ location: SCNVector3) -> Bool {
        let distance = Double(simd_dot(worldNormal, SIMD3(Float(location.x), Float(location.y), Float(location.z)))) * 1000
        return keep == .lower ? distance <= at_mm + 0.001 : distance >= at_mm - 0.001
    }

    var context: JSONObject {
        ["axis": axis.rawValue, "at_mm": at_mm, "keep": keep.rawValue]
    }
}

enum SectionCommand: Decodable {
    case plane(SectionPlane)
    case off

    init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        if let command = try? value.decode(String.self), command == "off" {
            self = .off
        } else {
            self = .plane(try value.decode(SectionPlane.self))
        }
    }
}

struct ViewerStyleCommand: Decodable {
    let canvas: String?
    let part_colors: AssemblyColors?
    let wiring: [WireLink]?
    let preset: CameraPreset?
    let projection: Projection?
    let display: ModelDisplay?
    let section: SectionCommand?
    let hidden: [String]?
}

struct ViewerAsset: Codable, Equatable {
    let run: String
    let manifest_sha256: String
    let viewer_file: String

    func verify(_ item: ReviewItem) throws {
        let file = item.folder.appendingPathComponent("manifest.json")
        let bytes = try Data(contentsOf: file)
        let current = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        guard !item.sample, item.id == run, item.viewer.lastPathComponent == viewer_file,
              current == manifest_sha256
        else { throw ReviewError.invalid("The queued viewer result no longer matches the signed bundle.") }
    }
}

struct ViewerIssue: Codable, Equatable, Identifiable {
    struct Detail: Codable, Equatable {
        let volume_mm3: Double?
    }

    let id: String
    let title: String
    let severity: String
    let action: String
    let occurrences: [String]
    let detail: Detail
}

struct ViewerSide: Codable, Equatable {
    let asset: ViewerAsset
    let revision: String?
    let status: String?
    let mass_g: Double?
    let solids: Int?
    let interference_count: Int?
    let issue_count: Int
    let issues: [ViewerIssue]

    func encode(to encoder: Encoder) throws {
        try asset.encode(to:encoder)
        var values = encoder.container(keyedBy:CodingKeys.self)
        try values.encodeIfPresent(revision,forKey:.revision)
        try values.encodeIfPresent(status,forKey:.status)
        try values.encodeIfPresent(mass_g,forKey:.mass_g)
        try values.encodeIfPresent(solids,forKey:.solids)
        try values.encodeIfPresent(interference_count,forKey:.interference_count)
        try values.encode(issue_count,forKey:.issue_count)
        try values.encode(issues,forKey:.issues)
    }

    init(from decoder: Decoder) throws {
        asset = try ViewerAsset(from: decoder)
        let values = try decoder.container(keyedBy: CodingKeys.self)
        revision = try values.decodeIfPresent(String.self, forKey: .revision)
        status = try values.decodeIfPresent(String.self, forKey: .status)
        mass_g = try values.decodeIfPresent(Double.self, forKey: .mass_g)
        solids = try values.decodeIfPresent(Int.self, forKey: .solids)
        interference_count = try values.decodeIfPresent(Int.self, forKey: .interference_count)
        issue_count = try values.decode(Int.self, forKey: .issue_count)
        issues = try values.decode([ViewerIssue].self, forKey: .issues)
    }

    private enum CodingKeys: String, CodingKey {
        case revision, status, mass_g, solids, interference_count, issue_count, issues
    }

    var shortID: String { String((revision ?? asset.run).prefix(8)) }
}

struct ViewerComparisonReport: Codable, Equatable {
    struct Difference: Codable, Equatable {
        struct Change: Codable, Equatable, Identifiable {
            let occurrence: String
            let changes: [String]
            var id: String { occurrence }
        }
        let status: String
        let changes: [Change]
        let total: Int?
    }

    let baseline: ViewerSide
    let candidate: ViewerSide
    let difference: Difference
}

struct ViewerComparison {
    let report: ViewerComparisonReport
    let baseline: ReviewScene
}

struct ViewerCommand: Decodable {
    enum Action: String, Decodable { case open, compare, highlight, style, workflow, library, design_preview, production, make_guide, cad_version }
    enum HighlightMode: String, Decodable { case highlight, isolate, clear }
    let id: String
    let created: Double
    let action: Action
    let quantity: Int?
    let route: String?
    let batch_minor: Int?
    let cost_mode: BedMode?
    let bed_occurrences: [String]?
    let slice_bed: Bool?
    let operation: String?
    let version: String?
    let entry: String?
    let target: ViewerAsset?
    let report: ViewerComparisonReport?
    let run: String?
    let mode: HighlightMode?
    let occurrences: [String]?
    let style: ViewerStyleCommand?
    let project: String?
    let branch: String?
    let panel: String?
    let brief_version: Int?
    let concept: String?
    let review_version: Int?
    let choice: String?
    let question: String?
}

struct ReviewCameraPose {
    let transform: simd_float4x4
    let target: SIMD3<Float>
    let parallel: Bool
    let scale: Double
    let fieldOfView: CGFloat
    let near: Double
    let far: Double

    init(node: SCNNode, target: SIMD3<Float>) {
        let camera = node.camera
        transform = node.simdWorldTransform
        self.target = target
        parallel = camera?.usesOrthographicProjection ?? false
        scale = camera?.orthographicScale ?? 1
        fieldOfView = camera?.fieldOfView ?? 34
        near = camera?.zNear ?? 0.001
        far = camera?.zFar ?? 100
    }

    func apply(to node: SCNNode) {
        node.simdWorldTransform = transform
        node.camera?.usesOrthographicProjection = parallel
        node.camera?.orthographicScale = scale
        node.camera?.fieldOfView = fieldOfView
        node.camera?.zNear = near
        node.camera?.zFar = far
    }

    var context: JSONObject {
        let (a, b, c, d) = transform.columns
        let matrix = [a, b, c, d].map { [$0.x, $0.y, $0.z, $0.w] }
        return ["world_transform": matrix, "target_m": [target.x, target.y, target.z],
                "projection": parallel ? "parallel" : "perspective",
                "orthographic_scale_m": scale, "field_of_view_deg": fieldOfView]
    }
}
