import AppKit
import simd

/// Display-only shades for neighboring bodies. Bounds are in assembly coordinates,
/// so orbiting the camera and opening the parts drawer do not change the palette.
enum PartContrast {
    static let shades = [0x536F8E, 0xBFC3BD, 0x8BA6B7, 0xB89C73, 0x3D4959, 0x648782]
    static let selected = 0x21B7A4

    static func color(_ hex: Int) -> NSColor {
        NSColor(srgbRed: CGFloat((hex >> 16) & 255) / 255,
                green: CGFloat((hex >> 8) & 255) / 255,
                blue: CGFloat(hex & 255) / 255, alpha: 1)
    }

    // Weight brightness more heavily than chroma. A small hue difference alone
    // tends to disappear on the shaded side of a part.
    private static let contrast: [[Double]] = shades.map { a in
        shades.map { b in
            let r = Double((a >> 16) - (b >> 16))
            let g = Double(((a >> 8) & 255) - ((b >> 8) & 255))
            let blue = Double((a & 255) - (b & 255))
            let light = 0.21 * r + 0.72 * g + 0.07 * blue
            return (light * light + 0.16 * (r*r + g*g + blue*blue)).squareRoot()
        }
    }

    static func assign(_ boxes: [String: Bounds], meshes: [String:Int]) -> [String:Int] {
        guard boxes.count > 1 else { return [:] }
        let sizes = boxes.mapValues { simd_length($0.hi - $0.lo) }
        var extent = Bounds()
        for b in boxes.values { extent.include(b.lo); extent.include(b.hi) }
        let span = extent.hi - extent.lo
        let axis = span.x >= span.y && span.x >= span.z ? 0 : (span.y >= span.z ? 1 : 2)
        // A bounded sweep avoids testing all pairs on large assemblies. These
        // are visual neighbors only, never a claim of physical contact.
        let order = boxes.keys.sorted {
            let a = boxes[$0]!.lo[axis], b = boxes[$1]!.lo[axis]
            return a == b ? $0 < $1 : a < b
        }
        var neighbors: [String: [String]] = [:]
        for (i, name) in order.enumerated() {
            let a = boxes[name]!
            let gap = sizes[name]! * 0.12
            for other in order.dropFirst(i+1).prefix(96) {
                let b = boxes[other]!
                if b.lo[axis] > a.hi[axis] + gap { break }
                let separation = simd_max(simd_max(a.lo-b.hi,b.lo-a.hi),.zero)
                if simd_length(separation) <= min(gap,sizes[other]! * 0.12) {
                    neighbors[name,default:[]].append(other)
                    neighbors[other,default:[]].append(name)
                }
            }
        }
        let priority = order.sorted {
            let a = sizes[$0]!, b = sizes[$1]!
            return a == b ? $0 < $1 : a > b
        }
        var counts = Array(repeating:0,count:shades.count)
        var placed: [String:Int] = [:]
        var byMesh: [Int:Int] = [:]
        for key in priority {
            let adjacent = Set((neighbors[key] ?? []).compactMap { placed[$0] }).sorted()
            let repeated = meshes[key].flatMap { byMesh[$0] }
            var best = 0
            var score = -Double.infinity
            for candidate in shades.indices {
                let distances = adjacent.map { contrast[candidate][$0] }
                let separation = distances.min() ?? 0
                let mean = distances.reduce(0,+) / Double(max(distances.count,1))
                let penalty = Double(counts[candidate]) / Double(max(1,boxes.count)) * 18
                let reuse = repeated == candidate && (adjacent.isEmpty || separation >= 38) ? 180.0 : 0
                let value = separation + 0.12 * mean - penalty + reuse
                if value > score { best = candidate; score = value }
            }
            placed[key] = best
            counts[best] += 1
            if let id = meshes[key], byMesh[id] == nil { byMesh[id] = best }
        }
        return placed.mapValues { shades[$0] }
    }
}
