import Foundation
import simd

/// Read the authored occurrence roles, never infer what gets manufactured from a name.
struct SceneContents {
    struct Group: Identifiable, Equatable {
        let role, key: String
        let members: Set<String>
        var id: String { role + "/" + key }
        var title: String { SceneContents.label(key) }
        var kind: String {
            switch role {
            case "surroundings": "Surroundings"
            case "keep_out": "Keep clear"
            case "tooling": "Tooling"
            case "payload": "Payload"
            default: "Product"
            }
        }
    }

    var product = Set<String>()
    var references: [Group] = []
    var groups: [Group] = []
    var external: Set<String> { Set(references.flatMap(\.members)) }
    var canGroup: Bool { groups.count > 1 && product.count > 1 }
    func focusedGroup(hidden:Set<String>) -> Group? {
        let visible = product.subtracting(hidden)
        return groups.first { $0.members == visible && visible != product }
    }

    static func label(_ name:String) -> String {
        name.split(whereSeparator:{ $0 == "_" || $0 == "-" }).joined(separator:" ").capitalized
    }

    static func load(_ item:ReviewItem, names:[String]) -> Self {
        let url = item.folder.appendingPathComponent("source.json")
        guard let size = try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize,
              size <= 8 * 1024 * 1024, let data = try? item.checkedFile(url) else { return Self() }
        return decode(data, names:Set(names))
    }

    static func decode(_ data:Data, names:Set<String>) -> Self {
        struct Source:Decodable {
            struct Frame:Decodable { let parent: String? }
            struct Occurrence:Decodable { let role, frame: String? }
            struct Graph:Decodable {
                let occurrences: [String:Occurrence]
                let frames: [String:Frame]?
            }
            let graph:Graph
        }
        guard let graph = (try? JSONDecoder().decode(Source.self,from:data))?.graph,
              Set(graph.occurrences.keys) == names else { return Self() }
        var result = Self()
        var grouped = [String:Set<String>]()
        var reference = [String:[String:Set<String>]]()
        for (key,part) in graph.occurrences {
            let role = part.role ?? "product"
            if role == "product" {
                result.product.insert(key)
                // Moving subframes stay with their parent subsystem, even when nested.
                var root = part.frame
                var visited = Set<String>()
                while let current = root, let parent = graph.frames?[current]?.parent {
                    guard visited.insert(current).inserted else { return Self() }
                    root = parent
                }
                grouped[root ?? "Ungrouped parts",default:[]].insert(key)
            } else {
                guard ["surroundings","keep_out","tooling","payload"].contains(role) else { return Self() }
                // A carried object can share a product frame. Keep its identity and role.
                let name = role == "payload" ? key : part.frame ?? key
                reference[role,default:[:]][name,default:[]].insert(key)
            }
        }
        result.groups = grouped.map { Group(role:"product",key:$0.key,members:$0.value) }
            .sorted { $0.key.localizedStandardCompare($1.key) == .orderedAscending }
        for role in ["surroundings","keep_out","tooling","payload"] {
            guard let elements = reference[role] else { continue }
            for key in elements.keys.sorted() {
                if let members = elements[key] {
                    result.references.append(Group(role:role,key:key,members:members))
                }
            }
        }
        return result
    }

    /// Keep snapshots small enough for chat even with a large number of occurrences.
    func context(hidden:Set<String>) -> JSONObject {
        let rows:[JSONObject] = references.prefix(16).map { group in
            let shown = group.members.subtracting(hidden)
            return ["name":group.key, "role":group.role, "total":group.members.count,
                    "visible_count":shown.count, "visible":Array(shown.sorted().prefix(5)),
                    "hidden":Array(group.members.intersection(hidden).sorted().prefix(5))]
        }
        var data:JSONObject = ["product_count":product.count, "product_visible":product.subtracting(hidden).count,
                "groups":groups.prefix(16).map(\.key), "element_count":references.count]
        if let focused = focusedGroup(hidden:hidden) { data["isolated_product_group"] = focused.key }
        // Large assemblies still need room for selection, camera and the rest of the chat packet.
        var subset = rows
        while !subset.isEmpty, (try? JSONSerialization.data(withJSONObject:subset).count) ?? 0 > 8192 {
            subset.removeLast()
        }
        data["elements"] = subset
        return data
    }
}

/// A second, read-only scene. Only product nodes move. No change to the review,
/// analysis coordinates, saved transforms, files or original camera.
struct ProximityPreview {
    enum Side:String,CaseIterable {
        case nearest = "Nearest", left = "−X", right = "+X", front = "−Y", back = "+Y", below = "−Z", above = "+Z"
    }
    let scene: ReviewScene
    let target: SceneContents.Group
    let hidden: Set<String>
    let offset: SIMD3<Float>
    let gapMM: Double
    let side: Side

    // SceneKit coordinates are Y-up metres. Keep elevation on horizontal approaches.
    static func translation(product a:Bounds, target b:Bounds, side:Side, gapMM:Double) -> SIMD3<Float> {
        let delta = (b.hi + b.lo - a.hi - a.lo) / 2
        var move = SIMD3<Float>(delta.x,0,delta.z)
        let gap = Float(gapMM / 1000)
        let chosen:Side = side == .nearest ?
            (abs(delta.x) >= abs(delta.z) ? (delta.x >= 0 ? .left : .right) :
                (delta.z >= 0 ? .back : .front)) : side
        switch chosen {
        case .left: move.x = b.lo.x - a.hi.x - gap
        case .right: move.x = b.hi.x - a.lo.x + gap
        case .front: move.z = b.hi.z - a.lo.z + gap
        case .back: move.z = b.lo.z - a.hi.z - gap
        case .below: move.y = b.lo.y - a.hi.y - gap
        case .above: move.y = b.hi.y - a.lo.y + gap
        case .nearest: break
        }
        return move
    }

    var context:JSONObject {
        ["target":target.key, "side":side.rawValue, "envelope_gap_mm":gapMM,
         "product_translation_mm":[offset.x*1000,-offset.z*1000,offset.y*1000],
         "visual_only":true, "verified":false]
    }
}
