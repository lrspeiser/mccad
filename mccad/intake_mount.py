"""Folded-path solid bridge studies registered against actual circular hole edges."""

import math

import numpy as np

from .intake_sweep import paired


def holes(shape, z):
    found = {}
    for edge in shape.Edges():
        if edge.geomType() != "CIRCLE" or edge.Length() < edge.radius() * 3.05:
            continue
        c = edge.arcCenter().toTuple()
        if abs(c[2] - z) < 0.04 and 1.95 < edge.radius() < 4.1:
            found[tuple(round(a, 4) for a in c[:2])] = edge.radius()
    return found


def snap(shape, z, points):
    available = holes(shape, z)
    matched = []
    for p in points:
        if not available:
            raise ValueError("No vertical bolt circles at specified interface")
        xy = min(available, key=lambda k: math.dist(k, p))
        if math.dist(xy, p) > 0.25:
            raise ValueError(f"No interface hole within 0.25 mm of {p} at {z}")
        matched.append(xy)
    if abs(matched[0][1] - matched[1][1]) > 0.1 or abs(matched[0][0] - matched[1][0]) < 10:
        raise ValueError("Choose a separated pair along the forward axis")
    return sorted(matched)


def make_bridge(foot, toe, z1, z2, spec):
    import cadquery as cq

    lo, hi = sorted(foot)
    end, tip = sorted(toe)
    x, y = lo
    x2 = hi[0]
    a, b = end
    a2 = tip[0]
    k = spec.bar_mm / 2
    z = spec.link_z_mm
    j = spec.jog_x_mm
    if not x2 + k < j < a - k or z < max(z1, z2) + 10:
        raise ValueError("Bridge jog must be between the hole pairs and above both landings")

    def block(x, u, y, v, z, w):
        return cq.Solid.makeBox(u - x, v - y, w - z, (x, y, z))

    start = x2 + 11 if spec.tower_forward else x
    end_post = x2 + 11 + 2 * k if spec.tower_forward else x2 + k
    stocks = [
        block(x - k, end_post, y - k, y + k, z1, z1 + 7),
        block(
            start if spec.tower_forward else x - k, end_post, y - k, y + k, z1, z + spec.depth_mm
        ),
        block(max(start, x2), j + k, y - k, y + k, z, z + spec.depth_mm),
        block(j - min(k, 4), j + min(k, 4), y - k, y + k, z2 - 7, z + spec.depth_mm),
        block(j - k, j + k, min(y, b) - k, max(y, b) + k, z2 - 7, z2),
        block(j - k, a2 + k, b - k, b + k, z2 - 7, z2),
    ]
    solid = stocks[0].fuse(*(s for s in stocks[1:] if s is not None)).clean()
    for x, y in foot + toe:
        solid = solid.cut(
            cq.Solid.makeCylinder(
                spec.hole_mm / 2, z + spec.depth_mm - min(z1, z2) + 40, (x, y, min(z1, z2) - 20)
            )
        )
    if not solid.isValid() or len(solid.Solids()) != 1:
        raise ValueError("Bridge is not a single valid solid")
    return solid.Solids()[0]


def mounts(cad, root):
    import cadquery as cq

    from .exchange import mesh

    evidence = []
    cad.libraries["mount"] = root
    cad.groups["mount"] = {"name": "Interface concepts", "matrix": np.eye(4).tolist()}
    for i, spec in enumerate(cad.cfg.mounts, 1):
        host = "receiver-" + spec.frame
        donor = "transfer-" + spec.flange
        if host not in cad.frame or donor not in cad.fixed:
            raise ValueError("Land on retained frame and stationary flange")
        top = cad.parts[host]["bounds"][5]
        bottom = cad.parts[donor]["bounds"][2]
        source = snap(cad.body(host), top, spec.frame_xy)
        target = snap(
            cad.body(donor), bottom, [[x + cad.row["shift_mm"], y] for x, y in spec.flange_xy]
        )
        obj = make_bridge(source, target, top + spec.rise_mm, bottom, spec)
        key = f"bridge-{i}"
        file = root / (key + ".step")
        cq.exporters.export(obj, str(file))
        copy = cq.importers.importStep(str(file)).val()
        if (
            not copy.isValid()
            or len(copy.Solids()) != 1
            or abs(copy.Volume() - obj.Volume()) > 0.01
        ):
            raise ValueError("Bridge STEP fidelity failure")
        for pts, z in [(source, top + spec.rise_mm), (target, bottom)]:
            circles = holes(copy, z)
            if any(
                not any(
                    math.dist(xy, center) < 0.01 and abs(r * 2 - spec.hole_mm) < 0.01
                    for center, r in circles.items()
                )
                for xy in pts
            ):
                raise ValueError("Lost mounted bore in STEP")
        cad.shapes[key] = cad.extra[key] = copy
        cad.defs[key] = {
            "source": "mount",
            "library_ref": key,
            "triangles": mesh(root, key, copy),
            "rgba": [0.99, 0.52, 0.11, 1.0],
            "valid": True,
        }
        b = copy.BoundingBox()
        part = {
            "id": key,
            "parent": "mount",
            "matrix": np.eye(4).tolist(),
            "ref": key,
            "names": ["Interface concepts", key],
            "bounds": [b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax],
        }
        keys = cad.fixed + cad.frame + list(cad.extra)[:-1]
        cad.parts[key] = part
        cad.rows.append(part)
        overlaps = []
        replaced = []
        for fastener in spec.replaces:
            part_id = "receiver-" + fastener
            if part_id not in cad.frame:
                raise ValueError("Select a retained bolt")
            target_part = cad.parts[part_id]
            if part_id not in cad.frame or not any(
                w in target_part["names"][-1].lower() for w in ["screw", "bhcs", "bolt"]
            ):
                raise ValueError("Replace only existing frame bolts at the mounting points")
            box = target_part["bounds"]
            if (
                min(math.dist(q, [(box[0] + box[3]) / 2, (box[1] + box[4]) / 2]) for q in source)
                > 0.5
            ):
                raise ValueError("Bolt off mounting pattern")
            cad.frame.remove(part_id)
            cad.rows.remove(target_part)
            keys.remove(part_id)
            replaced.append(part_id)
        for _, j in paired(
            np.array([part["bounds"]]), np.array([cad.parts[k]["bounds"] for k in keys])
        ):
            k = keys[j]
            volume = cad.overlap(key, k, np.eye(4))
            if volume is None or volume > 0.01:
                overlaps.append({"key": k, "name": cad.parts[k]["names"][-1], "mm3": volume})
        evidence.append(
            {
                "id": key,
                "frame_mm": [[*xy, top + spec.rise_mm] for xy in source],
                "flange_mm": [[*xy, bottom] for xy in target],
                "mass_kg": copy.Volume() * 2.70e-6,
                "hole_mm": spec.hole_mm,
                "vertical_bores_verified": 4,
                "static_intersections": overlaps,
                "replace_bolts": replaced,
                "stack_height_mm": spec.rise_mm,
                "scope": "Concept assuming 2700 kg/m³. Bolt access, joint loads, material and fasteners require review.",
            }
        )
    return evidence
