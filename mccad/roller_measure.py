"""Extract an installed working surface, separate from the bore, hub and end flanges."""

import csv
import math
from itertools import combinations

import cadquery as cq
import numpy as np

from .assembly_edit import installed, shape_library
from .exchange import placement
from .imports import home
from .packages import save, sha


def land(body, spec):
    candidates = []
    for f in body.Faces():
        if f.geomType() != "CYLINDER":
            continue
        cyl = f._geomAdaptor().Cylinder()
        dia = 2 * cyl.Radius()
        if spec.diameter_mm is not None and abs(dia - spec.diameter_mm) > 0.05:
            continue
        a = np.array(cyl.Axis().Direction().Coord())
        a *= np.sign(a[np.argmax(abs(a))])
        p = np.array(cyl.Axis().Location().Coord())
        # STEP and extrusion surfaces may have opposite parametric orientations.
        # Check the solid's outward normal against the actual radial vector.
        u0, u1, v0, v1 = f.uvBounds()
        normal, sample = f.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
        rel = np.array(sample.toTuple()) - p
        radial = rel - a * (rel @ a)
        if np.dot(normal.toTuple(), radial) < 0.499 * dia:
            continue
        ends = np.array([np.dot(a, np.array(v.toTuple()) - p) for v in f.Vertices()])
        if len(ends) < 2:
            continue
        length = float(np.ptp(ends))
        if length < spec.min_land_mm:
            continue
        ratio = f.Area() / (math.pi * dia * length)
        if abs(ratio - 1) > 1.0e-4 or not f.isValid():
            continue
        center = p + a * float((ends.min() + ends.max()) / 2)
        candidates.append(
            {
                "diameter_mm": dia,
                "length_mm": length,
                "axis": a.tolist(),
                "center_mm": center.tolist(),
                "start_mm": (center - length * a / 2).tolist(),
                "end_mm": (center + length * a / 2).tolist(),
                "area_mm2": f.Area(),
            }
        )
    if not candidates:
        raise ValueError(
            f"{spec.instance} has no complete exterior cylindrical land in the requested range"
        )
    candidates.sort(key=lambda c: -c["area_mm2"])
    if len(candidates) > 1 and candidates[1]["area_mm2"] >= 0.999 * candidates[0]["area_mm2"]:
        raise ValueError("Ambiguous roller land. Isolate one occurrence or specify diameter")
    return candidates[0] | {"candidates": len(candidates)}


def axis_gap(a, b):
    u = np.array(a["axis"])
    if abs(u @ b["axis"]) < 0.9999999:
        return
    d = np.array(b["center_mm"]) - a["center_mm"]
    axial = float(d @ u)
    overlap = min(
        a["length_mm"], b["length_mm"], (a["length_mm"] + b["length_mm"]) * 0.5 - abs(axial)
    )
    if overlap <= 0:
        return
    return float(np.linalg.norm(d - axial * u)) - (a["diameter_mm"] + b["diameter_mm"]) * 0.5


def cylinder(r):
    return cq.Solid.makeCylinder(
        r["diameter_mm"] / 2, r["length_mm"], tuple(r["start_mm"]), tuple(r["axis"])
    )


def witness(root, name, parts):
    solid = cq.Compound.makeCompound(parts)
    dest = root / name
    cq.exporters.export(solid, str(dest))
    back = cq.importers.importStep(str(dest)).val()
    if (
        not back.isValid()
        or len(solid.Solids()) != len(back.Solids())
        or not math.isclose(solid.Volume(), back.Volume(), rel_tol=1e-5)
    ):
        raise ValueError("Invalid STEP witness")
    return len(back.Solids())


def geometry(source):
    tree = installed(source)
    _, _, shape = shape_library(tree["definitions"])
    by_id = {i["id"]: i for i in tree["instances"]}

    def load(k):
        if k not in by_id:
            raise ValueError(f"Unknown occurrence {k}")
        r = by_id[k]
        return shape(r["ref"]).moved(placement(r["matrix"]))

    return tree, by_id, load


def measure(cfg, root):
    from .roller_film import survey_movie

    tree, by_id, load = geometry(cfg.source)
    rolls = []
    solids = {}
    checks = []
    for spec in cfg.rollers:
        k = spec.instance
        obj = load(k)
        sols = obj.Solids()
        if len(sols) != 1:
            raise ValueError("Choose one solid per occurrence")
        solids[k] = obj
        r = by_id[k]
        meta = tree["definitions"][r["ref"]]
        asset = home(cfg.source) / "library" / (meta["library_ref"] + ".bin")
        rolls.append(
            land(obj, spec)
            | {
                "solid_valid": obj.isValid(),
                "instance": k,
                "group": spec.group,
                "ratio": spec.ratio,
                "path": r["names"],
                "body_sha256": sha(asset),
                "placement": r["matrix"],
            }
        )
    for a, b in combinations(rolls, 2):
        if a["ratio"] * b["ratio"] >= 0:
            continue
        gap = axis_gap(a, b)
        if gap is None or gap > cfg.diameter_mm * 1.12:
            continue
        actual = (
            solids[a["instance"]].distance(solids[b["instance"]])
            if a["solid_valid"] and b["solid_valid"]
            else None
        )
        checks.append(
            {
                "a": a["instance"],
                "b": b["instance"],
                "land_gap_mm": gap,
                "minimum_solid_distance_mm": actual,
                "diameter_minus_gap_mm": cfg.diameter_mm - gap,
            }
        )
    checks.sort(key=lambda a: a["land_gap_mm"])
    bank = {
        "rollers": rolls,
        "opposing_pairs": checks,
        "source": cfg.source,
        "diameter_mm": cfg.diameter_mm,
    }
    save(root, "bank.json", bank)
    with (root / "measurements.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "occurrence",
                "group",
                "diameter_mm",
                "land_mm",
                "cx_mm",
                "cy_mm",
                "cz_mm",
                "axis_x",
                "axis_y",
                "axis_z",
                "assumed_ratio",
            ]
        )
        for r in rolls:
            w.writerow(
                [
                    r["instance"],
                    r["group"],
                    r["diameter_mm"],
                    r["length_mm"],
                    *r["center_mm"],
                    *r["axis"],
                    r["ratio"],
                ]
            )
    n = witness(root, "contacts.step", [cylinder(r) for r in rolls])
    valid = [solids[r["instance"]] for r in rolls if r["solid_valid"]]
    if valid:
        witness(root, "valid-bodies.step", valid)
    survey_movie(root, bank)
    return {
        "source": cfg.source,
        "occurrences": len(by_id),
        "invalid_parent_solids": [r["instance"] for r in rolls if not r["solid_valid"]],
        "measured": n,
        "diameters_mm": sorted({round(r["diameter_mm"], 5) for r in rolls}),
        "opposing_pairs": checks[:12],
        "scope": "Largest complete exterior cylindrical face by area per selected solid. End features are omitted from contact lands. Overlap is geometric compression demand for a centered sphere. Speed ratios and selection are supplied by the caller.",
    }
