"""Numerical evidence from a single built model, distinct from physical qualification."""

from typing import Literal

from pydantic import Field

from .validation import Strict

Metric = Literal[
    "sag_mm",
    "bend_mpa",
    "nominal_shank_shear_mpa",
    "single_wall_bearing_mpa",
    "module_clashes",
    "battery_height_mm",
    "motor_floor_mm",
    "sweep_clearance_mm",
    "modeled_mass_g",
    "brace_sag_mm",
    "radio_post_mm",
    "breaker_post_mm",
    "step_verified_solids",
    "mount_axes",
    "dxf_readback",
]


class EngineeringLimit(Strict):
    kind: Literal["engineering"]
    label: str = Field(min_length=1, max_length=160)
    metric: Metric
    operator: Literal["<=", ">=", "=="]
    limit: float


def assessment(metric, value, operator, limit, source):
    ok = {"<=": value <= limit, ">=": value >= limit, "==": abs(value - limit) < 1e-6}[operator]
    return {
        "metric": metric,
        "actual": value,
        "operator": operator,
        "limit": limit,
        "passed": bool(ok),
        "source": source,
    }


def metrics(read):
    values = {}
    for name, keys in [
        (
            "loads.json",
            ("sag_mm", "bend_mpa", "nominal_shank_shear_mpa", "single_wall_bearing_mpa"),
        ),
        ("drawing-check.json", ("brace_sag_mm", "mount_axes", "dxf_readback")),
        ("vendor-fit.json", ("sweep_clearance_mm", "step_verified_solids")),
    ]:
        data = read(name)
        values.update({k: (data[k], name) for k in keys if k in data})
        if name == "vendor-fit.json" and data.get("step_verified_solids"):
            values["module_clashes"] = (len(data["unexpected"]), name)
            for k in ("battery_height_mm", "motor_floor_mm", "radio_post_mm", "breaker_post_mm"):
                if k in data.get("ground", {}):
                    values[k] = (data["ground"][k], name)
    props = read("properties.json")
    if "mass_g" in props:
        values["modeled_mass_g"] = (props["mass_g"], "properties.json")
    return values


def evaluate(check, values):
    if check.metric not in values:
        return {
            "label": check.label,
            "status": "unverified",
            "detail": f"No {check.metric} measurement for this result.",
        }
    value, source = values[check.metric]
    return as_check(
        check.label, assessment(check.metric, value, check.operator, check.limit, source)
    )


def as_check(label, row):
    return {
        "label": label,
        "status": "passed" if row["passed"] else "failed",
        "detail": f"{row['actual']:.6g} {row['operator']} {row['limit']:.6g} · {row['metric']} · {row['source']}",
    }


def screens(read, values):
    brief = read("source.json").get("swerve")
    if not brief:
        return []
    thresholds = [
        ("sag_mm", "Rail sag (mm)", "max_sag_mm"),
        ("bend_mpa", "Rail bending (MPa)", "max_bend_mpa"),
        ("nominal_shank_shear_mpa", "Shank shear (MPa)", "max_shank_shear_mpa"),
        ("single_wall_bearing_mpa", "Wall bearing (MPa)", "max_single_wall_bearing_mpa"),
        ("modeled_mass_g", "Modeled mass excluding modules (g)", "max_mass_g"),
        ("brace_sag_mm", "Battery support sag (mm)", 1),
        ("module_clashes", "Unexpected module overlaps", 0),
        ("sweep_clearance_mm", "Steering envelope (mm)", 0.001),
    ]
    checks = []
    for metric, title, key in thresholds:
        if metric not in values:
            continue
        limit = brief.get(key) if isinstance(key, str) else key
        if limit is None:
            continue
        value, source = values[metric]
        row = assessment(
            metric, value, ">=" if metric == "sweep_clearance_mm" else "<=", limit, source
        )
        checks.append(as_check(title, row))
    return checks
