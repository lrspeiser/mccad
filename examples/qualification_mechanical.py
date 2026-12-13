"""Screen and export a serviceable cross-feed cassette as a review package."""

import argparse
import csv
import itertools
import json
from dataclasses import asdict
from math import pi
from pathlib import Path

import cadquery as cq
import numpy as np

from mccad.broadphase import candidates
from mccad.mixtape import BALL, removal, world
from mccad.packages import save, sha
from mccad.solids import extents
from mccad.transfer_cassette import DRIVE_X, RAMP_X, Cassette, solids


def outline(params):
    """Screen simplified cassette volumes, then retain exact CAD evidence below."""
    extent = params.idler_x - DRIVE_X + 54
    y = params.center_y
    return [
        [DRIVE_X - 30, y - 31.75, 121, DRIVE_X - 30 + extent, y + 27.5, 221],
        [
            81,
            y + 99.057 - params.support_width_mm / 2,
            91,
            RAMP_X,
            y + 99.057 + params.support_width_mm / 2,
            98,
        ],
    ]


def stock(key):
    if any(t in key for t in ["bearing-envelope", "collar-envelope", "motor", "coupler", "belt"]):
        return "buy or reference", None
    if "support" in key or "guard" in key:
        return "UHMW envelope", 0.94
    if "shaft" in key:
        return "steel stock", 7.85
    return "6061-T6 envelope", 2.70


def collisions(shape_map, source_rows, cache):
    bounds = np.array([row["bounds"] for row in source_rows])
    boxes = np.array([extents(p) for p in shape_map.values()])
    mask = candidates(boxes, bounds)
    library = {}
    overlaps = []
    unresolved = []
    tested = 0
    data = json.loads((cache / "tree.json").read_text())
    for a, (name, shape) in enumerate(shape_map.items()):
        for j in np.flatnonzero(mask[a]):
            lo, hi = (
                np.maximum(boxes[a, :3], bounds[j, :3]),
                np.minimum(boxes[a, 3:], bounds[j, 3:]),
            )
            if min(hi - lo) < 1e-5:
                continue
            row = source_rows[j]
            ref = row["id"]
            meta = data["definitions"][row["ref"]]
            if not meta["valid"] or meta["kind"] != "Solid":
                unresolved.append({"part": name, "retained_occurrence": ref})
                continue
            if ref not in library:
                library[ref] = world(cache, row)
            v = abs(shape.intersect(library[ref]).Volume())
            tested += 1
            if v > 1e-4:
                overlaps.append({"part": name, "retained_occurrence": ref, "overlap_mm3": v})
    internal = []
    for (key, a), (other, b) in itertools.combinations(shape_map.items(), 2):
        lo, hi = (
            np.maximum(extents(a)[:3], extents(b)[:3]),
            np.minimum(extents(a)[3:], extents(b)[3:]),
        )
        if min(hi - lo) < 1e-5:
            continue
        v = abs(a.intersect(b).Volume())
        if v > 1e-4:
            internal.append({"first": key, "second": other, "overlap_mm3": v})
    return {
        "tested": tested,
        "retained_hits": overlaps,
        "internal_hits": internal,
        "unresolved": unresolved,
    }


def sweep(cache, rows):
    items = []
    part_bounds = np.array([r["bounds"] for r in rows])
    for x, y, speed, grade, width in itertools.product(
        (100, 113, 127, 146, 167, 185), (-90, -84, -78), (0.6, 1.2, 1.6), (0.14, 0.18), (10, 14)
    ):
        params = Cassette(x, y, 3, width, speed)
        cases = outline(params)
        count = int(candidates(cases, part_bounds).sum())
        approx = 2 * (x - DRIVE_X + 54) * 55 * 6 * 2.7e-6
        items.append(
            {
                "parameters": asdict(params),
                "tray_grade": grade,
                "aabb_candidates": count,
                "estimated_plate_mass_kg": approx,
                "unpowered_x_span_mm": RAMP_X - x,
                "model": "active transverse cassette",
            }
        )
    # A pair of architecture controls accompany the numeric cassette search.
    items.sort(
        key=lambda r: (r["aabb_candidates"], r["unpowered_x_span_mm"], r["estimated_plate_mass_kg"])
    )
    finalists = []
    designs = set()
    for item in items:
        params = Cassette(**item["parameters"])
        key = params.idler_x, params.center_y
        if key in designs:
            continue
        designs.add(key)
        report = collisions(dict(solids(params)), rows, cache)
        finalists.append(item | {"exact": report})
        if len(finalists) == 18:
            break
    return items, finalists


def packet(cache, root):
    root.mkdir(parents=True, exist_ok=True)
    tree = json.loads((cache / "tree.json").read_text())
    rows = [r for r in tree["instances"] if not removal(r)]
    items, finalists = sweep(cache, rows)
    winner = min(
        finalists,
        key=lambda r: (
            len(r["exact"]["retained_hits"]) + len(r["exact"]["internal_hits"]),
            len(r["exact"]["unresolved"]),
            # Preserve the established nominal CAD alignment after solid fit.
            # The ball sweep verifies this datum independently.
            abs(r["parameters"]["center_y"] + 84),
            r["unpowered_x_span_mm"],
        ),
    )
    design = Cassette(**winner["parameters"])
    shapes = dict(solids(design))
    fit_nominal = winner["exact"]
    fit_limits = {
        str(offset): collisions(dict(solids(design, offset)), rows, cache)
        for offset in (-design.adjustment_mm, design.adjustment_mm)
    }
    draft = cq.Assembly(name="Cross-feed cassette layout")
    bom = []
    for name, part in shapes.items():
        state, density = stock(name)
        part.exportStep(str(root / (name + ".step")))
        reopened = cq.importers.importStep(str(root / (name + ".step"))).val()
        if len(reopened.Solids()) != 1 or not reopened.isValid():
            raise ValueError(f"part STEP check failed {name}")
        draft.add(part, name=name)
        dims = np.array(extents(part)[3:]) - extents(part)[:3]
        volume = part.Volume()
        bom.append(
            {
                "id": name,
                "qty": 1,
                "category": state,
                "length_mm": round(dims[0], 3),
                "width_mm": round(dims[1], 3),
                "height_mm": round(dims[2], 3),
                "estimated_mass_kg": round(volume * density / 1e6, 6) if density else "",
                "step_sha256": sha(root / (name + ".step")),
            }
        )
    with (root / "prototype-bom.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(bom[0]))
        writer.writeheader()
        writer.writerows(bom)
    draft.export(str(root / "cassette.step"))
    reopened = cq.importers.importStep(str(root / "cassette.step")).val().Solids()
    if len(reopened) != len(shapes) or not all(p.isValid() for p in reopened):
        raise ValueError("cassette assembly STEP check failed")
    for key in ("low-plate", "high-plate", "motor-flange", "support-guide"):
        shape = shapes[key]
        highest = max(f.Center().z for f in shape.Faces())
        wires = cq.Compound.makeCompound(
            [
                wire
                for f in shape.Faces()
                if abs(f.Center().z - highest) < 1e-5
                for wire in f.Wires()
            ]
        )
        cq.exporters.exportDXF(wires, str(root / (key + ".dxf")))
    guide_top = extents(shapes["support-guide"])[5]
    report = {
        "source": tree["source"],
        "status": "review_only",
        "architecture_controls": [
            {"model": "stock two-outlet separator", "source": "Team 971 original configuration"},
            {"model": "passive guide", "status": "no validated routing at zero conveyor power"},
        ],
        "variants": items,
        "finalists": finalists,
        "selected": winner,
        "fit_at_takeup_limits": fit_limits,
        "solid_parts": len(shapes),
        "volume_mm3": sum(p.Volume() for p in shapes.values()),
        "stock_mass_estimate_kg": sum(row["estimated_mass_kg"] or 0 for row in bom),
        "unknown_buy_mass_count": sum(row["estimated_mass_kg"] == "" for row in bom),
        "belt_length_mm": design.belt_mm,
        "review": {
            "bearing_nominal_mm": [10, 19, 5],
            "pin_diameter_mm": 10,
            "drum_diameter_mm": 42,
            "fastener_concept": "M4 clearance holes at two hanger positions. Grip, thread retention and tool access require the chassis attachment survey.",
            "idler_travel_mm": [-design.adjustment_mm, design.adjustment_mm],
            "belt_length_variation_mm": 4 * design.adjustment_mm,
            "guide_span_mm": [81, RAMP_X],
            "guide_nominal_gap_to_ball_bottom_mm": 173.1 - BALL / 2 - guide_top,
            "tray_fill": "preload only",
            "drive_speed_m_s": design.speed_m_s,
            "drum_rpm": design.speed_m_s / (pi * 0.042) * 60,
            "datum": "Mixtape imported world coordinates in mm",
            "limitations": "Unqualified collision and manufacturability. Rollers, bearings, motor and belts are geometry envelopes. Loads and vendors require actual measurements and part confirmation.",
        },
        "acceptance": {
            "no_interference": not (
                fit_nominal["retained_hits"]
                or fit_nominal["internal_hits"]
                or fit_nominal["unresolved"]
            )
        },
    }
    save(root, "cassette-review.json", report)
    print(len(items), len(finalists), report["solid_parts"], report["acceptance"], flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    packet(options.cache, options.output)
