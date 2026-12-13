"""Reduce paired panel solves into traceable limit checks and consequences by fault."""

import csv
import math

from .service import Connection

SCOPE = [
    "Linear thin plate with distributed weight and rigid payloads joined at mean bore displacements. Mounts transmit no local couple.",
    "Equivalent static accelerations include gravity. No transient amplification, local contact, thread, fatigue or vibration analysis.",
    "Where present the frame strips and their hardware are grouped with the rigid support. Their mass counts toward total weight but is excluded from the panel inertial loads.",
    "The connection release leaves its mass and bore in place. No progressive damage. External demand limits are supplied by the caller.",
    "Slip and separation are local screens. Material and joint data, connector capacity, physical loads and installation require confirmation.",
]


def assess(root, case, duty, result):
    t = case["parameters"]["thickness_mm"]
    material = duty.materials[case["sheet"]["material"]]
    axes = {a["id"]: a for a in case["axes"]}
    peaks = {}
    rows = []

    def record(metric, actual, limit=None, **ref):
        if not math.isfinite(actual):
            raise ArithmeticError("nonfinite service evidence")
        if metric not in peaks or actual > peaks[metric]["actual"]:
            peaks[metric] = {"metric": metric, "actual": float(actual), "limit": limit, **ref}

    record("system_mass_g", case["mass_g"], duty.max_total_mass_g)
    for key, change in result["mesh_change"].items():
        idx = change["case"]
        row = result["fine"]["cases"][idx]
        limit = 0.08 if key != "stress_mpa" else (0.15 if material.max_stress_mpa else None)
        record(
            "mesh_change_" + key,
            change["fraction"],
            limit,
            case=idx,
            load=row["load"],
            released=row["released"],
        )
    for mesh in ["coarse", "fine"]:
        for i, r in enumerate(result[mesh]["cases"]):
            ref = {"mesh": mesh, "case": i, "load": r["load"], "released": r["released"]}
            record("panel_bend_mm", r["bend_mm"], duty.max_panel_bend_mm, **ref)
            record("bend_over_thickness", r["bend_mm"] / t, 0.3, **ref)
            record("device_motion_mm", r["motion_mm"], duty.max_device_motion_mm, **ref)
            record("panel_stress_mpa", r["stress_mpa"], material.max_stress_mpa, **ref)
            for key, (x, y, z) in r["reactions_n"].items():
                group = axes[key]["group"]
                limit = duty.limits.get(group, Connection())
                shear = math.hypot(x, y)
                lift = max(0.0, -z)
                values = {"shear_n": (shear, limit.max_shear_n), "lift_n": (lift, limit.max_lift_n)}
                if limit.min_contact_diameter_mm:
                    values["bearing_mpa"] = (
                        shear / (limit.min_contact_diameter_mm * t),
                        limit.max_panel_bearing_mpa,
                    )
                if limit.min_clamp_n:
                    values["unclamp_fraction"] = (lift / limit.min_clamp_n, 1.0)
                    if limit.min_friction:
                        # Full lift consumes retained clamp before computing available friction.
                        values["slip_fraction"] = (
                            (lift + shear / limit.min_friction) / limit.min_clamp_n,
                            1.0,
                        )
                for mode, (actual, cap) in values.items():
                    record(f"{group}.{mode}", actual, cap, joint=key, **ref)
                rows.append(
                    {
                        **ref,
                        "joint": key,
                        "rx_n": x,
                        "ry_n": y,
                        "rz_n": z,
                        **{k: v[0] for k, v in values.items()},
                    }
                )
    with (root / "joint-loads.csv").open("w", newline="") as fp:
        w = csv.DictWriter(
            fp,
            fieldnames=[
                "mesh",
                "case",
                "load",
                "released",
                "joint",
                "rx_n",
                "ry_n",
                "rz_n",
                "shear_n",
                "lift_n",
                "bearing_mpa",
                "unclamp_fraction",
                "slip_fraction",
            ],
            lineterminator="\n",
        )
        w.writeheader()
        w.writerows(rows)
    checks = []
    untested = []
    for metric, row in peaks.items():
        if row["limit"] is None:
            untested.append(metric)
        else:
            row.update(
                passed=row["actual"] <= row["limit"], utilization=row["actual"] / row["limit"]
            )
            checks.append(row)
    for group in ["frame", *case["bodies"]]:
        for label in ("bearing_mpa", "unclamp_fraction", "slip_fraction"):
            if f"{group}.{label}" not in peaks:
                untested.append(f"{group}.{label}")
    checks.sort(key=lambda r: -r["utilization"])
    # Compare each loss with the intact joint at exactly the same external load.
    reference = {}
    faults = []
    for i, r in enumerate(result["fine"]["cases"]):
        shear = max(r["reactions_n"].items(), key=lambda item: math.hypot(*item[1][:2]))[0]
        lift = min(r["reactions_n"].items(), key=lambda item: item[1][2])[0]
        vals = {
            "bend_mm": r["bend_mm"],
            "motion_mm": r["motion_mm"],
            "stress_mpa": r["stress_mpa"],
            "shear_n": math.hypot(*r["reactions_n"][shear][:2]),
            "lift_n": max(0.0, -r["reactions_n"][lift][2]),
        }
        if r["released"] is None:
            reference[r["load"]] = vals
        base = reference[r["load"]]
        faults.append(
            {
                "case": i,
                "load": r["load"],
                "released": r["released"],
                **vals,
                "peak_shear_joint": shear,
                "peak_lift_joint": lift if vals["lift_n"] else None,
                **{"delta_" + k: v - base[k] for k, v in vals.items()},
            }
        )
    with (root / "failure-modes.csv").open("w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(faults[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(faults)
    return {
        "hardware_qualified": False,
        "source": case["source"],
        "stock": case["sheet"]["sku"],
        "mass_g": case["mass_g"],
        "supported_mass_g": case["supported_mass_g"],
        "host_g": case["host_g"],
        "cases_per_mesh": len(faults),
        "governing": checks[0],
        "checks": checks,
        "without_limit": untested,
        "estimates": {k: v for k, v in peaks.items() if v["limit"] is None},
        "largest_bend_increase": max(faults, key=lambda v: v["delta_bend_mm"])
        if duty.single_loss != "none"
        else None,
        "scope": SCOPE,
    }
