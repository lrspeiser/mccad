"""Isolated OCCT / VTK worker for single-axis swaps and their terrain and feed envelope."""

import json
import sys
from pathlib import Path

import numpy as np

from .articulation import MotionConfig
from .assembly_assets import glb
from .fleet_worker import verify_positions
from .intake_mount import mounts
from .intake_sweep import MechanismCAD
from .intake_transfer import diagnose
from .packages import save, sha
from .robot_field import route
from .robot_fleet import FleetStudy, align, field_input, simulate_final
from .robot_systems import bounds


def display(cad, root, frame, fmt):
    for key in cad.arm:
        cad.relocate(cad.parts[key], cad.transforms[frame])
    if fmt in ("both", "glb"):
        glb(
            None,
            {"instances": cad.rows, "definitions": cad.defs},
            root / "assembly.glb",
            libraries=cad.libraries,
        )
    result = {
        "candidate": cad.cfg.candidate,
        "frame": frame,
        "angle_deg": float(cad.angles[frame]),
        "occurrences": len(cad.rows),
        "unmeshed": sum(not cad.defs[p["ref"]]["triangles"] for p in cad.rows),
        "invalid": sum(not cad.defs[p["ref"]]["valid"] for p in cad.rows),
    }
    if fmt in ("step", "both"):
        from .step_instances import write_instances

        path = root / "assembly.step"
        for p in cad.rows:
            if p["ref"] not in cad.shapes:
                cad.native(p["ref"])
        write_instances(path, cad.rows, cad.defs, cad.shapes, cad.groups, profile="ap242")
        result.update(**verify_positions(path, cad.rows), step_sha256=sha(path))
    save(
        root,
        "placements.json",
        {"instances": cad.rows, "groups": cad.groups, "definitions": cad.defs},
    )
    save(
        root,
        "provenance.json",
        {"title": f"{cad.cfg.candidate} · {cad.angles[frame]:.1f}° · Motion review"},
    )
    return result


def rerun(root, cad, host, donor, study, report):
    # Keep the same field, drive and mass assumptions. Recompute footprint from deployed CAD.
    h = host | {"host_box": bounds([cad.parts[k] for k in cad.frame])}
    r = cad.row
    offset = np.tile([r["shift_mm"], 0, r["lift_mm"]], 2)
    placed = [cad.parts[k] for k in cad.fixed + list(cad.extra)] + [
        {"bounds": b} for b in cad.positions[-1]
    ]
    box = bounds(placed)
    pickup = cad.positions[-1, cad.arm.index("transfer-" + cad.cfg.hinge.lower)]
    d = donor | {"module_box": box - offset, "pickup": pickup - offset}
    temp = {
        "id": "drive",
        "failures": [],
        "shift_mm": r["shift_mm"],
        "lift_mm": r["lift_mm"],
        "beam": {"rail_mass_kg": report["mount_mass_kg"]},
    }
    test = field_input(study, h, d, temp)
    if test is None:
        raise ValueError("Unstable deployed mass or impossible drive footprint")
    if not test.pickup_enabled:
        report["blockers"].append("pickup height")
    if study.mission.max_width_mm and test.half_width_m * 2000 > study.mission.max_width_mm:
        report["blockers"].append("width")
    if test.front_m * 1000 > study.max_front_mm:
        report["blockers"].append("extension")
    if study.mission.max_mass_kg and test.mass_kg > study.mission.max_mass_kg:
        report["blockers"].append("mass")
    report["mass_kg"] = test.mass_kg
    report["pickup_x_mm"] = test.pickup_x_m * 1000
    report["width_mm"] = test.half_width_m * 2000
    report["front_mm"] = test.front_m * 1000
    temp.pop("beam")
    # Preserve mass on the independent drive run without reusing the old beam test.
    clone = donor["spec"].model_copy(
        update={"module_kg": donor["spec"].module_kg + report["mount_mass_kg"]}
    )
    simulate_final(root, study, h, d | {"spec": clone}, temp)
    for suffix in ["-field.json", "-alternate.json"]:
        (root / ("drive" + suffix)).unlink(missing_ok=True)
    report["drive"] = temp.get("drive_check")
    report["blockers"].extend(temp["failures"])
    for label, retarget, enabled in [
        ("fixed", False, not report["blockers"]),
        ("adjusted", True, not report["blockers"]),
        ("conditional", True, True),
    ]:
        plan = test.routine.model_copy(update={"retarget_pickups": retarget})
        case = test.model_copy(update={"routine": plan, "pickup_enabled": enabled})
        result = route(case)
        if not enabled:
            for e in result["events"]:
                if e["status"] == "pickup height":
                    e["status"] = "mechanism review required"
            for f in result["frames"]:
                if f["phase"] == "pickup height":
                    f["phase"] = "mechanism review required"
        save(root, label + ".json", result)
        report[label] = {
            k: result[k] for k in ["state", "time_s", "scored", "collected", "coral_points"]
        }


def summary(cad, contacts, interfaces, flow):
    c = cad.cfg
    r = flow["rollers"]
    blockers = []
    advice = []
    risk = [e for e in contacts if e["zone"] != "joint" or len(e["frames"]) < len(cad.angles)]
    if cad.skipped:
        blockers.append("missing contact geometry")
    if any(
        e["intersection_mm3"] is None or e["intersection_mm3"] > 0.01 for e in flow["source_pairs"]
    ):
        blockers.append("source geometry")
        advice.append(
            "Resolve coincident source occurrences before calculating component mass or treating this assembly as constructed."
        )
    if risk:
        blockers.append("motion contacts")
        advice.append(
            "Review the named contact pairs and sequence stow and receiver motion before changing hard stops."
        )
    if any(m["static_intersections"] for m in interfaces):
        blockers.append("mount overlap or unresolved intersection")
    if cad.row["host"] != cad.row["donor"] and len(interfaces) != 2:
        blockers.append("mount pair missing")
    if float(cad.positions[:, :, 2].min()) < c.min_floor_mm:
        blockers.append("floor")
    if not r["touch_window"]:
        blockers.append("upper roller reach or floor margin")
    if r["core_gap_mm"] < c.od_mm:
        blockers.append("core spacing")
        advice.append(
            f"Test an extra {c.od_mm - r['core_gap_mm'] + 2:.1f} mm between roller axes for 2 mm nominal rigid clearance or model a moving axis."
        )
    if r["required_flex_mm"] > c.max_flex_mm:
        blockers.append("wheel deflection assumption exceeded")
        advice.append(
            f"Test {r['required_flex_mm'] - c.max_flex_mm:.1f} mm of upper axle relief after contact. Keep initial reach and check belt travel."
        )
    if flow["transfer_span_mm"] > c.max_free_span_mm:
        blockers.append("handoff span")
        advice.append(
            f"Move the receiver or support the {flow['transfer_span_mm']:.0f} mm guide-to-receiver interval. Recheck alignment."
        )
    if all(any(t["kind"] != "flex" for t in trial["contacts"]) for trial in flow["trials"]):
        blockers.append("unresolved passage contact")
        advice.append(
            "Inspect first rigid contacts for both pipe orientations. Test with roller motion and compliance before inferring a jam."
        )
    if flow["rocker"]:
        states = flow["rocker"]["samples"]
        trials = [
            s
            for s in states
            if s["required_flex_mm"] <= c.max_flex_mm
            and not set(s["contacts"]) - set(states[0]["contacts"])
        ]
        if trials:
            t = min(trials, key=lambda s: abs(s["angle_deg"]))
            advice.append(
                f"Test {t['angle_deg']:g} degrees of spring-loaded travel after capture. Predicted remaining profile overlap {t['required_flex_mm']:.1f} mm. Verify the roller returns before pickup."
            )
    eligible = [v["angle_deg"] for v in flow["sensitivity"] if v["touch_window"]]
    if eligible:
        best = min(eligible, key=lambda a: abs(a - np.median(eligible)))
        advice.append(
            f"Bench-test the middle of the geometric reach window ({best:g} degrees relative to STEP), subject to interference and stop checks."
        )
    else:
        advice.append(
            "No sampled stop satisfies the floor and reach margins. Reposition the roller and repeat the sweep."
        )
    return {
        "candidate": c.candidate,
        "stop_deg": c.hinge.deploy_deg,
        "mount_mass_kg": sum(m["mass_kg"] for m in interfaces),
        "mounts": len(interfaces),
        "axis_xz_mm": cad.axis.tolist(),
        "moving": len(cad.arm),
        "sample_count": len(cad.angles),
        "contact_pairs": len(risk),
        "confirmed_intersections": sum((e.get("intersection_mm3") or 0) > 0.01 for e in risk),
        "floor_mm": r["floor_mm"],
        "core_gap_mm": r["core_gap_mm"],
        "required_flex_mm": r["required_flex_mm"],
        "upper_engagement_mm": r["upper_engagement_mm"],
        "span_mm": flow["transfer_span_mm"],
        "reach_window_samples_deg": eligible,
        "blockers": blockers,
        "recommendations": advice,
    }


def run(root):
    cfg = json.loads((root / "config.json").read_text())
    cfg.pop("study_run")
    c = MotionConfig.model_validate(cfg)
    study = FleetStudy.model_validate_json((root / "inputs.json").read_bytes())
    row = json.loads((root / "candidate.json").read_bytes())
    items = {r.id: align(r) for r in study.robots if r.id in (row["host"], row["donor"])}
    host, donor = items[row["host"]], items[row["donor"]]
    cad = MechanismCAD(host, donor, row, c)
    interfaces = mounts(cad, root)
    save(root, "mounts.json", interfaces)
    pose = root / "pose.json"
    frame = len(cad.angles) - 1
    if pose.exists():
        request = json.loads(pose.read_bytes())
        frame = request["frame"]
    else:
        contacts = (
            cad.sweep(cad.frame, "host")
            + cad.sweep(cad.fixed, "joint")
            + cad.sweep(list(cad.extra), "mount")
        )
    if frame == len(cad.angles) - 1:
        for k, m in cad.arrivals.items():
            cad.relocate(cad.parts[k], m)
        cad.surface.cache_clear()
    if pose.exists():
        if request["rocker_sample"] is not None:
            from .intake_sweep import rotation

            deg = sorted(set(c.hinge.rocker.angles_deg + [0.0]))[request["rocker_sample"]]
            for k in cad.rocker:
                cad.relocate(cad.parts[k], rotation(deg, cad.pin))
        report = display(cad, root, frame, request["format"])
        if request["rocker_sample"] is not None:
            report["rocker_deg"] = deg
    else:
        contacts.extend(cad.sweep(list(cad.arrivals), "receiver", last_only=True))
        frames = [
            {
                "angle_deg": float(a),
                "matrix": cad.transforms[i].tolist(),
                "minimum_z_mm": float(cad.positions[i, :, 2].min()),
                "contacts": [j for j, e in enumerate(contacts) if i in e["frames"]],
            }
            for i, a in enumerate(cad.angles)
        ]
        for e in contacts:
            e["names"] = [cad.parts[e[k]]["names"][-1] for k in ("a", "b")]
        flow = diagnose(cad)
        flow["source_pairs"] = [
            {
                "a": a,
                "b": b,
                "intersection_mm3": cad.overlap("transfer-" + a, "transfer-" + b, np.eye(4)),
            }
            for a, b in c.source_pairs
        ]
        save(
            root,
            "motion.json",
            {
                "frames": frames,
                "contact_pairs": contacts,
                "moving": cad.arm,
                "unresolved_meshes": sorted(cad.skipped),
                "receiver_at_end_only": list(cad.arrivals),
            },
        )
        save(root, "handoff.json", flow)
        report = summary(cad, contacts, interfaces, flow)
        rerun(root, cad, host, donor, study, report)
        report.update(display(cad, root, frame, "glb"))
    checks = [
        {
            "code": "review",
            "passed": False,
            "detail": "Concept only. Check fixed joints, fastener access, transmitted loads, guides and encoder zero before use.",
            "targets": [],
        }
    ]
    for b in report.get("blockers", []):
        checks.append({"code": "mechanism", "passed": False, "detail": b, "targets": []})
    if not pose.exists():
        for e in contacts[:30]:
            checks.append(
                {
                    "code": "contact",
                    "passed": False,
                    "detail": " / ".join(e["names"])
                    + f" at {frames[e['frames'][0]]['angle_deg']:.1f}° (inspect sampled pose)",
                    "targets": [e["a"], e["b"]],
                }
            )
    save(root, "design-checks.json", {"checks": checks})
    report["scope"] = (
        "Sampled main hinge and optional post-capture rocker. Static receiver or a separately posed endpoint. Tube path is prescribed. Mesh hits include intended contacts. Unverified handoff denies ground pickups in conservative routes. The conditional route assumes ideal transfer. No hardware qualification."
    )
    save(root, "summary.json", report)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
