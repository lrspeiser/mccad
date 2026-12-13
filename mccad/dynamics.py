"""SI rigid-body replay. Meshes are for visualization. Solid clearance is checked separately."""

import csv
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from .packages import save, sha
from .study import G
from .travel import Hinge, Motion


def vector(values, scale=1):
    return " ".join(format(x * scale, ".16g") for x in values)


def export(root, plan, group, request):
    """Use measured mass, COM and inertia. The moving body's initial frame equals world."""
    joint = request.joint
    moving = request.resolve(plan)
    model = ET.Element("mujoco", model="mccad")
    ET.SubElement(model, "compiler", angle="radian", inertiafromgeom="false")
    ET.SubElement(model, "option", gravity=vector([0, 0, -G]))
    assets = ET.SubElement(model, "asset")
    hashes = {}
    for key in plan["model"]["parts"]:
        path = f"part-{key}.stl"
        hashes[path] = sha(root / path)
        ET.SubElement(assets, "mesh", name=key, file=path, scale="0.001 0.001 0.001")
    world = ET.SubElement(model, "worldbody")
    body = ET.SubElement(world, "body", name="mobile")
    pivot = joint.pivot_mm if isinstance(joint, Hinge) else [0, 0, 0]
    ET.SubElement(
        body,
        "joint",
        name="drive",
        type=joint.kind,
        pos=vector(pivot, 1e-3),
        axis=vector(joint.axis),
        limited="true",
        range=vector(sorted([0, joint.end_si])),
    )
    m = group["inertia_g_mm2"]
    ET.SubElement(
        body,
        "inertial",
        pos=vector(group["center_mm"], 1e-3),
        mass=str(group["mass_g"] * 1e-3),
        fullinertia=vector([m[0][0], m[1][1], m[2][2], m[0][1], m[0][2], m[1][2]], 1e-9),
    )
    for key, occ in plan["model"]["occurrences"].items():
        pose = plan["placements"][key]
        axes = np.array(pose["rotation"]).T
        ET.SubElement(
            body if key in moving else world,
            "geom",
            name=key,
            type="mesh",
            mesh=occ["part"],
            pos=vector(pose["origin"], 1e-3),
            xyaxes=vector(axes[:2].ravel()),
            contype="0",
            conaffinity="0",
            rgba="0.08 0.48 0.55 1" if key in moving else "0.65 0.72 0.78 1",
        )
    for obstacle in request.keepouts:
        half = np.array(obstacle.size_mm) / 2
        ET.SubElement(
            world,
            "geom",
            type="box",
            pos=vector(obstacle.origin_mm + half, 1e-3),
            size=vector(half, 1e-3),
            contype="0",
            conaffinity="0",
            rgba="0.93 0.56 0.14 0.6",
        )
    control = ET.SubElement(model, "actuator")
    ET.SubElement(control, "motor", name="ideal", joint="drive")
    ET.indent(model)
    ET.ElementTree(model).write(root / "mechanism.xml", encoding="utf-8")
    hashes["mechanism.xml"] = sha(root / "mechanism.xml")
    save(
        root,
        "rigid.json",
        {
            "version": "rigid.v1",
            "motion": request.model_dump(),
            "sha256": hashes,
            "mass_g": group["mass_g"],
            "center_mm": group["center_mm"],
            "inertia_g_mm2": m,
        },
    )


def quintic(s):
    return (
        s**3 * (10 - 15 * s + 6 * s * s),
        30 * s**2 * (1 - s) ** 2,
        60 * s * (1 - s) * (1 - 2 * s),
    )


def replay(root):
    """Check inverse dynamics against Newton/Euler and feed the result into forward dynamics."""
    import mujoco as mj

    cfg = json.loads((root / "rigid.json").read_text())
    if cfg["version"] != "rigid.v1" or "mechanism.xml" not in cfg["sha256"]:
        raise ValueError("expected a rigid model and simulator file")
    for path, expected in cfg["sha256"].items():
        if Path(path).name != path or sha(root / path) != expected:
            raise ValueError("changed simulator asset")
    request = Motion.model_validate(cfg["motion"])
    joint = request.joint
    duration = request.duration_s
    theta = joint.end_si
    hinge = isinstance(joint, Hinge)
    unit = "Nm" if hinge else "N"
    axis = np.array(joint.axis)
    center = np.array(cfg["center_mm"]) * 1e-3
    mass = cfg["mass_g"] * 1e-3
    gravity = np.array([0, 0, -G])
    if hinge:
        pivot = np.array(joint.pivot_mm) * 1e-3
        radius = center - pivot
        arm = np.cross(axis, radius)
        inertia = float(axis @ np.array(cfg["inertia_g_mm2"]) @ axis) * 1e-9 + mass * float(
            arm @ arm
        )
    model = mj.MjModel.from_xml_path(str(root / "mechanism.xml"))
    if (
        model.nq != 1
        or model.nv != 1
        or model.nu != 1
        or not np.allclose(model.jnt_range[0], sorted([0, theta]))
    ):
        raise ValueError("unexpected mechanism")
    state = mj.MjData(model)
    body = model.body("mobile").id
    peak = error = position_error = accel_error = 0
    poses = []
    # Include both mathematical acceleration extrema in addition to the uniform samples.
    extreme = (3 - math.sqrt(3)) / 6
    times = sorted({i / 200 for i in range(201)} | {extreme, 1 - extreme})
    with (root / "trajectory.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        coord = "rad" if hinge else "m"
        writer.writerow(
            [
                "time_s",
                "q_" + coord,
                "velocity_" + coord + "_s",
                "acceleration_" + coord + "_s2",
                "effort_" + unit,
                "com_x_m",
                "com_y_m",
                "com_z_m",
            ]
        )
        for s in times:
            position, speed, accel = quintic(s)
            q = theta * position
            dq = theta * speed / duration
            ddq = theta * accel / duration**2
            state.qpos[0], state.qvel[0], state.qacc[0] = q, dq, ddq
            mj.mj_inverse(model, state)
            effort = float(state.qfrc_inverse[0])
            if hinge:
                rotated = (
                    radius * math.cos(q)
                    + arm * math.sin(q)
                    + axis * (axis @ radius) * (1 - math.cos(q))
                )
                expected = pivot + rotated
                demand = inertia * ddq - axis @ np.cross(rotated, mass * gravity)
            else:
                expected = center + axis * q
                demand = mass * (ddq - axis @ gravity)
            state.ctrl[0] = effort
            mj.mj_forward(model, state)
            measured = state.xipos[body]
            if not np.isfinite([*measured, effort, state.qacc[0], demand]).all():
                raise ArithmeticError("nonfinite simulator output")
            peak = max(peak, abs(effort))
            error = max(error, float(abs(effort - demand)))
            accel_error = max(accel_error, float(abs(state.qacc[0] - ddq)))
            position_error = max(position_error, float(np.linalg.norm(expected - measured)))
            if s in (0, 0.5, 1):
                poses.append((measured * 1000).tolist())
            writer.writerow([s * duration, q, dq, ddq, effort, *measured])
    if (
        error > max(1e-8, peak * 1e-5)
        or position_error > 1e-7
        or accel_error > 1e-4 * max(1, abs(theta) / duration**2)
    ):
        raise ArithmeticError(f"simulator mismatch: {error=}, {position_error=}, {accel_error=}")
    report = {
        "mujoco": mj.__version__,
        "samples": len(times),
        "ideal_peak_abs": peak,
        "unit": unit,
        "duration_s": duration,
        "max_effort_error": error,
        "max_com_error_m": position_error,
        "max_accel_error_si": accel_error,
        "centers_mm": poses,
        "trajectory_sha256": sha(root / "trajectory.csv"),
        "scope": "Prescribed quintic motion, gravity and inertia. No friction, backlash, contacts, control error or actuator sizing margin.",
    }
    save(root, "dynamics.json", report)
    return report


if __name__ == "__main__":
    print(json.dumps(replay(Path(sys.argv[1]))))
