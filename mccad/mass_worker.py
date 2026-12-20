"""Measure checked, placed STEP solids and diagnose uncertain or overweight assemblies."""

import json
import sys
from pathlib import Path

from .mass_math import assembly_moments, solid_moments
from .packages import save
from .solids import extents

EMPTY_MOMENTS = dict.fromkeys(("mass_g", "weight_n", "center_mm", "inertia_g_mm2"))


def measure(shapes, definitions, densities, locks, limit, local):
    rows = []
    for occurrence, shape in shapes.items():
        part = definitions[occurrence]
        lock = locks.get(part)
        reference = lock["material"] if lock else None
        density = reference["density_kg_m3"] if reference else densities.get(part)
        issues = []
        solid = bool(shape.Solids()) and shape.isValid() and shape.Volume() > 0
        volume = shape.Volume() if solid else None
        if not solid:
            issues.append("unsupported_geometry")
        if density is None:
            issues.append("density_missing")
        elif not reference:
            issues.append("density_from_model")
        elif reference["basis"] == "user_estimate":
            issues.append("density_estimated")
        if lock and lock["stock"]:
            box = extents(local.get(part, local.get(occurrence)))
            if min(box[i + 3] - box[i] for i in range(3)) > lock["stock"]["thickness_mm"] + 1e-6:
                issues.append("stock_thickness_review")
        elif lock and lock["process"] in ("machining", "sheet_cutting", "forming"):
            issues.append("stock_uncharacterized")
        tolerance = reference["density_tolerance_pct"] if reference else None
        moments = solid_moments(shape, density) if solid and density is not None else EMPTY_MOMENTS
        rows.append(
            {
                "id": occurrence,
                "part": part,
                "material": reference,
                "stock": lock["stock"] if lock else None,
                "finish": lock["finish"] if lock else None,
                "density_kg_m3": density,
                "density_tolerance_pct": tolerance,
                "volume_mm3": volume,
                "issues": issues,
                **{key: moments[key] for key in ("mass_g", "center_mm", "inertia_g_mm2")},
            }
        )
    known = [row for row in rows if row["mass_g"] is not None]
    subtotal = sum(row["mass_g"] for row in known)
    complete = bool(rows) and len(rows) == len(known)
    complete_bounds = complete and all(row["density_tolerance_pct"] is not None for row in known)
    allowance = sum(row["mass_g"] * (row["density_tolerance_pct"] or 0) / 100 for row in known)
    bounds = [subtotal - allowance, subtotal + allowance] if complete_bounds else None
    if limit is None:
        status = "measured" if complete else "incomplete"
    elif bounds and bounds[0] <= limit < bounds[1]:
        status = "uncertain"
    elif (bounds[0] if bounds else subtotal) > limit:
        status = "over_limit"
    elif not complete:
        status = "incomplete"
    else:
        status = "within_limit"
    return {
        "status": status,
        "max_mass_g": limit,
        "known_mass_g": subtotal,
        "mass_range_g": bounds,
        "missing_mass_count": len(rows) - len(known),
        "issue_count": sum(len(row["issues"]) for row in rows),
        "unplaced_material_parts": sorted(set(locks) - set(definitions.values())),
        **(assembly_moments(known) if complete else EMPTY_MOMENTS),
        "occurrences": rows,
    }


def analyze(root):
    from .cad_reopen import reopen

    inputs = json.loads((root / "mass-input.json").read_text())
    source, plan = inputs["source"], inputs["materials"]
    local, shapes = reopen(root, source["kind"])
    if source["kind"] == "native":
        model = json.loads((root / "plan.json").read_text())["model"]
        definitions = {
            key: occ["part"]
            for key, occ in model["occurrences"].items()
            if occ.get("role", "product") == "product"
        }
        shapes = {key: shapes[key] for key in definitions}
        densities = {key: part["density_kg_m3"] for key, part in model["parts"].items()}
    else:
        tree = json.loads((root / "edit-tree.json").read_text())
        definitions = {row["id"]: row["ref"] for row in tree["instances"]}
        densities = {}
    if source["kind"] == "exchange" and set(plan["parts"]) - set(definitions.values()):
        raise ValueError("Material assignment references an unknown part definition")
    report = measure(shapes, definitions, densities, plan["parts"], plan["max_mass_g"], local)
    save(
        root,
        "mass.json",
        report | {"version": "mass.v1", "source": source, "step_sha256": inputs["step_sha256"]},
    )


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
