import AppKit
import SceneKit

struct CADTopologyReference: Codable, Equatable {
    let source_id: String
    let occurrence: String
    let kind: String
    let key: String

    var context: JSONObject {
        ["source_id": source_id, "occurrence": occurrence, "kind": kind, "key": key]
    }
}

struct CADReviewEdge: Decodable {
    let reference: CADTopologyReference
    let geometry: String
    let unique: Bool
    let radius_mm: Double?
    let samples_mm: [[Double]]

    var world: [SCNVector3] {
        samples_mm.compactMap { point in
            guard point.count == 3, point.allSatisfy(\.isFinite) else { return nil }
            return SCNVector3(Float(point[0] / 1000), Float(point[2] / 1000), Float(-point[1] / 1000))
        }
    }

    var title: String {
        if geometry == "CIRCLE", let radius_mm {
            return "Circular edge · Ø" + (2 * radius_mm).formatted(.number.precision(.fractionLength(0...3))) + " mm"
        }
        return geometry.capitalized + " edge"
    }
}

struct CADReviewEdges: Decodable {
    let edges: [CADReviewEdge]
}
