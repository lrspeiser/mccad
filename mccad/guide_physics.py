"""A horizontal bed in piece-diameter units. Shared geometry for CAD and contact simulation."""

import math
from itertools import pairwise
from xml.etree import ElementTree as ET

import numpy as np
from shapely.geometry import LineString


def profile(points, width):
    return LineString(points).buffer(width / 2, quad_segs=6, cap_style="round", join_style="round")


def valid(outer, inner, width, cfg):
    a, b = LineString(outer), LineString(inner)
    if (
        not a.is_simple
        or not b.is_simple
        or min(math.dist(p, q) for points in [outer, inner] for p, q in pairwise(points)) < 1e-4
    ):
        return False
    if a.distance(b) < 1 + width + 0.01:
        return False
    # Cover the entire declared placement envelope before splitting trials.
    for j in range(max(cfg.loads)):
        starting_line = LineString([(-cfg.spacing * j, y) for y in (cfg.entry_min, cfg.entry_max)])
        if min(a.distance(starting_line), b.distance(starting_line)) < (1 + width) / 2 + 1e-5:
            return False
    for pts in [outer, inner]:
        face = profile(pts, width)
        if face.geom_type != "Polygon" or not face.is_valid or face.interiors:
            return False
    return True


def variants(cfg, width):
    pts = np.array(cfg.outer)
    yield "reference", cfg.outer, [0.0, 0.0, 0.0]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    s /= s[-1]
    slopes = np.gradient(pts, s, axis=0)
    normal = (
        np.stack([-slopes[:, 1], slopes[:, 0]], axis=1) / np.linalg.norm(slopes, axis=1)[:, None]
    )
    # Fix both mounting endpoints. Perturb wall normal and smooth local turns.
    envelope = np.sin(s * np.pi) ** 2
    smoothing = np.zeros_like(pts)
    smoothing[1:-1] = (pts[2:] + pts[:-2]) / 2 - pts[1:-1]
    random = np.random.default_rng(cfg.seed)
    for i in range(cfg.variations):
        a, b, c = random.uniform([-1, -1, 0], [1, 1, 1])
        d = (a * (1 - s) + b * s) * cfg.offset_limit
        offset = normal * d[:, None] + c * smoothing
        delta = offset * envelope[:, None]
        delta *= min(1, cfg.offset_limit / max(1e-12, np.linalg.norm(delta, axis=1).max()))
        new = pts + delta
        new[0], new[-1] = pts[0], pts[-1]
        yield f"guide-{i + 1:03d}", new.tolist(), [float(a), float(b), float(c)]


def xml(outer, inner, width, load, dt):
    tree = ET.Element("mujoco", model="planar-guide")
    ET.SubElement(
        tree,
        "option",
        timestep=str(dt),
        gravity="0 0 0",
        integrator="implicitfast",
        cone="elliptic",
        iterations="35",
    )
    world = ET.SubElement(tree, "worldbody")
    contact = {
        "solref": f"{max(0.01, 2 * dt)} 1",
        "solimp": "0.95 0.99 0.001",
        "friction": "0.2 0.002 0.0001",
    }
    for name, pts in [("outer", outer), ("inner", inner)]:
        for i, ((x, y), (u, v)) in enumerate(pairwise(pts)):
            ET.SubElement(
                world,
                "geom",
                name=f"{name}{i}",
                type="capsule",
                fromto=f"{x} {y} 0 {u} {v} 0",
                size=str(width / 2),
                **contact,
            )
    for i in range(load):
        body = ET.SubElement(world, "body", name=f"piece{i}")
        for axis in ["1 0 0", "0 1 0"]:
            ET.SubElement(body, "joint", type="slide", axis=axis)
        ET.SubElement(body, "joint", type="hinge", axis="0 0 1", damping=".12")
        ET.SubElement(body, "geom", name=f"ball{i}", type="sphere", size=".5", mass="1", **contact)
    return ET.tostring(tree, encoding="unicode")


def cases(seed, n, loads, cfg, speed):
    rng = np.random.default_rng(seed)
    result = []
    for k in range(n):
        v = speed * rng.uniform(0.72, 1.28)
        grip = cfg.nominal_grip * rng.uniform(0.55, 1.55)
        turn = cfg.turn_x + rng.uniform(-cfg.turn_jitter, cfg.turn_jitter)
        for load in loads:
            result.append(
                {
                    "pair": k,
                    "load": load,
                    "speed": float(v),
                    "grip": float(grip),
                    "turn": float(turn),
                    "starts": rng.uniform(cfg.entry_min, cfg.entry_max, load).tolist(),
                    "heading": float(rng.uniform(-0.12, 0.14)),
                }
            )
    return result


def simulate(cfg, outer, width, inputs, *, trace=False, refine=1):
    import mujoco as mj

    count = inputs["load"]
    dt = 0.005 / refine
    model = mj.MjModel.from_xml_string(xml(outer, cfg.inner, width, count, dt))
    model.geom_friction[:, 0] = inputs["grip"]
    data = mj.MjData(model)
    q = data.qpos.reshape(count, 3)
    v = data.qvel.reshape(count, 3)
    f = data.qfrc_applied.reshape(count, 3)
    speed = inputs["speed"]
    for j, y in enumerate(inputs["starts"]):
        q[j, :2] = [-j * cfg.spacing, y]
        v[j, 0] = speed
    mj.mj_forward(model, data)
    if data.ncon and min(data.contact.dist) < -1e-5:
        raise ValueError(
            "Initial piece overlaps a guide. Widen the entrance or check station and units."
        )
    exits = [None] * count
    history = []
    samples = [[0.0, float(q[0, 0]), float(q[0, 1])]]
    peak = 0.0
    steps = math.floor(cfg.deadline_s / 0.02 + 1e-9)
    for i in range(steps + 1):
        t = i * 0.02
        if data.ncon:
            peak = max(peak, -float(min(data.contact.dist)))
        for j in range(count):
            x, y = q[j, :2]
            if exits[j] is not None:
                continue
            if y >= cfg.finish_y and abs(x - cfg.outlet_x) <= cfg.exit_half_width:
                exits[j] = round(t, 4)
                q[j, :2] = [-30 - 3 * j, 30]
                v[j] = 0
                f[j] = 0
                continue
            # Same bed velocity field for every wall. No guide-dependent attraction or path constraint.
            turn = min(
                1.0, max(0.0, (x - inputs["turn"]) / cfg.blend_length + 0.5, (y - 0.23) / 0.42)
            )
            u = speed * (1 - (1 - cfg.residual_drive) * turn)
            w = (
                0.0
                if x < 0
                else speed
                * ((cfg.lateral_bias + inputs["heading"]) * (1 - turn) + cfg.lateral_drive * turn)
            )
            f[j, 0] = (u - v[j, 0]) / cfg.response_s
            f[j, 1] = (w - v[j, 1]) / cfg.response_s
        if trace:
            history.append(
                [
                    round(t, 3),
                    [
                        None if exits[j] is not None else [round(float(x), 5) for x in q[j]]
                        for j in range(count)
                    ],
                ]
            )
        if all(x is not None for x in exits) or i == steps:
            break
        mj.mj_step(model, data, nstep=4 * refine)
        if data.warning.number.any() or not np.isfinite(data.qpos).all():
            raise ValueError("Invalid numerical state")
        if exits[0] is None:
            samples.append([(i + 1) * 0.02, float(q[0, 0]), float(q[0, 1])])
    finish = sum(x is not None for x in exits)
    return {
        "delivered": finish,
        "exit_s": exits,
        "cost_s": sum(t if t is not None else cfg.deadline_s for t in exits) / count,
        "last_s": max(exits) if finish == count else None,
        "penetration_d": peak,
        "history": history,
        "lead": samples,
    }


def station(sim, station_d):
    for (t, x, y), (t2, u, v) in pairwise(sim["lead"]):
        if x < station_d <= u:
            f = (station_d - x) / (u - x)
            return [t + f * (t2 - t), y + f * (v - y)]
    return None
