"""Read the plate, fasteners and cutting geometry back from their interchange files."""

import json
import sys
from collections import Counter
from math import dist, isclose, pi
from pathlib import Path

import cadquery as cq
import ezdxf

from .installed_check import require_close
from .packages import save, sha
from .solids import extents, location, readback
from .topology import BORE, STACK_TOL, Transfer


def check_dxf(path, plan, task):
    def segment(p, q):
        return tuple(sorted(tuple(round(c, 3) for c in xy[:2]) for xy in (p, q)))

    expected = Counter()
    for f in plan["model"]["features"].values():
        if f["op"] == "extrude":
            loop = f["profile"]
            expected.update(segment(p, loop[i - 1]) for i, p in enumerate(loop))
    observed = Counter()
    holes = []
    doc = ezdxf.readfile(path)
    if doc.units != ezdxf.units.MM:
        raise ValueError("expected mm DXF")
    for entity in doc.modelspace():
        data = entity.dxf
        if entity.dxftype() == "LINE":
            observed[segment(tuple(data.start), tuple(data.end))] += 1
        elif entity.dxftype() == "CIRCLE" and isclose(data.radius, BORE, abs_tol=1e-6):
            holes.append(list(data.center)[:2])
        else:
            raise ValueError("unexpected DXF curve or radius")
    if (
        observed != expected
        or len(holes) != len(task.sites)
        or any(min(dist(s.xy, h) for h in holes) > 1e-5 for s in task.sites)
    ):
        raise ValueError("DXF profile or mounting pattern changed")
    return {"segments": sum(observed.values()), "circles": len(holes)}


def inspect(root):
    plan = json.loads((root / "plan.json").read_text())
    case = json.loads((root / "load.json").read_text())
    if sha(root / "part-web.step") != case["step_sha256"]:
        raise ValueError("plate hash mismatch")
    task = Transfer.model_validate(case["requirement"])
    p = case["parameters"]
    t = p["thickness_mm"]
    parts = {
        k: cq.importers.importStep(str(root / f"part-{k}.step")).solids().val()
        for k in plan["model"]["parts"]
    }
    objects = {
        k: parts[v["part"]].moved(location(plan["placements"][k]))
        for k, v in plan["model"]["occurrences"].items()
    }
    actual = readback(root / "assembly.step", objects)
    plate = actual["web"]
    x, y, z, x1, y1, z1 = extents(plate)
    if min(x, y, task.width_mm - x1, task.height_mm - y1) < -1e-5 or not isclose(
        plate.Volume(), p["area_mm2"] * t, rel_tol=1e-7
    ):
        raise ValueError("sheet envelope or volume mismatch")
    require_close([z, z1], [0, t], "sheet faces")
    axes = []
    for face in plate.Faces():
        if face.geomType() == "CYLINDER":
            surface = face._geomAdaptor()
            point = surface.Axis().Location()
            require_close(
                [surface.Radius(), abs(surface.Axis().Direction().Z())], [BORE, 1], "bore geometry"
            )
            axes.append((point.X(), point.Y()))
    if len(axes) != len(task.sites):
        raise ValueError("missing hole")
    details = []
    for i, site in enumerate(task.sites):
        axis = min(axes, key=lambda q: dist(q, site.xy))
        axes.remove(axis)
        require_close(axis, site.xy, "bore moved")
        washer, screw = actual[f"washer_{i}"], actual[f"screw_{i}"]
        for item, lo, hi in [(washer, t, t + 1), (screw, t + 1 - p["screw_mm"], t + 5)]:
            a, b, c, d, e, f = extents(item)
            require_close(
                [(a + d) / 2, (b + e) / 2, c, f],
                [*axis, lo, hi],
                "fastener axis or seating mismatch",
            )
        engagement = -extents(screw)[2]
        if (
            engagement - STACK_TOL + 1e-6 < task.min_engagement_mm
            or engagement + STACK_TOL > task.tapped_depth_mm + 1e-6
        ):
            raise ValueError("screw outside grip range")
        if washer.distance(plate) > 1e-6 or screw.distance(washer) > 1e-6:
            raise ValueError("unseated washer")
        if not isclose(screw.distance(plate), 0.25, abs_tol=1e-5):
            raise ValueError("shank clearance")
        # Measure the smooth shaft through the plate inside the STEP model.
        slab = cq.Solid.makeBox(12, 12, t, (axis[0] - 6, axis[1] - 6, 0))
        shaft = screw.intersect(slab)
        xx, yy, _, uu, vv, _ = extents(shaft)
        require_close([uu - xx, vv - yy, shaft.Volume()], [4, 4, 4 * pi * t], "shaft section")
        details.append(
            {
                "shank_mm": uu - xx,
                "center_mm": site.xy,
                "engagement_mm": engagement,
                "radial_gap_mm": 0.25,
            }
        )
    gaps = []
    for o in task.keepouts:
        column = cq.Solid.makeCylinder(o.radius_mm, 60, (*o.xy, -20))
        gaps.append(min(obj.distance(column) for obj in actual.values()))
    dxf = root / "web.dxf"
    top = cq.Workplane("XY").newObject(plate.Faces()).faces(">Z").val()
    cq.exporters.exportDXF(cq.Workplane("XY").newObject(top.Wires()), str(dxf))
    save(
        root,
        "fit.json",
        {
            "thickness_mm": z1 - z,
            "assembly_sha256": sha(root / "assembly.step"),
            "dxf": check_dxf(dxf, plan, task),
            "joints": len(details),
            "interfaces": details,
            "clearances_mm": gaps,
            "obstructions": sum(gap < task.clearance_mm - 1e-6 for gap in gaps),
        },
    )


if __name__ == "__main__":
    inspect(Path(sys.argv[1]))
