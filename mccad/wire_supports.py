"""Propose removable slotted tie pads on flat stock under straight cable sections."""

import cadquery as cq
import numpy as np

from .wire_search import norm


def bbox(body):
    b = body.BoundingBox()
    return np.array([b.xmin, b.ymin, b.zmin]), np.array([b.xmax, b.ymax, b.zmax])


def bed(plane, w, length, height, z=0):
    return (
        cq.Workplane(plane)
        .workplane(offset=z)
        .box(w, length, height, centered=(True, True, False))
        .val()
    )


def pad_plane(p, normal, direction):
    along = direction - (direction @ normal) * normal
    across = np.cross(along, normal)
    return cq.Plane(origin=tuple(p), xDir=tuple(across), normal=tuple(normal))


def pad(p, normal, direction, height, radius, host):
    plane = pad_plane(p, normal, direction)
    width = 2 * radius + 7
    # A 0.1 mm witness must sit entirely inside the host, including near holes.
    witness = bed(plane, width, 12, 0.1, -0.1)
    expected = width * 12 * 0.1
    if abs(witness.intersect(host).Volume() - expected) > 0.001:
        return None
    h = height - radius - 1.2 - 6 * abs(direction @ normal)
    if h < 4.7:
        return None
    stock = bed(plane, width, 12, h)
    slot = bed(plane, width + 2, 4.4, 2.1, 1.6)
    result = stock.cut(slot)
    if (
        not result.isValid()
        or len(result.Solids()) != 1
        or result.intersect(host).Volume() > 0.0001
    ):
        return None
    return result.Solids()[0]


def proposals(scene, spans, radius, allowed):
    boxes = scene.boxes
    for a, b in spans:
        length = norm(b - a)
        if length < 22:
            continue
        direction = (b - a) / length
        for offset in np.linspace(10, length - 10, max(3, int(length / 7))):
            q = a + offset * direction
            lo, hi = boxes[:, :3], boxes[:, 3:]
            indices = np.flatnonzero(allowed & ((lo < q + 34) & (hi > q - 34)).all(1))
            for axis in np.flatnonzero(abs(direction) < 0.42):
                for sign in [1, -1]:
                    gaps = (q[axis] - (hi if sign == 1 else lo)[indices, axis]) * sign
                    for i, gap in zip(indices, gaps):
                        if not radius + 6.1 <= gap <= radius + 27:
                            continue
                        normal = np.eye(3)[axis] * sign
                        p = q - normal * gap
                        if np.any((np.minimum(hi[i] - p, p - lo[i]) < 5) & (normal == 0)):
                            continue
                        yield gap, scene.ids[i], q, p, normal, direction


def supports(scene, report):
    excluded = {k for d in report["devices"] for k in d["members"]}
    allowed = []
    for key, box in zip(scene.ids, scene.boxes):
        meta = scene.tree["definitions"][scene.rows[key]["ref"]]
        dims = sorted(box[3:] - box[:3])
        allowed.append(
            key not in excluded
            and meta["valid"]
            and meta["kind"] == "Solid"
            and dims[1] >= 15
            and dims[2] > 65
        )
    added = [(bbox(v), v) for v in scene.added.values()]
    for row in report["routes"]:
        if "blocked" in row:
            continue
        radius = row["od_mm"] / 2
        spans = scene.spans[row["name"]]
        sites = []
        candidates = proposals(scene, spans, radius, np.array(allowed))
        for gap, key, q, p, normal, direction in sorted(candidates, key=lambda a: a[0])[:40]:
            if any(norm(q - v) < 100 for v in sites):
                continue
            try:
                shape = pad(p, normal, direction, gap, radius, scene.body(key))
                if shape is None:
                    continue
                lo, hi = bbox(shape)
                if any(
                    scene.body(other).distance(shape) < 0.25
                    for other in scene.nearby(lo - 0.25, hi + 0.25)
                    if other != key
                ):
                    continue
                if any(
                    s.distance(shape) < 0.25
                    for (mn, mx), s in added
                    if (lo - 0.25 < mx).all() and (hi + 0.25 > mn).all()
                ):
                    continue
            except (ValueError, RuntimeError, ArithmeticError):
                continue
            name = "pad_" + str(1 + len(report["mounts"]))
            scene.added[name] = shape
            added.append(((lo, hi), shape))
            report["mounts"].append(
                {
                    "name": name,
                    "cable": row["name"],
                    "host": key,
                    "base_mm": p.tolist(),
                    "direction": direction.tolist(),
                    "center_mm": q.tolist(),
                    "width_mm": 2 * radius + 7,
                    "normal": normal.tolist(),
                    "slot_mm": [4.4, 2.1],
                    "height_mm": round(gap - radius - 1.2 - 6 * abs(direction @ normal), 2),
                }
            )
            sites.append(q)
            if len(sites) >= 4 or len(report["mounts"]) >= 160:
                break
        if len(report["mounts"]) >= 160:
            break
