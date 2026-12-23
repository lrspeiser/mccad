"""Measure the exported STEP solids independently of the chat model and source feature names."""

import csv
import json
import math
import sys
from pathlib import Path

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface

from .brief_checks import (
    Contract,
    ExternalEvidence,
    Fixture,
    Mass,
    MaterialAssignment,
    OccurrenceGap,
    Region,
    Scope,
    Span,
    evidence,
    report,
)
from .engineering import EngineeringLimit, evaluate, metrics, screens
from .packages import save, sha

AXES = "xyz"
EPS = 1e-6


def overlap(shape, probe):
    common = shape.intersect(probe)
    if not common.isValid():
        raise ValueError("Unresolved STEP/probe intersection")
    return sum(abs(solid.Volume()) for solid in common.Solids())


def through_bores(shape, axis):
    """Find interior cylindrical faces and verify their bore is free through the STEP bounds."""
    axis_index = AXES.index(axis)
    normal = cq.Vector(*(int(i == axis_index) for i in range(3)))
    bounds = shape.BoundingBox()
    start = getattr(bounds, axis + "min")
    length = getattr(bounds, axis + "len")
    found = {}
    for face in shape.Faces():
        if face.geomType() != "CYLINDER":
            continue
        cylinder = BRepAdaptor_Surface(face.wrapped).Cylinder()
        direction = cylinder.Axis().Direction()
        if abs(abs(normal.dot(cq.Vector(direction.X(), direction.Y(), direction.Z()))) - 1) > EPS:
            continue
        center = cylinder.Location()
        coords = [center.X(), center.Y(), center.Z()]
        transverse = tuple(value for i, value in enumerate(coords) if i != axis_index)
        coords[axis_index] = start
        radius = cylinder.Radius()
        # A full inner cylindrical wall distinguishes a drilled hole from an outer round or fillet.
        wall_length = getattr(face.BoundingBox(), axis + "len")
        if face.Area() < 0.98 * math.tau * radius * wall_length:
            continue
        probe = cq.Solid.makeCylinder(radius * 0.999, length, cq.Vector(*coords), normal)
        if overlap(shape, probe) <= EPS:
            key = tuple(round(value, 5) for value in (*transverse, radius * 2))
            found[key] = key
    return list(found)


def wallplate_checks(solids, scope, props, locks, root):
    if not solids:
        return []
    shape = max(solids, key=lambda solid: solid.Volume())
    bounds = shape.BoundingBox()
    normal = min(AXES, key=lambda axis: getattr(bounds, axis + "len"))
    thickness = getattr(bounds, normal + "len")
    # For a uniform plate, its two largest end faces each sweep its full volume.
    # This distinguishes the original extrusion from thin but nonuniform geometry.
    caps = sorted(
        (face.Area() for face in shape.Faces() if face.geomType() == "PLANE"), reverse=True
    )[:2]
    planar = len(caps) == 2 and all(
        math.isclose(area * thickness, shape.Volume(), rel_tol=1e-6) for area in caps
    )
    bores = through_bores(shape, normal)
    rows = [
        evidence(
            "Integral clothes hanger",
            "failed" if planar else "unverified",
            f"Largest solid is a {thickness:.2f} mm flat plate with no out-of-plane hanger."
            if planar
            else "Check hook shape and continuous connection to the cover.",
        ),
        evidence(
            "Switch and mounting fit",
            "failed" if planar and len(bores) == 1 else "unverified",
            "STEP shows one through bore and no separate screw pattern or matched switch opening."
            if planar and len(bores) == 1
            else "Match the switch opening and fasteners to the actual device and box.",
        ),
        evidence(
            "Switch access and travel",
            "unverified",
            "Verify the full switch and finger clearance with the intended device and a hanging garment.",
        ),
        evidence(
            "Electrical enclosure fit",
            "unverified",
            "Verify box coverage, flush seating and suitability of the installed cover.",
        ),
    ]
    if scope.coat:
        rows.append(
            evidence(
                "Coat load and mounting capacity",
                "unverified",
                "Needs a defined load and evidence for the printed hook, screws and wall support.",
            )
        )
    if scope.pla:
        parts = {
            row["part"]
            for key, row in props["occurrences"].items()
            if key not in props.get("reference_roles", {})
        }
        grades = {locks.get(key, {}).get("material", {}).get("id") for key in parts}
        material_match = bool(parts) and grades == {"pla"}
        bom = root / "bom.csv"
        densities = set()
        if bom.is_file():
            with bom.open(newline="") as stream:
                densities = {float(row["density_kg_m3"]) for row in csv.DictReader(stream)}
        density_note = ", ".join(f"{value:g}" for value in sorted(densities))
        # Density can contradict the PLA target, but cannot establish a material grade.
        incompatible = bool(densities) and all(not 1000 <= value <= 1500 for value in densities)
        rows.append(
            evidence(
                "PLA material assignment",
                "passed"
                if material_match
                else ("failed" if grades - {None} or incompatible else "unverified"),
                "All CAD parts carry a PLA material assignment."
                if material_match
                else f"No matching PLA assignment. CAD density values: {density_note} kg/m³."
                if density_note
                else "No matching PLA material assignment was found on all CAD parts.",
            )
        )
    return rows


def measure(shape, check, props, locks, bores):
    if isinstance(check, ExternalEvidence):
        return evidence(check.label, "unverified", check.needed)
    if isinstance(check, MaterialAssignment):
        used = any(row["part"] == check.part for row in props["occurrences"].values())
        actual = locks.get(check.part, {}).get("material", {}).get("id")
        return evidence(
            check.label,
            "passed" if used and actual == check.material else "failed",
            f"{check.part}: {actual or 'no material assignment'}"
            if used
            else f"No occurrence of part {check.part} in the STEP build.",
        )
    bounds = props.get("bounds_mm", {})
    refs = props.get("reference_roles", {})
    if isinstance(check, Fixture):
        if check.occurrence not in refs or check.occurrence not in bounds:
            return evidence(
                check.label, "unverified", "Missing reference occurrence " + check.occurrence
            )
        value = bounds[check.occurrence][
            "xyz".index(check.axis) + (3 if check.side == "max" else 0)
        ]
        delta = value - check.mm()
        return evidence(
            check.label,
            "passed" if abs(delta) <= 0.001 + EPS else "failed",
            f"{check.nominal} = {check.mm():.10g} mm nominal · measured {value:.6f} mm · error {delta:+.6f} mm (model grid only) · {check.source}",
        )
    if isinstance(check, Span):
        i = "xyz".index(check.axis)
        rows = [b for key, b in bounds.items() if key not in refs]
        if check.datum and not check.pose:
            return evidence(
                check.label,
                "unverified",
                "Specify the applicable pose for this datum-based limit and label the preview's study_pose.",
            )
        if check.pose and check.pose != props.get("study_pose"):
            return evidence(check.label, "unverified", "Requires the named pose " + check.pose)
        if check.datum and (
            check.datum not in bounds
            or check.datum in refs
            or abs(bounds[check.datum][i] - min(b[i] for b in rows)) > 0.001
        ):
            return evidence(
                check.label, "unverified", "Missing or non-contact datum " + check.datum
            )
        value = (
            max(b[i + 3] for b in rows) - min(b[i] for b in rows)
            if rows
            else getattr(shape.BoundingBox(), check.axis + "len")
        )
        unit = "mm"
    elif isinstance(check, Mass):
        if not locks or any(
            row["part"] not in locks for key, row in props["occurrences"].items() if key not in refs
        ):
            return evidence(
                check.label, "unverified", "Mass requires a material assignment for every part."
            )
        value = props["mass_g"]
        unit = "g"
    elif isinstance(check, Region):
        probe = cq.Solid.makeBox(*check.size_mm, cq.Vector(*check.origin_mm))
        value = overlap(shape, probe) / probe.Volume()
        unit = "solid volume fraction"
    else:
        if check.axis not in bores:
            bores[check.axis] = through_bores(shape, check.axis)
        candidates = [
            diameter
            for *center, diameter in bores[check.axis]
            if math.dist(center, check.center_mm) <= check.position_tolerance_mm
        ]
        if not candidates:
            return evidence(
                check.label, "failed", "No matching through bore at the specified position."
            )
        value = min(
            candidates, key=lambda diameter: abs(diameter - (check.minimum + check.maximum) / 2)
        )
        unit = "mm diameter"
    lo, hi = check.minimum, check.maximum
    margins = ([value - lo] if lo is not None else []) + ([hi - value] if hi is not None else [])
    spec = (
        f"{lo:g}–{hi:g}" if None not in (lo, hi) else (f"≤ {hi:g}" if lo is None else f"≥ {lo:g}")
    )
    basis = "Target" if getattr(check, "basis", None) == "target" else "Required"
    source = getattr(check, "source", None)
    return evidence(
        check.label,
        "passed" if min(margins) >= -EPS else "failed",
        f"Measured {value:.8g} {unit}. {basis} {spec} {unit}. Margin {min(margins):+.6g} {unit}."
        + (" " + source if source else ""),
    )


def write_wireframe(root, shape):
    polylines = []
    for edge in shape.Edges():
        points, _ = edge.sample(2 if edge.geomType() == "LINE" else 25)
        row = [list(point.toTuple()) for point in points]
        if edge.IsClosed() and row and row[0] != row[-1]:
            row.append(row[0])
        if len(row) > 1:
            polylines.append(row)
        if len(polylines) >= 4000:
            break
    save(root, "wireframe.json", {"polylines_mm": polylines})


def run(root):
    plan = json.loads((root / "brief-check-plan.json").read_text())
    step = root / plan["step_name"]
    scope = Scope.model_validate(plan["scope"])
    contract = (
        Contract.model_validate_json(json.dumps(plan["contract"])) if plan["contract"] else None
    )
    props = json.loads((root / "properties.json").read_text())
    materials = root / "materials.json"
    locks = json.loads(materials.read_text())["parts"] if materials.is_file() else {}
    solids = cq.importers.importStep(str(step)).solids().vals()
    valid = bool(solids) and all(solid.isValid() for solid in solids)
    checks = [
        evidence(
            "STEP solid geometry",
            "passed" if valid else "failed",
            f"Reopened {len(solids)} solid(s) from the exported STEP."
            if valid
            else "The exported STEP lacks valid solid geometry.",
        )
    ]

    def read(name):
        file = root / name
        return json.loads(file.read_bytes()) if file.is_file() else {}

    values = metrics(read)
    if valid:
        # The contract concerns this STEP export. Generic parts have no vendor report.
        values.setdefault("step_verified_solids", (len(solids), step.name))
    engineering = screens(read, values)
    checks.extend(engineering)
    if not contract or not any(
        not isinstance(check, ExternalEvidence) for check in contract.checks
    ):
        checks.append(
            evidence(
                "Brief acceptance criteria",
                "unverified",
                "The brief still needs independently measurable acceptance criteria."
                if not engineering
                else "Calculated design screens do not close the remaining external requirements.",
            )
        )
    if valid:
        shape = cq.Compound.makeCompound(solids)
        if plan.get("wireframe"):
            try:
                write_wireframe(root, shape)
            except (ValueError, RuntimeError):
                pass
        bores = {}
        for check in contract.checks if contract else ():
            try:
                if isinstance(check, OccurrenceGap):
                    from .native_grid import measured_gaps

                    value = measured_gaps(root, [check])[0]
                    checks.append(
                        evidence(
                            check.label,
                            "passed" if check.minimum <= value <= check.maximum else "failed",
                            f"{check.first} to {check.second} gap {value:.5g} mm, expected {check.minimum:g} to {check.maximum:g} mm",
                        )
                    )
                elif isinstance(check, EngineeringLimit):
                    checks.append(evaluate(check, values))
                else:
                    checks.append(measure(shape, check, props, locks, bores))
            except (ValueError, RuntimeError, OSError, KeyError):
                checks.append(
                    evidence(check.label, "unverified", "The exact CAD measurement failed.")
                )
        if scope.wallplate_hook:
            checks.extend(wallplate_checks(solids, scope, props, locks, root))
    save(root, "brief-checks.json", report(checks, sha(step)))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
