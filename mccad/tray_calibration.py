"""Reproducible series of actuated tray trials, pending physical calibration."""

from dataclasses import asdict, dataclass
from math import atan, hypot, sqrt
from random import Random

from .study import digest

GEOMETRY_IDS = {
    "floor": "added-floor",
    "wall_left": "added-cheek-left",
    "wall_right": "added-cheek-right",
    "rear": "added-rear",
    "gate": "added-gate",
}

CONFIG = {
    "floor_grade": 0.18,
    "side_half_gap_m": 0.085,
    "rear_m": -0.297,
    "lip_m": 0.096,
    "gate_m": 0.0245,
    "radius_m": 0.075057,
    "mass_kg": 0.215,
    "seats_m": [-0.217, -0.060],
    "settle_s": 1.2,
    "gate_opening_s": 0.35,
    "gate_lift_m": 0.170,
    "duration_s": 3.5,
}


@dataclass(frozen=True)
class Trial:
    seed: int
    slide_mu: float = 0.55
    roll_m: float = 0.004
    stop: bool = False
    gate_opens: bool = True


def xml_model(trial, timestep, config):
    a, b = config["rear_m"], config["lip_m"]
    y = (a + b) / 2
    slope = config["floor_grade"]
    length_factor = sqrt(1 + slope**2)
    tilt = -atan(slope)
    g = config["side_half_gap_m"]
    r = config["radius_m"]
    gate_y = config["gate_m"]
    h = lambda y0: slope * (0.062 - y0)
    z_gate = h(gate_y) + 0.0436
    rng = Random(trial.seed)
    pieces = "".join(
        f'<body name="ball_{i}" pos="{rng.uniform(-0.006, 0.006)} {y0} {h(y0) + r * length_factor + 0.002}">'
        f'<freejoint/><geom name="fuel_{i}" type="sphere" size="{r}" mass="{config["mass_kg"]}"/></body>'
        for i, y0 in enumerate(config["seats_m"])
    )
    return f"""<mujoco model="mixtape_tray">
<compiler angle="radian"/>
<option timestep="{timestep}" cone="elliptic" gravity="0 0 -9.81"/>
<default><geom condim="6" friction="{trial.slide_mu} .001 {trial.roll_m}" solref=".005 1"/></default>
<worldbody>
<geom name="floor" type="box" pos="0 {y} {h(y) - 0.0015 * length_factor}" euler="{tilt} 0 0" size="{g} {(b - a) * length_factor / 2} .0015"/>
<geom name="wall_left" type="box" pos="{-g - 0.0015} {y} {h(y) + 0.059}" euler="{tilt} 0 0" size=".0015 {(b - a) * length_factor / 2} .061"/>
<geom name="wall_right" type="box" pos="{g + 0.0015} {y} {h(y) + 0.059}" euler="{tilt} 0 0" size=".0015 {(b - a) * length_factor / 2} .061"/>
<geom name="rear" type="box" pos="0 {a - 0.0015} {h(a) + 0.059}" size="{g} .0015 .061"/>
<body name="stop" mocap="true" pos="0 {gate_y} {z_gate}"><geom name="gate" type="box" size="{g} .0015 .0435"/></body>
{pieces}
</worldbody>
</mujoco>"""


def run_trial(trial, timestep=0.001, config=None, trace=False):
    import mujoco as mj

    config = CONFIG | (config or {})
    doc = xml_model(trial, timestep, config)
    model = mj.MjModel.from_xml_string(doc)
    data = mj.MjData(model)
    contacts = set()
    exits = [None, None]
    gate_home = data.mocap_pos[0, 2]
    worst_contact = 0.0
    first_contact = None
    lost = set()
    frames = []
    motion_end = config["settle_s"]
    a = config["gate_opening_s"]
    b = config["lip_m"]
    for step in range(round(config["duration_s"] / timestep)):
        t = data.time
        fraction = max(0.0, min((t - motion_end) / a, 1.0)) if trial.gate_opens else 0
        lift = fraction * config["gate_lift_m"]
        data.mocap_pos[0, 2] = gate_home + lift
        # An accelerating reference frame applies a common inertial load.
        model.opt.gravity[1] = (
            -2.5
            if trial.stop and 0.25 <= t < 0.55
            else (3.0 if trial.stop and 0.55 <= t < 0.75 else 0.0)
        )
        mj.mj_step(model, data)
        for i, contact in enumerate(data.contact):
            if i == data.ncon:
                break
            ids = []
            for gid in (contact.geom1, contact.geom2):
                name = mj.mj_id2name(model, mj.mjtObj.mjOBJ_GEOM, gid)
                ids.append(GEOMETRY_IDS.get(name, name))
            if first_contact is None:
                first_contact = {"time_s": round(data.time, 5), "pair": ids}
            contacts.add(tuple(ids))
            worst_contact = max(worst_contact, -float(contact.dist))
        centers = [data.qpos[idx * 7 : idx * 7 + 3].tolist() for idx in range(2)]
        for idx, (x, y, z) in enumerate(centers):
            if idx in lost or exits[idx] is not None:
                continue
            if (
                abs(x) > config["side_half_gap_m"] + config["radius_m"]
                or y < config["rear_m"] - 0.15
                or z < -0.22
            ):
                lost.add(idx)
            elif y >= b:
                exits[idx] = round(data.time, 5)
        if trace and step % max(1, round(0.025 / timestep)) == 0:
            frames.append(
                {
                    "time_s": round(data.time, 5),
                    "centers_m": centers,
                    "gate_lift_m": lift,
                }
            )
        if all(value is not None for value in exits) or len(lost) == 2:
            break

    return {
        "solver": mj.__version__,
        "provenance": "simulated",
        "config_sha256": digest(config),
        "trial_sha256": digest(asdict(trial)),
        "model_sha256": __import__("hashlib").sha256(doc.encode()).hexdigest(),
        "trial": asdict(trial),
        "timestep_s": timestep,
        "gate_exit_times_s": exits,
        "losses": sorted(lost),
        "retained": sum(i not in lost and exits[i] is None for i in range(2)),
        "max_solver_penetration_mm": worst_contact * 1000,
        "first_contact": first_contact,
        "contact_pairs": sorted(contacts),
        "last_xy_separation_mm": hypot(*(data.qpos[:2] - data.qpos[7:9])) * 1000,
        "frames": frames,
    }, doc


def converged(report, fine, threshold_s=0.05):
    a = report["gate_exit_times_s"]
    b = fine["gate_exit_times_s"]
    classify = [e is not None for e in a] == [e is not None for e in b]
    deltas = [abs(x - y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    return {
        "same_exit_states": classify,
        "same_losses": report["losses"] == fine["losses"],
        "max_common_exit_difference_s": max(deltas, default=None),
        "within_window": classify
        and report["losses"] == fine["losses"]
        and max(deltas, default=0) <= threshold_s,
    }
