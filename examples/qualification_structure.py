"""Screen documented geometry in its datum and report unresolved structural inputs."""

import argparse
import json
from pathlib import Path

import cadquery as cq
import numpy as np

from mccad.mixtape import BALL, world
from mccad.packages import save
from mccad.solids import extents

TURRET_BEARING = "1.5.53:0"
WHEELS = ["1.7.96.12:0", "1.7.106.14:0", "1.7.113.6:0", "1.7.115.2:0"]


def bounds_distance(a, b):
    gap = np.maximum(np.array(a[:3]) - b[3:], np.array(b[:3]) - a[3:])
    return float(np.linalg.norm(np.maximum(gap, 0)))


def sweep(tree, cache, chosen, flow):
    by_id = {row["id"]: row for row in tree["instances"]}
    bearing = by_id[TURRET_BEARING]["bounds"]
    pivot = cq.Vector(*[(bearing[i] + bearing[i + 3]) / 2 for i in range(3)])
    rows = [row for row in tree["instances"] if row["id"].startswith("1.6.")]
    grouped = cq.Compound.makeCompound([world(cache, row) for row in rows])
    body = [
        cq.importers.importStep(str(chosen / f"part-{key}.step")).val()
        for key in [
            "floor",
            "cheek-left",
            "cheek-right",
            "rear",
            "gate",
            "bridge",
            "web-left",
            "web-right",
        ]
    ]
    for key in ("rear-seat", "front-seat"):
        ball = cq.Solid.makeSphere(
            BALL / 2, cq.Vector(*flow["paths"][key]["start"]), angleDegrees1=-90
        )
        body.append(ball)
    env = list(extents(cq.Compound.makeCompound(body)))
    poses = []
    for angle in range(-105, 106, 5):
        shape = grouped.rotate(pivot, pivot + cq.Vector(0, 0, 1), angle)
        # Disjoint AABBs certify clearance. Overlap requires further contact checks.
        gap = bounds_distance(extents(shape), env)
        poses.append(
            {
                "angle_deg": angle,
                "assembly_box_gap_mm": gap,
                "result": "disjoint" if gap > 0 else "needs_exact_contact",
            }
        )
    ground = min(by_id[id]["bounds"][2] for id in WHEELS)
    tops = [
        flow["paths"][key]["start"][2] + BALL / 2 - ground for key in ("rear-seat", "front-seat")
    ]
    return {
        "source": tree["source"],
        "pivot_mm": pivot.toTuple(),
        "bearing": TURRET_BEARING,
        "wheel_ground_datums_mm": {id: by_id[id]["bounds"][2] for id in WHEELS},
        "assumed_ground_plane_z_mm": ground,
        "highest_ball_above_ground_mm": max(tops),
        "axis": [0, 0, 1],
        "pitch_poses": "Cad source installed hood position",
        "coverage": poses,
        "minimum_separation_lower_bound_mm": min(row["assembly_box_gap_mm"] for row in poses),
        "limits": [
            "Centered 210-degree span based on Team 971 report. Actual stop-to-zero indexing requires hardware measurement.",
            "Bounds check uses the installed hood pitch and fixed chassis. Ground plane assumes nominal undeformed CAD wheel geometry.",
            "Intake, hopper, gate stops and field fit require measured axes and timing. No motion release.",
        ],
    }


def stack(flow):
    nominal = flow["paths"]["cross-feed"]["rigid_excluding_belt"]["margin_mm"]
    assumed = {
        "ball_radius_mm": 0.75,
        "fabrication_stack_mm": 0.50,
        "bearing_play_mm": 0.15,
        "belt_wander_mm": 0.55,
        "support_deflection_mm": 0.35,
    }
    sum_error = sum(assumed.values())
    return {
        "nominal_mm": nominal,
        "assumed_allowances_mm": assumed,
        "worst_case_mm": nominal - sum_error,
        "screen": "redesign" if nominal < sum_error else "meets_assumed_stack",
        "limits": "Early deterministic worst-case screen. Replace every assumed allowance with a measured or sourced tolerance.",
    }


def plate_screen(cassette, combined_payload_kg=0.65):
    plate_width_mm, plate_thickness_mm = 55, 6
    span_mm = cassette["selected"]["parameters"]["idler_x"] + 278
    elastic_modulus_n_mm2 = 69000
    area = plate_width_mm * plate_thickness_mm
    inertia = plate_width_mm * plate_thickness_mm**3 / 12
    loads = []
    for acceleration_g in (1, 3, 6):
        force = combined_payload_kg * acceleration_g * 9.80665
        stress = (force * span_mm / 4) * (plate_thickness_mm / 2) / inertia
        displacement = force * span_mm**3 / (48 * elastic_modulus_n_mm2 * inertia)
        loads.append(
            {
                "acceleration_g": acceleration_g,
                "payload_force_n": force,
                "midspan_deflection_mm": displacement,
                "bend_stress_mpa": stress,
                "two_m4_fastener_shear_stress_mpa_nominal_shanks": force / (2 * np.pi * 2**2),
                "plate_bearing_stress_mpa_per_fastener": force / (2 * 4 * plate_thickness_mm),
            }
        )
    return {
        "provenance": "analytical_screen",
        "stock_mass_estimate_kg": cassette["stock_mass_estimate_kg"],
        "unknown_buy_mass_count": cassette["unknown_buy_mass_count"],
        "sections": {"span_mm": span_mm, "area_mm2": area, "bending_inertia_mm4": inertia},
        "loads": loads,
        "mounting": {
            "load_transfer": [
                "bolted cassette plates",
                "two hangers",
                "existing tray bridge",
                "chassis mounting survey",
            ],
            "unresolved": [
                "final hanger joints and grip",
                "window return retention",
                "torsional restraint",
                "pullout limit",
                "fatigue spectrum",
                "measured mass and centers of both robots",
            ],
        },
        "limits": "Assumed simply-supported strip and center load. No fastener preload, prying, edge tear-out, deflection from full robot impact, or fatigue qualification.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("chosen", type=Path)
    parser.add_argument("cassette", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tree = json.loads((args.cache / "tree.json").read_text())
    flow = json.loads((args.chosen / "flow.json").read_text())
    cassette = json.loads((args.cassette / "cassette-review.json").read_text())
    args.output.mkdir(parents=True, exist_ok=True)
    save(args.output, "mixtape-turret-sweep.json", sweep(tree, args.cache, args.chosen, flow))
    save(args.output, "mixtape-tolerance-screen.json", stack(flow))
    save(args.output, "mixtape-structural-screen.json", plate_screen(cassette))
