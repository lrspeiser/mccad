"""Check static equilibrium and signed capacities for the intact and degraded joint."""

import json
import math
import sys
from pathlib import Path

import numpy as np

from .cad_reopen import reopen
from .fastener_loads import group
from .joint_check import ClampInterval, JointCase
from .joint_geometry import inspect
from .packages import save, sha

REFERENCES = {
    "eccentric_fastener_groups": "https://ntrs.nasa.gov/citations/19900009424",
    "threaded_joint_considerations": "https://standards.nasa.gov/node/254",
}


def distribute(anchors, load):
    if len(anchors) < 2 or len(set(map(tuple, anchors))) < 2:
        return {"status": "unrestrained_group"}
    applied = [component * load.factor for component in load.force_n]
    in_plane = group(anchors, load.at_mm[:2], applied[:2])
    if in_plane["status"] != "balanced":
        return in_plane
    fx, fy, fz = applied
    px, py, pz = load.at_mm
    cx, cy = in_plane["center_mm"]
    # Scale for a consistent least-squares rank test independent of drawing units.
    xy = np.asarray(anchors) - (cx, cy)
    scale = max(1, float(np.linalg.norm(xy, axis=1).max()))
    x, y = xy.T / scale
    matrix = np.vstack((np.ones(len(anchors)), y, -x))
    target = np.array([fz, ((py - cy) * fz - pz * fy) / scale, (pz * fx - (px - cx) * fz) / scale])
    axial = np.linalg.lstsq(matrix, target, rcond=1e-10)[0]
    residual = matrix @ axial - target
    tolerance = max(1e-6, float(np.linalg.norm(target)) * 1e-9)
    if np.linalg.norm(residual) > tolerance:
        status = "unrestrained_axial_moment"
    elif axial.min() < -tolerance:
        status = "compression_contact_required"
    else:
        status = "balanced"
    return {
        **in_plane,
        "status": status,
        "applied_n": applied,
        "applied_at_mm": list(load.at_mm),
        "precontact_axial_share_n": axial.tolist(),
        "normal_residual_n": float(residual[0]),
        "overturning_residual_nmm": (residual[1:] * scale).tolist(),
    }


def clamp_bounds(case):
    if not case.friction:
        return None
    clamp = case.friction.clamp
    if isinstance(clamp, ClampInterval):
        return clamp.minimum_n, clamp.maximum_n
    diameter = case.bolts.diameter_mm
    return (
        1000
        * clamp.minimum_nm
        * clamp.retained_min_fraction
        / (clamp.maximum_nut_factor * diameter),
        1000 * clamp.maximum_nm / (clamp.minimum_nut_factor * diameter),
    )


def mode(name, demand, capacity, units, *, required=True, occurrence=None):
    ratio = demand / capacity if capacity > 0 else 0.0 if demand == 0 else None
    return {
        "mode": name,
        "demand": demand,
        "capacity": capacity,
        "units": units,
        "utilization": ratio,
        "passed": demand <= capacity + 1e-9,
        "required": required,
        "occurrence": occurrence,
    }


def evaluate(case, fit):
    base = clamp_bounds(case)
    bolts = case.bolts
    inputs = {member.occurrence: member for member in (case.lower, case.upper)}
    scenarios = [("intact", set(), {})]
    if case.include_single_losses:
        scenarios.extend((f"loss_{site.id}", {site.id}, {}) for site in case.sites)
    scenarios.extend(
        (scenario.id, set(scenario.missing), scenario.clamp_fraction) for scenario in case.degraded
    )
    results = []
    summary = []
    worst = None
    for name, missing, fractions in scenarios:
        active = [site for site in fit["sites"] if site["id"] not in missing]
        for load in case.loads:
            reaction = (
                distribute([site["axis_mm"] for site in active], load)
                if fit["complete"]
                else {
                    "status": "unresolved_geometry",
                }
            )
            status = reaction["status"]
            rows = []
            if status == "balanced":
                for site, vector, axial in zip(
                    active, reaction["support_n"], reaction["precontact_axial_share_n"], strict=True
                ):
                    fraction = fractions.get(site["id"], 1)
                    lower, upper = (limit * fraction for limit in base) if base else (0, 0)
                    shear_n = math.hypot(*vector)
                    axial = max(0, axial)
                    bolt_tension = axial + upper
                    shear_cap = bolts.net_shear_area_mm2 * bolts.shear_allowable_mpa
                    tension_cap = bolts.tensile_area_mm2 * bolts.tensile_allowable_mpa
                    modes = [
                        mode("bolt_shear", shear_n, shear_cap, "N", occurrence=site["bolt"]),
                        mode(
                            "bolt_tension", bolt_tension, tension_cap, "N", occurrence=site["bolt"]
                        ),
                        mode(
                            "linear_shear_tension",
                            shear_n / shear_cap + bolt_tension / tension_cap,
                            1,
                            "ratio",
                            occurrence=site["bolt"],
                        ),
                    ]
                    for member in site["members"]:
                        key = member["occurrence"]
                        thickness = member["minimum_thickness_mm"]
                        cap = inputs[key].bearing_allowable_mpa * bolts.diameter_mm * thickness
                        modes.append(mode("member_bearing", shear_n, cap, "N", occurrence=key))
                    if bolts.threads:
                        modes.append(
                            mode(
                                "thread_system_tension",
                                bolt_tension,
                                bolts.threads.pullout_allowable_n,
                                "N",
                                occurrence=site["threads"]["nut"],
                            )
                        )
                    elif bolt_tension > 1e-8:
                        status = "retention_unverified"
                    if case.friction:
                        friction = case.friction
                        retained = max(0, lower - axial)
                        modes.extend(
                            [
                                mode(
                                    "joint_separation",
                                    axial,
                                    lower,
                                    "N",
                                    required=friction.require_no_slip,
                                    occurrence=site["bolt"],
                                ),
                                mode(
                                    "joint_slip",
                                    shear_n,
                                    retained * friction.minimum_coefficient,
                                    "N",
                                    required=friction.require_no_slip,
                                    occurrence=site["bolt"],
                                ),
                            ]
                        )
                    rows.append(
                        {
                            "site": site["id"],
                            "bolt": site["bolt"],
                            "reaction_in_plane_n": vector,
                            "external_tension_n": axial,
                            "bolt_tension_screen_n": bolt_tension,
                            "retained_clamp_interval_n": [lower, upper] if base else None,
                            "modes": modes,
                        }
                    )
                    for check in modes:
                        if not check["required"]:
                            continue
                        u = check["utilization"]
                        priority = math.inf if u is None else u
                        if worst is None or priority > (
                            math.inf if worst["utilization"] is None else worst["utilization"]
                        ):
                            worst = check | {
                                "site": site["id"],
                                "bolt": site["bolt"],
                                "load": load.id,
                                "scenario": name,
                            }
                if any(not m["passed"] and m["required"] for site in rows for m in site["modes"]):
                    status = "over_limit"
                elif status == "balanced":
                    status = "within_inputs"
            results.append(
                {
                    "load": load.id,
                    "scenario": name,
                    "missing": sorted(missing),
                    "clamp_fraction": fractions,
                    "status": status,
                    "balance": reaction,
                    "sites": rows,
                }
            )
            summary.append(
                {
                    "load": load.id,
                    "scenario": name,
                    "status": status,
                    "peak_shear_n": max(
                        (math.hypot(*site["reaction_in_plane_n"]) for site in rows), default=None
                    ),
                }
            )
    return worst, summary, results


def classify(fit, results):
    statuses = {case["status"] for case in results}
    if not fit["passed"]:
        status = "fit_failed"
    elif "over_limit" in statuses:
        status = "over_limit"
    elif statuses != {"within_inputs"}:
        status = "unresolved"
    else:
        status = "within_inputs"
    return status


def run(root):
    payload = json.loads((root / "joint-case.json").read_text())
    case = JointCase.model_validate_json(json.dumps(payload["inputs"]))
    _, geometry = reopen(root, payload["pin"]["kind"])
    fit = inspect(case, geometry)
    worst, summary, results = evaluate(case, fit)
    status = classify(fit, results)
    save(
        root,
        "joint-check.json",
        {
            "version": "joint-check.v1",
            "source": payload["pin"],
            "assembly_step_sha256": sha(root / "assembly.step"),
            "status": status,
            "fit": fit,
            "worst": worst,
            "case_summary": summary,
            "cases": results,
            "references": REFERENCES,
            "model": [
                "Equal elastic point supports with eccentric in-plane load and independent normal equilibrium",
                "Conservative sum of the tensile load share and maximum clamp for bolt tension",
                "Linear interaction screen using supplied allowable forces",
                "One interface slip check with no friction credit in bolt shear or bearing",
            ],
            "limits": [
                "Uniform flat members and full aligned cylindrical bores",
                "A negative normal share requires a contact or prying model",
                "Supplied ratings and torque or retained clamp ranges require substantiation",
                "Thread interval checks use a CAD envelope and declared thread data",
                "Fatigue, bending, thread fit, installation tests and physical qualification require additional evidence",
            ],
            "hardware_qualified": False,
        },
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
