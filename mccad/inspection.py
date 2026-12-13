"""Evaluate measured intervals against dimensions in an authenticated CAD package."""

import base64
import csv
import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import Field

from .packages import Artifact, artifact, save
from .study import digest
from .validation import Strict


class Reading(Strict):
    mm: float = Field(ge=-5000, le=5000)
    uncertainty_mm: float = Field(
        ge=0, le=100, description="Absolute bound about this reading, not a standard deviation"
    )


class Inspect(Strict):
    handle: str = Field(pattern=r"^[0-9a-f]{32}[.][0-9a-f]{64}$")
    basis: Literal["simulated", "physical"]
    sample: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    readings: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")], Reading] = Field(
        max_length=256
    )


def interval(terms, values):
    mid = math.fsum(k * values[name].mm for name, k in terms.items())
    radius = math.fsum(abs(k) * values[name].uncertainty_mm for name, k in terms.items())
    return mid - radius, mid + radius


def evaluate(plan, readings):
    """Bounds for independent errors. Correlated errors can widen the result."""
    if plan.get("version") != "inspection.v1":
        raise ValueError("unsupported inspection plan")
    keys = set(plan["dimensions"])
    if set(readings) - keys:
        raise ValueError("unknown measurement ID")
    missing = sorted(keys - set(readings))
    rows = []
    for rule in plan["rules"]:
        axes = rule["components"]
        if any(name not in readings for axis in axes for name in axis["terms"]):
            continue
        bounds = []
        for a in axes:
            lo, hi = interval(a["terms"], readings)
            bounds.append((lo + a["offset_mm"], hi + a["offset_mm"]))
        if rule["kind"] == "radial":
            lo = math.hypot(*(max(0, a, -b) for a, b in bounds))
            hi = math.hypot(*(max(abs(a), abs(b)) for a, b in bounds))
        else:
            [(lo, hi)] = bounds
        low = rule["min_mm"]
        high = rule["max_mm"]
        if hi < low - 1e-9 or lo > high + 1e-9:
            status = "outside_limits"
        elif lo >= low - 1e-9 and hi <= high + 1e-9:
            status = "within_limits"
        else:
            status = "uncertain"
        rows.append(
            {
                "name": rule["name"],
                "min_mm": low,
                "max_mm": high,
                "observed_mm": [lo, hi],
                "status": status,
            }
        )
    states = {r["status"] for r in rows}
    status = (
        "outside_limits"
        if "outside_limits" in states
        else "incomplete"
        if missing
        else "uncertain"
        if "uncertain" in states
        else "within_limits"
    )
    return {
        "status": status,
        "missing": missing,
        "evaluated": len(rows),
        "total": len(plan["rules"]),
        "results": rows,
        "hardware_qualified": False,
    }


def inspect(request: Inspect):
    data = artifact(Artifact(handle=request.handle, name="inspection.json", limit=65536))
    if data["next_offset"] is not None:
        raise ValueError("inspection plan too large")
    raw = base64.b64decode(data["base64"])
    if hashlib.sha256(raw).hexdigest() != data["sha256"]:
        raise ValueError("inspection changed during read")
    plan = json.loads(raw)
    return evaluate(plan, request.readings) | {
        "basis": request.basis,
        "sample": request.sample,
        "plan_sha256": data["sha256"],
        "assembly_sha256": plan["assembly_sha256"],
        "readings_sha256": digest(request.model_dump()["readings"]),
        "scope": plan["scope"],
    }


def make_plan(root, spec, p, rivet, step_sha):
    dims = {}
    rules = []

    def component(terms, offset=0):
        return {"terms": terms, "offset_mm": offset}

    def add(name, fields, lo, hi):
        rules.append(
            {
                "name": name,
                "kind": "linear" if len(fields) == 1 else "radial",
                "components": fields,
                "min_mm": lo,
                "max_mm": hi,
            }
        )

    def dimension(name, value, tolerance=None):
        dims[name] = value
        if tolerance is not None:
            add(
                name,
                [component({name: 1})],
                round(value - tolerance, 8),
                round(value + tolerance, 8),
            )

    bounds = rivet.record()["grip_mm"]
    for i, (x, y) in enumerate(p["holes_mm"]):
        for layer, t in (("upper", spec.upper_mm), ("lower", p["lower_mm"])):
            tag = f"{layer}_{i}"
            dimension(tag + "_t", t, spec.sheet_tolerance_mm)
            dimension(tag + "_d", rivet.drill_mm, spec.hole_tolerance_mm)
            dimension(tag + "_x", x)
            dimension(tag + "_y", y)
        add(
            f"position_{i}",
            [component({f"upper_{i}_x": 1}, -x), component({f"upper_{i}_y": 1}, -y)],
            0,
            spec.position_tolerance_mm,
        )
        add(
            f"registration_{i}",
            [component({f"upper_{i}_" + v: 1, f"lower_{i}_" + v: -1}) for v in "xy"],
            0,
            spec.mismatch_mm,
        )
        add(f"stack_{i}", [component({f"upper_{i}_t": 1, f"lower_{i}_t": 1})], *bounds)
    plan = {
        "version": "inspection.v1",
        "assembly_sha256": step_sha,
        "dimensions": dims,
        "rules": rules,
        "scope": "All dimensions in mm. Measure both layers in one clamped assembly frame from the lower-left corner of the upper blank. Indices match drill.csv. t is local thickness and d is bore diameter. Independent bounded reading errors. Sample identity and physical origin are caller assertions. No material, strength or release certification.",
    }
    save(root, "inspection.json", plan)
    with (root / "inspection.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "nominal_mm", "reading_mm", "absolute_uncertainty_mm"])
        w.writerows([name, value, "", ""] for name, value in dims.items())
