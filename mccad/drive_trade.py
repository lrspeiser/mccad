"""Screen a supported shaft and a central lever at a specified operating point."""

import csv
import math
from itertools import combinations, product

from .packages import save


def design(c, b, m, span, length, ratio):
    d = b.bore_mm
    w = c.arm_width_mm
    t = c.arm_thickness_mm
    speed = c.motor_rpm / ratio
    torque = c.motor_nm * ratio * c.efficiency
    required = c.required_nm + c.tip_force_n * length / 1000
    radial = c.radial_load_n + c.tip_force_n
    shear = 16 * 1000 * required / (math.pi * d**3)
    bending = 32 * radial * span / (4 * math.pi * d**3)
    shaft_factor = m.yield_mpa / math.hypot(bending, math.sqrt(3) * shear)
    # Simplified net in-plane section at the through-hole.
    section = t * (w**3 - d**3) / 12
    arm_factor = m.yield_mpa * max(0.0, section) / (c.tip_force_n * length * w * 0.5)
    support_factor = 2 * b.radial_n / radial
    E = m.modulus_gpa * 1000
    bow = radial * span**3 / (48 * E * (math.pi * d**4 / 64))
    tip = c.tip_force_n * length**3 / (3 * E * max(1e-9, section))
    area = math.pi * d**2 / 4
    mass = m.density_kg_m3 * 1e-6 * (area * (span + b.width_mm - t) + (length + w / 2) * w * t)
    mismatch = abs(speed / c.target_rpm - 1)
    tests = {
        "speed": mismatch <= c.max_speed_error,
        "torque": torque >= required,
        "shaft": shaft_factor >= c.min_factor,
        "lever": arm_factor >= c.min_factor,
        "bearings": support_factor >= c.min_factor,
        "deflection": bow + tip <= c.max_deflection_mm,
        "reach": length >= max(c.min_reach_mm, w / 2),
        "envelope": d < w and span > b.width_mm + t and b.outside_mm > d,
    }
    return {
        "bearing": b.name,
        "stock": m.name,
        "span_mm": span,
        "length_mm": length,
        "reduction": ratio,
        "shaft_mm": d,
        "outer_mm": b.outside_mm,
        "width_mm": b.width_mm,
        "rpm": speed,
        "relative_speed_error": mismatch,
        "torque_nm": torque,
        "demand_nm": required,
        "shaft_factor": shaft_factor,
        "lever_factor": arm_factor,
        "bearing_factor": support_factor,
        "shaft_deflection_mm": bow,
        "tip_flex_mm": tip,
        "shaft_and_lever_g": mass,
        "failed": [k for k, v in tests.items() if not v],
    }


def assembly(root, c, row):
    import cadquery as cq

    r = row["shaft_mm"] / 2
    R = row["outer_mm"] / 2
    span = row["span_mm"]
    b = row["width_mm"]
    w = c.arm_width_mm
    t = c.arm_thickness_mm
    shaft = cq.Solid.makeCylinder(r, span + b, (0, 0, -(span + b) / 2))
    rings = [
        cq.Workplane("XY", origin=(0, 0, z - b / 2)).circle(R).circle(r).extrude(b).val()
        for z in [-span / 2, span / 2]
    ]
    lever = cq.Solid.makeBox(row["length_mm"] + w / 2, w, t, (-w / 2, -w / 2, -t / 2)).cut(shaft)
    parts = [shaft, *rings, lever]
    solid = cq.Compound.makeCompound(parts)
    dest = root / "drive.step"
    cq.exporters.export(solid, str(dest))
    check = cq.importers.importStep(str(dest)).val()
    if (
        not check.isValid()
        or len(check.Solids()) != 4
        or not math.isclose(check.Volume(), solid.Volume(), rel_tol=1e-6)
    ):
        raise ValueError("STEP round trip failed")
    if any(a.intersect(b).Volume() > 1e-6 for a, b in combinations(check.Solids(), 2)):
        raise ValueError("Overlapping drive components")
    return {
        "solids": 4,
        "bearing_face_clearance_mm": (span - b - t) / 2,
        "volume_mm3": check.Volume(),
    }


def search(cfg, root):
    from collections import Counter

    options = [cfg.bearings, cfg.stock, cfg.spans_mm, cfg.arm_lengths_mm, cfg.ratios]
    if math.prod(map(len, options)) > 50000:
        raise ValueError("Reduce to 50,000 mechanical alternatives")
    if any(len({r.name for r in opts}) != len(opts) for opts in options[:2]):
        raise ValueError("Use distinct stock and bearing names")
    rows = [design(cfg, *args) for args in product(*options)]
    rows.sort(key=lambda r: (len(r["failed"]), r["shaft_and_lever_g"], r["relative_speed_error"]))
    eligible = [r for r in rows if not r["failed"]]
    with (root / "designs.csv").open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        for r in rows:
            out.writerow(r | {"failed": " ".join(r["failed"])})
    save(root, "shortlist.json", eligible[:50])
    return {
        "screened": len(rows),
        "feasible": len(eligible),
        "selected": eligible[0] if eligible else None,
        "failed_checks": dict(Counter(e for r in rows for e in r["failed"])),
        "cad": assembly(root, cfg, eligible[0]) if eligible else None,
        "scope": "Static symmetric shaft, central in-plane lever force plus stated torque at one simultaneous motor operating point. Minimize shaft and lever mass then speed error. Bearing envelopes and nominal bores only. Excludes inertia, joint hardware, gears, fits, stress concentration, fatigue and bearing life.",
    }
