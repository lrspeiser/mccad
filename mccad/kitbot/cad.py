"""Make review STEP files with CadQuery. All proposals are data, never executable code."""

import json
import time

from .trials import DATA, score


def build(case, p, out):
    from math import isclose

    import cadquery as cq

    check = score(case, p)
    if not check["passed"]:
        raise ValueError("Proposal failed the dimensional screen")
    out.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    if case == "intake":
        # In the normalized chassis frame, with two existing through holes per foot.
        items = []
        for side in DATA["holes"].values():
            a, b = [side[int(p[key])] for key in ("i", "j")]
            solid = cq.Solid.makeBox(72, 25.4, 6, (260, a[1] - 12.7, a[2] + p["z"] - 6))
            for x, y, z, d in [a, b]:
                solid = solid.cut(cq.Solid.makeCylinder(2.6, 8, (x + p["x"], y, z + p["z"] - 7)))
            items.append(solid)
        name = "pivot-adapters"
    elif case == "battery":
        solid = cq.Solid.makeBox(177.8, 152.4, 3.175, (12.7, -121.412, -3.175))
        for key, xx, y in [
            ("small", [25.4, 76.2, 127, 177.8], 18.288),
            ("large", [50.8, 152.4], -108.712),
        ]:
            for x in xx:
                solid = solid.cut(cq.Solid.makeCylinder(p[key] / 2, 6, (x, y, -4)))
        items = [solid]
        name = "removable-floor"
    else:
        # Pitch cylinders with the original hex bores, no manufactured tooth profiles.
        items = []
        for count, height, flat in [(p["small"], 40.64, 9.525), (p["output"], 0, 12.7)]:
            blank = (
                cq.Workplane("YZ", origin=(0, 0, height)).circle(count * 25.4 / 40).extrude(9.525)
            )
            bore = (
                cq.Workplane("YZ", origin=(-1, 0, height))
                .polygon(6, flat, circumscribed=True)
                .extrude(12)
            )
            items.append(blank.cut(bore).val())
        name = "pitch-reference"
    path = out / (name + ".step")
    part = cq.Compound.makeCompound(items)
    if not part.isValid() or len(part.Solids()) != len(items):
        raise ValueError("Invalid solid")
    cq.exporters.export(part, str(path))
    reopened = cq.importers.importStep(str(path)).solids().vals()
    if (
        len(reopened) != len(items)
        or not all(s.isValid() for s in reopened)
        or not isclose(sum(s.Volume() for s in reopened), part.Volume(), rel_tol=1e-6)
    ):
        raise ValueError("STEP round trip failed")
    return {
        "file": path.name,
        "solids": len(items),
        "volume_mm3": round(part.Volume(), 3),
        "seconds": round(time.perf_counter() - t, 4),
    }


def drop_check(p, out):
    """Independent B-rep check at the specified service endpoint, including failed trials."""
    import cadquery as cq

    x, y, z, X, Y, Z = DATA["box"]
    width, depth = X - x, Y - y
    ground = -51.562 - p["lift"]
    floor = cq.Solid.makeBox(width + 80, depth + 80, 250, (x - 40, y - 40, ground - 250))
    pack = cq.Solid.makeBox(width, depth, Z - z, (x, y + p["y"], -220))
    out.mkdir(parents=True, exist_ok=True)
    path = out / "battery-clearance.step"
    cq.exporters.export(cq.Compound.makeCompound([floor, pack]), str(path))
    solids = cq.importers.importStep(str(path)).solids().vals()
    if len(solids) != 2 or not all(s.isValid() for s in solids):
        raise ValueError("Invalid clearance STEP")
    plate, battery = sorted(solids, key=lambda s: s.Volume(), reverse=True)
    intersection = plate.intersect(battery).Volume()
    gap = plate.distance(battery) if intersection <= 1e-6 else -intersection / (width * depth)
    if abs(gap - (p["lift"] + 51.562 - 220)) > 0.001:
        raise ValueError("Clearance differs from the analytic result")
    return {
        "file": path.name,
        "signed_gap_mm": round(gap, 3),
        "overlap_mm3": round(intersection, 3),
    }


def export(report, folder):
    for case, row in report.items():
        for key in ("mccad", "gpt", "claude"):
            trial = row.get(key)
            if (
                case == "battery"
                and trial
                and "proposal" in trial
                and 0 <= trial["proposal"]["lift"] <= 500
            ):
                trial["drop"] = drop_check(trial["proposal"], folder / key)
            if trial and trial.get("passed"):
                trial["cad"] = build(case, trial["proposal"], folder / key)
    (folder / "evidence.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
