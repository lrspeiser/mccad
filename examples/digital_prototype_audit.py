"""Audit the cassette STEP, purchasing envelope quantities, and CAD mass properties."""

import argparse
import csv
import json
from pathlib import Path

import cadquery as cq
import ezdxf
import numpy as np
from ezdxf import bbox

from examples.qualification_mechanical import stock
from mccad.packages import save, sha
from mccad.solids import extents


def mass_properties(parts):
    masses = np.array([row["mass_kg"] for row in parts])
    centers = np.array([row["center_mm"] for row in parts])
    center = np.average(centers, axis=0, weights=masses)
    inertia = np.zeros((3, 3))
    for row in parts:
        delta = np.array(row["center_mm"]) - center
        inertia += np.array(row["inertia_at_part_cg_kg_mm2"])
        inertia += row["mass_kg"] * (delta @ delta * np.eye(3) - np.outer(delta, delta))
    return {
        "mass_kg": float(masses.sum()),
        "cg_mm": center.tolist(),
        "inertia_at_cg_kg_mm2": inertia.tolist(),
    }


def mass_row(name, body, density):
    scale = density / 1e6
    return {
        "id": name,
        "mass_kg": body.Volume() * scale,
        "center_mm": list(body.Center().toTuple()),
        "inertia_at_part_cg_kg_mm2": (np.array(cq.Shape.matrixOfInertia(body)) * scale).tolist(),
    }


def shape_key(body):
    return (body.Volume(), *body.Center().toTuple(), *extents(body))


def audit(root):
    with (root / "prototype-bom.csv").open(newline="") as stream:
        bom = list(csv.DictReader(stream))
    parts, models, properties, unresolved = {}, {}, [], []
    for row in bom:
        name = row["id"]
        path = root / f"{name}.step"
        imported = cq.importers.importStep(str(path)).val()
        if imported is None or not imported.isValid() or len(imported.Solids()) != 1:
            raise ValueError(f"invalid part STEP: {name}")
        if row["step_sha256"] != sha(path) or row["qty"] != "1" or name in parts:
            raise ValueError(f"BOM or STEP digest mismatch: {name}")
        body = imported.Solids()[0]
        span = np.array(extents(body)[3:]) - extents(body)[:3]
        expected = [float(row[key + "_mm"]) for key in ("length", "width", "height")]
        if not np.allclose(span, expected, atol=0.001, rtol=0):
            raise ValueError(f"dimension mismatch: {name}")
        models[name] = body
        parts[name] = shape_key(body)
        category, density = stock(name)
        if category != row["category"]:
            raise ValueError(f"material group mismatch: {name}")
        if density:
            properties.append(mass_row(name, body, density))
        else:
            unresolved.append(name)
    if {p.stem for p in root.glob("*.step")} != set(parts) | {"cassette"}:
        raise ValueError("STEP inventory differs from the BOM")
    assembly = cq.importers.importStep(str(root / "cassette.step")).val()
    full = assembly.Solids()
    if len(full) != len(parts) or any(not p.isValid() for p in full):
        raise ValueError("invalid assembly STEP or wrong instance count")
    remaining = [np.array(shape_key(p)) for p in full]
    for name, key in parts.items():
        index = next(
            (
                i
                for i, value in enumerate(remaining)
                if np.allclose(value, key, rtol=1e-8, atol=0.001)
            ),
            None,
        )
        if index is None:
            raise ValueError(f"unmatched assembly part: {name}")
        del remaining[index]
    if remaining:
        raise ValueError("extra assembly occurrence")
    profiles = {}
    for dxf in sorted(root.glob("*.dxf")):
        drawing = ezdxf.readfile(dxf)
        entities = drawing.modelspace()
        bounds = bbox.extents(entities, fast=True)
        cad = np.array(extents(models[dxf.stem]))
        xy = [bounds.extmin.x, bounds.extmin.y, bounds.extmax.x, bounds.extmax.y]
        if drawing.audit().has_errors or not np.allclose(cad[[0, 1, 3, 4]], xy, rtol=0, atol=0.01):
            raise ValueError(f"profile bounds differ from CAD: {dxf.name}")
        profiles[dxf.stem] = {"entities": len(entities), "xy_mm": xy, "sha256": sha(dxf)}
    hanger_width = extents(models["left-hanger"])[3] - extents(models["left-hanger"])[0]
    report = json.loads((root / "cassette-review.json").read_text())
    return {
        "source": report["source"],
        "stage": "digital prototype audit",
        "assembly_sha256": sha(root / "cassette.step"),
        "bom_sha256": sha(root / "prototype-bom.csv"),
        "solids_and_occurrences_reconciled": len(parts),
        "profiles": profiles,
        "known_cassette_subtotal": mass_properties(properties),
        "included_parts": properties,
        "unassigned_supplier_or_reference_parts": unresolved,
        "procurement_and_fabrication": {
            "drive_drum": "Turn 42 mm OD by 80 mm, with a 10 mm bore envelope. Fit class and retention are pending.",
            "shaft": "10 mm diameter and 113 mm length envelope. Retaining feature and tolerance are pending.",
            "carrier_plates": "6 mm plate, 19 mm drive bearing seat envelope, 22.8 mm idler slot and 4.5 mm hanger clearance holes.",
            "belt_nominal_path_mm": report["belt_length_mm"],
            "idler_total_adjustment_mm": 2 * report["selected"]["parameters"]["adjustment_mm"],
            "buy_dimensions": "4 bearings at 10 × 19 × 5 mm and 4 collars at 10 mm bore. Confirm supplier part fit with installed hardware.",
        },
        "hanger": {
            "nominal_width_mm": hanger_width,
            "thru_hole_mm": 4.5,
            "nominal_side_ligament_mm": (hanger_width - 4.5) / 2,
            "status": "review geometry, fastener stiffness, and the final chassis load path before release",
        },
        "scope": "CAD density assumptions with separate omitted masses. CG and inertia are about the included cassette stock only. The DXF check verifies loadability and envelope bounds.",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("packet", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    result = audit(args.packet)
    save(args.output.parent, args.output.name, result)
