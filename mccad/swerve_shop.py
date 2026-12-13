"""Issue 1:1 tool geometry and inspect its interface against the exported STEP."""

import json
import math
import sys
from pathlib import Path

from .api import worker
from .packages import save, sha
from .swerve import BORE, CORNERS, ELBOW, HOLES, PLATE, H, L, W, axes, blanks
from .swerve_stock import write_csv


def parts(p):
    for name, (length, holes) in blanks(p).items():
        yield name, 2, length, W, H, holes
    yield "gusset", 4, L, L, PLATE, HOLES


def dxf(root, name, length, width, holes):
    import ezdxf

    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    space = doc.modelspace()
    layer = "CUT_OUTSIDE" if name == "gusset" else "REFERENCE_ONLY"
    doc.layers.add(layer, color=3 if name == "gusset" else 8)
    doc.layers.add("DRILL_THRU", color=5)
    if name == "gusset":
        points = [
            (0, 0, 0),
            (L, 0, 0),
            (L, W, 0),
            (ELBOW, W, 1 - math.sqrt(2)),
            (W, ELBOW, 0),
            (W, L, 0),
            (0, L, 0),
        ]
    else:
        points = [(0, 0, 0), (length, 0, 0), (length, width, 0), (0, width, 0)]
    space.add_lwpolyline(points, format="xyb", close=True, dxfattribs={"layer": layer})
    for x, y in holes:
        space.add_circle((x, y), BORE / 2, dxfattribs={"layer": "DRILL_THRU"})
    path = root / (name + ".dxf")
    doc.saveas(path)


def verify_drawings(root):
    import cadquery as cq
    import ezdxf
    import numpy as np

    from .solids import extents, location

    p = json.loads((root / "design.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    observed = {}
    for k, _, length, width, thick, holes in parts(p):
        part = cq.importers.importStep(str(root / f"part-{k}.step")).val()
        if not np.allclose(extents(part), (0, 0, 0, length, width, thick), atol=1e-5, rtol=0):
            raise ValueError("stock envelope disagreement")
        # Sweep each imported DXF, including its interior wires, and compare the
        # full-depth drilled outline to the STEP's material at the upper surface.
        path = root / (k + ".dxf")
        doc = ezdxf.readfile(path)
        loop = list(doc.modelspace().query("LWPOLYLINE"))
        circles = list(doc.modelspace().query("CIRCLE"))
        expected_layer = "CUT_OUTSIDE" if k == "gusset" else "REFERENCE_ONLY"
        if (
            doc.units != 4
            or len(loop) != 1
            or not loop[0].closed
            or loop[0].dxf.layer != expected_layer
            or len(circles) != 10
            or len(doc.modelspace()) != 11
        ):
            raise ValueError("DXF layer or scale mismatch")
        slab = cq.importers.importDXF(str(path)).wires().toPending().extrude(1).val()
        section = part.intersect(cq.Solid.makeBox(length, width, 1))
        if (
            not slab.isValid()
            or abs(slab.Volume() - section.Volume()) > 1e-4
            or section.cut(slab).Volume() > 1e-4
        ):
            raise ValueError("DXF contour differs from STEP")
        points = []
        for c in circles:
            if abs(c.dxf.radius - BORE / 2) > 1e-6 or c.dxf.layer != "DRILL_THRU":
                raise ValueError("DXF diameter changed")
            x, y, _ = c.dxf.center
            points.append((x, y))
            pin = cq.Solid.makeCylinder(BORE / 2 - 0.001, thick, pnt=(x, y, 0))
            if part.intersect(pin).Volume() > 1e-6:
                raise ValueError("incomplete clearance hole")
        if sorted(points) != sorted(holes):
            raise ValueError("datum mismatch")
        observed[k] = points
    world = {"tube": [], "gusset": [], "screw": []}
    for name, occ in plan["model"]["occurrences"].items():
        pose = plan["placements"][name]
        k = occ["part"]
        if k == "screw":
            world["screw"].append(pose["origin"][:2])
        else:
            tr = location(pose).wrapped.Transformation()
            for x, y in observed[k]:
                v = cq.Vector(x, y, 0).toPnt().Transformed(tr)
                world["gusset" if k == "gusset" else "tube"].append([v.X(), v.Y()])
    targets = []
    for pose in axes(p).values():
        for i in range(5):
            for x, z in [(-76.2, 25.4 - 12.7 * i), (-25.4 + 12.7 * i, 76.2)]:
                targets.append(
                    (np.array(pose["origin"]) + np.array(pose["rotation"]) @ [x, 0, z])[:2]
                )
    error = 0
    for found in world.values():
        dist = np.linalg.norm(np.array(targets)[:, None, :] - np.array(found), axis=2)
        if len(found) != 40 or len(set(dist.argmin(axis=1))) != 40:
            raise ValueError("mounting map incomplete")
        error = max(error, float(dist.min(axis=1).max()))
    save(
        root,
        "drawing-check.json",
        {
            "max_axis_error_mm": error,
            "mount_axes": 40,
            "dxf_readback": 3,
            "lathe_operations": 0,
            "scope": "DXF layers, millimetres, profiles, through bores and 40 assembled axes versus WCP-1701 nominal pattern. No machine simulation.",
        },
    )


def inspection(root, p):
    dims, rules = {}, []

    def gauge(k, nominal, low, high):
        dims[k] = nominal
        rules.append(
            {
                "name": k,
                "kind": "linear",
                "components": [{"terms": {k: 1}, "offset_mm": 0}],
                "min_mm": low,
                "max_mm": high,
            }
        )

    for key in CORNERS:
        length = blanks(p)["cross" if key in ("fr", "rl") else "side"][0]
        gauge(key + "_length", length, round(length - 0.1, 3), round(length + 0.1, 3))
        gauge(key + "_min_dia", BORE, BORE, 5.4)
        gauge(key + "_max_dia", BORE, BORE, 5.4)
        gauge(key + "_max_stack_offset", 0, 0, 0.15)
        gauge(key + "_min_tip", PLATE, 2.5, 4)
        gauge(key + "_max_tip", PLATE, 2.5, 4)
    gauge("abs_diagonal_difference", 0, 0, 0.5)
    save(
        root,
        "inspection.json",
        {
            "version": "inspection.v1",
            "dimensions": dims,
            "rules": rules,
            "assembly_sha256": sha(root / "assembly.step"),
            "scope": "Proposed first-article dimensions in mm. Rail named for starting corner, traversed counterclockwise from RL. Diameter extrema across all 30 clearance openings per corner. Largest radial offset from tapped axis through stack. Tip projection below flange. Confirm every screw and verify full free steering separately.",
        },
    )


def issue(root, p, buy, load):
    from .swerve_pdf import plot

    cuts = []
    holes = []
    for name, qty, length, width, thick, points in parts(p):
        dxf(root, name, length, width, points)
        cuts.append(
            {
                "part": name,
                "qty": qty,
                "stock": "WCP-1315" if name == "gusset" else p["tube"],
                "alloy": "6061-T6",
                "length_mm": length,
                "width_mm": width,
                "height_mm": thick,
                "wall_mm": p["wall_mm"] if name != "gusset" else "",
                "step": f"part-{name}.step",
                "dxf": name + ".dxf",
                "operation": "Router contour and through holes"
                if name == "gusset"
                else "Square saw. Drill both narrow faces. DXF outer rectangle reference only.",
            }
        )
        for i, (x, y) in enumerate(points):
            holes.append(
                {
                    "part": name,
                    "id": i + 1,
                    "x_mm": x,
                    "y_mm": y,
                    "diameter_mm": BORE,
                    "thru": "sheet" if name == "gusset" else "both walls",
                    "datum": "lower left as drawn, top view",
                }
            )
    write_csv(root, "make.csv", cuts)
    write_csv(root, "drill.csv", holes)
    inspection(root, p)
    worker("swerve_shop", root)
    plot(root, p, buy, load)
    return json.loads((root / "drawing-check.json").read_text())


if __name__ == "__main__":
    verify_drawings(Path(sys.argv[1]))
