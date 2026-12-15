"""Machine data for the fitted option. Verify the reimported profiles before issue."""

import json
import sys
from math import hypot
from pathlib import Path

from .api import worker
from .outfit import BH, BZ, drill_map, equipment
from .packages import save
from .swerve import BORE, HOLES, INCH, PLATE, axes
from .swerve_shop import dxf, inspection
from .swerve_stock import write_csv


def write_dxf(root, k, part, job, face):
    import cadquery as cq
    import ezdxf
    import numpy as np

    from .solids import extents

    x, y, z = job["size"]
    thick = z
    view = k
    if face == "outside":
        view += "-outside"
        part = part.rotate((0, 0, 0), (1, 0, 0), -90).translate((0, 0, y))
        thick = y
        y = z
    if not np.allclose(extents(part), (0, 0, 0, x, y, thick), rtol=0, atol=1e-5):
        raise ValueError("stock discrepancy " + view)
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    space = doc.modelspace()
    tube = k in ("cross", "side", "brace", "sill", "endstop")
    layer = "REFERENCE_ONLY" if tube else "CUT_OUTSIDE"
    for label, color in [
        (layer, 8 if tube else 3),
        ("DRILL_THRU", 5),
        ("SLOT_THRU", 6),
        ("BORE_DEPTH_1_50", 1),
    ]:
        doc.layers.add(label, color=color)
    path = root / f"{view}.dxf"
    if k == "pan":
        # Respect the three-quarter relief arcs in the actual OCCT perimeter.
        from cadquery.occ_impl.exporters.dxf import DxfDocument

        top = cq.Workplane("XY").newObject([part]).faces(">Z").val()
        outline = top.outerWire().translate((0, 0, -thick))
        drawing = DxfDocument()
        drawing.add_layer(layer, color=3)
        drawing.add_shape(outline, layer=layer)
        doc = drawing.document
        doc.units = ezdxf.units.MM
        space = doc.modelspace()
        for label, color in [("DRILL_THRU", 5), ("SLOT_THRU", 6)]:
            doc.layers.add(label, color=color)
    else:
        space.add_lwpolyline(
            [(0, 0), (x, 0), (x, y), (0, y)], close=True, dxfattribs={"layer": layer}
        )
    for a, b, diam, _, direction in job["holes"]:
        if direction != face:
            continue
        space.add_circle((a, b), diam / 2, dxfattribs={"layer": "DRILL_THRU"})
        if k.startswith("back_"):
            space.add_circle((a, b), 9.3, dxfattribs={"layer": "BORE_DEPTH_1_50"})
        pin = cq.Solid.makeCylinder(diam / 2 - 0.001, thick, pnt=(a, b, 0))
        if part.intersect(pin).Volume() > 1e-5:
            raise ValueError(f"blind {view} bore")
    for a, b, length, width, _ in job["slots"]:
        r = width / 2
        half = length / 2 - r
        space.add_lwpolyline(
            [
                (a - half, b - r, 0),
                (a + half, b - r, 1),
                (a + half, b + r, 0),
                (a - half, b + r, 1),
            ],
            format="xyb",
            close=True,
            dxfattribs={"layer": "SLOT_THRU"},
        )
    doc.saveas(path)
    disk = ezdxf.readfile(path)
    if disk.units != 4:
        raise ValueError("wrong drawing units")
    # Compare both through and shallow pocket levels. Tube profiles use
    # only the first mm to avoid the central void and cross drillings.
    levels = [(0, "BORE_DEPTH_1_50")]
    if k.startswith("back_"):
        levels.append((thick - 1, "DRILL_THRU"))
    for offset, skip in levels:
        slab = (
            cq.importers.importDXF(str(path), exclude=[skip]).wires().toPending().extrude(1).val()
        )
        slab = slab.translate((0, 0, offset))
        section = part.intersect(cq.Solid.makeBox(x, y, 1, pnt=(0, 0, offset)))
        if (
            not slab.isValid()
            or abs(slab.Volume() - section.Volume()) > 0.001
            or section.cut(slab).Volume() > 0.001
        ):
            raise ValueError(
                f"STEP vs DXF {view} discrepancy at {offset}: {slab.Volume()} {section.Volume()}"
            )


def verify(root):
    import cadquery as cq

    from .solids import location

    p = json.loads((root / "design.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    jobs = drill_map(p)
    n = 0
    for k, j in jobs.items():
        part = cq.importers.importStep(str(root / f"part-{k}.step")).val()
        for face in {v[4] for v in j["holes"]}:
            write_dxf(root, k, part, j, face)
            n += 1
    # Gussets are common to the frame and outfitted versions.
    dxf(root, "gusset", 127, 127, HOLES)
    section = (
        cq.importers.importDXF(str(root / "gusset.dxf")).wires().toPending().extrude(PLATE).val()
    )
    gusset = cq.importers.importStep(str(root / "part-gusset.step")).val()
    if abs(section.Volume() - gusset.Volume()) > 0.001 or section.cut(gusset).Volume() > 0.001:
        raise ValueError("gusset discrepancy")
    groups = {"rail": [], "bolts": [], "gusset": [], "pan": [], "attachment": []}
    for key, o in plan["model"]["occurrences"].items():
        pose = plan["placements"][key]
        k = o["part"]
        if k == "screw":
            groups["bolts"].append(pose["origin"][:2])
        if k not in ["cross", "side", "pan", "gusset"]:
            continue
        tr = location(pose).wrapped.Transformation()

        def world(x, y, tr=tr):
            v = cq.Vector(x, y, 0).toPnt().Transformed(tr)
            return (v.X(), v.Y())

        if k == "gusset":
            groups["gusset"] += [world(x, y) for x, y in HOLES]
        else:
            for x, y, _, role, _ in jobs[k]["holes"]:
                if role == "X2":
                    groups["rail"].append(world(x, y))
                elif role == "pan":
                    groups["attachment"].append(world(x, y))
                elif role.startswith("rail"):
                    groups["pan"].append(world(x, y))
    targets = [
        (q["origin"][0] + s * 12.7, q["origin"][1] + (76.2 if k[0] == "f" else -76.2))
        for k, q in axes(p).items()
        for s in range(-2, 3)
    ] + [
        (q["origin"][0] + (76.2 if k[1] == "r" else -76.2), q["origin"][1] + s * 12.7)
        for k, q in axes(p).items()
        for s in range(-2, 3)
    ]

    def deviation(a, b, n):
        if len(a) != n or len(b) != n or len({tuple(x) for x in a}) != n:
            raise ValueError("missing positions")
        return max(min(hypot(x - u, y - v) for u, v in b) for x, y in a)

    error = max(
        [deviation(groups[k], targets, 40) for k in ["rail", "bolts", "gusset"]]
        + [deviation(groups["pan"], groups["attachment"], 14)]
    )
    cargo_axes = None
    if "cargo_deck" in jobs:
        bore_axes = {}
        for part, placement in (("pan", "belly"), ("cargo_deck", "cargo_deck")):
            px, py = plan["placements"][placement]["origin"][:2]
            bore_axes[part] = [
                (x + px, y + py) for x, y, _, role, _ in jobs[part]["holes"] if role == "cargo post"
            ]
        posts = [plan["placements"][f"cargo_post_{i}"]["origin"][:2] for i in range(4)]
        cargo_axes = max(deviation(points, posts, 4) for points in bore_axes.values())
    # Recreate the rejected location from the actual final strap solids.
    conflicts = []
    for i, s in enumerate([-1, 1]):
        brace = (
            cq.importers.importStep(str(root / "part-brace.step"))
            .val()
            .moved(location(plan["placements"][f"brace_{i}"]))
        )
        for j in range(2):
            strap = (
                cq.importers.importStep(str(root / "part-strap.step"))
                .val()
                .moved(location(plan["placements"][f"hold_{j}"]))
            )
            conflicts.append(
                {
                    "pair": [f"brace_{i}", f"hold_{j}"],
                    "first_volume_mm3": brace.translate((0, s * (25.4 - equipment(p).brace), 0))
                    .intersect(strap)
                    .Volume(),
                    "final_volume_mm3": brace.intersect(strap).Volume(),
                    "final_distance_mm": brace.distance(strap),
                }
            )
    span = p["width_mm"] - 25.4
    inertia = (25.4**4 - 19.05**4 - BORE * (25.4**3 - 19.05**3)) / 12
    layout = equipment(p)
    # Reactions of a rigid carrier with its center of mass between two supports.
    force = 5.846 * 9.80665 * 3 / 2 * (1 + abs(layout.battery_y) / layout.brace)
    save(
        root,
        "drawing-check.json",
        {
            "max_axis_error_mm": error,
            "mount_axes": 40,
            "pan_axes": 14,
            "dxf_readback": n + 1,
            "lathe_operations": 4 if cargo_axes is not None else 0,
            **({"cargo_mount_axis_error_mm": cargo_axes} if cargo_axes is not None else {}),
            "strap_checks": conflicts,
            "zone_margin_mm": min(2.5 * INCH - BZ, BZ + BH - 5.75 * INCH),
            "perimeter_in": 2 * (p["width_mm"] + p["depth_mm"]) / INCH,
            "brace_sag_mm": force * span**3 / (48 * 69000 * inertia),
            "brace_load_n": force,
            "brace_mpa": force * span * 25.4 / (8 * inertia),
            "scope": "Independent simple beams. 3g equivalent vertical load on battery only. Higher support reaction using battery center offset. No impact or fastener qualification.",
        },
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))


def release(root, p, buy, load, mass_budget):
    from .outfit import BACK, FOAM
    from .outfit_parts import purchasing
    from .outfit_pdf import plot

    purchasing(root, p, buy)
    inspection(root, p)
    worker("outfit_shop", root)
    check = json.loads((root / "drawing-check.json").read_text())
    jobs = drill_map(p)
    jobs["gusset"] = {
        "count": 4,
        "size": [127, 127, PLATE],
        "stock": "AL36",
        "holes": [[x, y, BORE, "X2", "top"] for x, y in HOLES],
        "slots": [],
    }
    for key, length in [("pad_x", p["width_mm"] + 2 * (BACK + FOAM)), ("pad_y", p["depth_mm"])]:
        jobs[key] = {
            "count": 2,
            "size": [length, FOAM, BH],
            "stock": "PE",
            "holes": [],
            "slots": [],
        }
    cuts = []
    drills = []
    for k, j in jobs.items():
        l, b, h = j["size"]
        tube = k in ("cross", "side", "brace", "sill", "endstop")
        back = k.startswith("back_")
        soft = k.startswith("pad_")
        cuts.append(
            {
                "part": k,
                "qty": j["count"],
                "stock": j["stock"],
                "length_mm": round(l, 3),
                "width_mm": round(b, 3),
                "height_mm": round(h, 3),
                "wall_mm": (p["wall_mm"] if k in ("cross", "side") else PLATE) if tube else "",
                "step": "part-" + k + ".step",
                "dxf": "" if soft else k + ".dxf",
                "second_face": k + "-outside.dxf" if k in ("cross", "side") else "",
                "operation": "Cut foam. Test wrap both colors."
                if soft
                else "Saw to length, drill both walls. Ignore reference outline."
                if tube
                else "Route and counterbore outboard face before covering"
                if back
                else "Route perimeter, drill and slot as drawn",
            }
        )
        for x, y, diam, role, face in j["holes"]:
            drills.append(
                {
                    "part": k,
                    "qty": j["count"],
                    "face": "outboard" if back else face,
                    "x_mm": x,
                    "y_mm": y,
                    "diameter_mm": diam,
                    "slot_overall_mm": "",
                    "through": "both walls" if tube else "sheet",
                    "counterbore": "18.6 x 1.5 deep" if back else "",
                    "purpose": role,
                }
            )
        for x, y, length, width, role in j["slots"]:
            drills.append(
                {
                    "part": k,
                    "qty": j["count"],
                    "face": "top",
                    "x_mm": x,
                    "y_mm": y,
                    "diameter_mm": width,
                    "slot_overall_mm": length,
                    "through": "sheet, slot along X",
                    "counterbore": "",
                    "purpose": role,
                }
            )
    if payload := p.get("payload"):
        from .payload import POST_DIAMETER, lathe_sheet

        cuts.append(
            {
                "part": "cargo_post",
                "qty": 4,
                "stock": "CARGO-ROUND",
                "length_mm": payload["post_mm"],
                "width_mm": POST_DIAMETER,
                "height_mm": POST_DIAMETER,
                "wall_mm": "",
                "step": "part-cargo_post.step",
                "dxf": "",
                "second_face": "",
                "operation": "Face both ends, drill and tap #10-32 on axis at each end. See cargo-post.pdf.",
            }
        )
        lathe_sheet(root, payload)
    write_csv(root, "make.csv", cuts)
    write_csv(root, "drill.csv", drills)
    plot(root, p, buy, load, check, jobs, mass_budget)
    return check
