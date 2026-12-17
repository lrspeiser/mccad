"""Paired, ideal-drive contact screening of two proposed sphere transfer paths."""

import json
import math
import random
import re
from collections import Counter, deque
from pathlib import Path
from statistics import mean
from xml.etree import ElementTree as ET

from pydantic import Field, model_validator

from .design_workflow import WorkflowProject, workflow_read

DURATION = 4.0
COUNT = 24
ENTRY = -0.31
EXIT = 0.47
LIFT = 0.30
DEPTH = 0.08
DRUM = 0.034
APPROACH = 1.20
SEED = 713
CADENCE = 0.02
STALL_S = 0.40
PINCH = {"guide", "rail", "barrier", "belt", "roller", "pulley"}


class PathTest(WorkflowProject):
    brief_version: int = Field(ge=0)
    through: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    over: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    diameter_mm: float = Field(ge=120, le=170)
    mass_g: float = Field(ge=100, le=450)
    gap_mm: float = Field(ge=240, le=420)
    width_mm: float = Field(ge=460, le=740)
    deck_mm: float = Field(ge=70, le=140)
    barrier_mm: float = Field(ge=125, le=205)
    speed_m_s: float = Field(default=2.4, ge=1, le=4)
    traction: float = Field(default=0.85, ge=0.35, le=1.4)
    trials: int = Field(default=6, ge=1, le=12)
    seed: int = Field(default=SEED, ge=0, le=2**30)
    step_ms: float = Field(default=0.5)
    check_step: bool = True

    @model_validator(mode="after")
    def paths(self):
        if self.step_ms not in (0.5, 1.0) or self.through == self.over:
            raise ValueError("Choose two different concepts and a 0.5 or 1 ms step")
        if self.width_mm < 3 * self.diameter_mm + 14 or self.gap_mm < self.diameter_mm + 10:
            raise ValueError("Insufficient entry width for the release pattern")
        return self


def incoming(q, scenario, seed):
    """Already rolling at the carpet datum. Paired paths receive identical releases."""
    rng = random.Random(seed)
    edge = (q.width_mm - q.diameter_mm) / 2000 - 0.006
    r = q.diameter_mm / 2000
    balls = []
    for i in range(COUNT):
        if scenario in ("burst", "packed"):
            # Three slightly staggered pieces every half second, same mean supply.
            x = (
                ENTRY
                - (i // 3) * (0.5 * APPROACH if scenario == "burst" else 2 * r + 0.018)
                - rng.uniform(0, 0.012)
            )
            y = (i % 3 - 1) * (0.5 * (edge + 2 * r)) + rng.uniform(-1, 1) * min(
                0.009, (edge - 2 * r) / 5
            )
        else:
            x = ENTRY - i * APPROACH / 6
            y = rng.uniform(-edge, edge)
        balls.append((x, y, r))
    return balls


def vec(*numbers):
    return " ".join(f"{x:.8f}" for x in numbers)


def mechanism(q, over, arrivals):
    """All moving surfaces and fixed contact boxes are also used by the replay."""
    import mujoco as mj

    width, gap, deck, barrier = [v / 1000 for v in (q.width_mm, q.gap_mm, q.deck_mm, q.barrier_mm)]
    r = q.diameter_mm / 2000
    height = barrier + 0.014 if over else deck
    theta = math.atan2(height, LIFT)
    cs, sn = math.cos(theta), math.sin(theta)
    length = math.hypot(LIFT, height)
    root = ET.Element("mujoco", model="transfer")
    ET.SubElement(root, "compiler", angle="radian")
    ET.SubElement(
        root,
        "option",
        timestep=str(q.step_ms / 1000),
        cone="elliptic",
        solver="Newton",
        iterations="35",
        integrator="implicitfast",
        gravity="0 0 -9.81",
    )
    world = ET.SubElement(root, "worldbody")
    shapes = []
    drives = []

    def surface(name, pos, size, kind="box", pitch=0, yaw=0, drive=False, mu=0.32):
        surface_id = name + "_" + str(len(shapes))
        shapes.append(
            {
                "name": name,
                "pos": pos,
                "size": size,
                "kind": kind,
                "pitch": pitch,
                "yaw": yaw,
                "drive": drive,
            }
        )
        pose = {
            "pos": vec(*pos),
            "euler": vec(math.pi / 2, 0, 0) if kind == "cylinder" else vec(0, -pitch, yaw),
        }
        parent = world
        if drive:
            # The translating belt contact patch is recentered every step. Its
            # material velocity is imposed along the tangent, just as for the drums.
            parent = ET.SubElement(world, "body", pos=pose["pos"])
            del pose["pos"]
            rotating = kind == "cylinder"
            ET.SubElement(
                parent,
                "joint",
                type="hinge" if rotating else "slide",
                axis="0 1 0" if rotating else vec(cs, 0, sn),
            )
            ET.SubElement(parent, "inertial", pos="0 0 0", mass="100", diaginertia="1 1 1")
            drives.append(-q.speed_m_s / DRUM if rotating else q.speed_m_s)
        ET.SubElement(
            parent,
            "geom",
            name=surface_id,
            type=kind,
            size=vec(*size),
            contype="2",
            conaffinity="1",
            priority="1",
            friction=vec(mu, 0.0001, 0),
            solref=".008 1",
            solimp=".85 .95 .01",
            **pose,
        )

    surface("floor", (-3, 0, -0.015), (3, 1.5, 0.015), mu=0.65)
    surface(
        "ramp",
        (LIFT / 2 + sn * 0.005, 0, height / 2 - cs * 0.005),
        (length / 2, width / 2, 0.005),
        pitch=theta,
        mu=0.55,
    )
    surface("exit", (0.50, 0, height - 0.005), (0.20, width / 2, 0.005), mu=0.5)
    if over:
        surface(
            "barrier",
            (LIFT + DEPTH / 2, 0, (barrier + 0.04) / 2),
            (DEPTH / 2, width / 2, (barrier - 0.04) / 2),
        )
    for sign in (-1, 1):
        if not over:
            surface(
                "barrier",
                (LIFT + DEPTH / 2, sign * (width + gap) / 4, (barrier + 0.04) / 2),
                (DEPTH / 2, (width - gap) / 4, (barrier - 0.04) / 2),
            )
        start = -0.09
        opening = width if over else gap
        run = LIFT - start
        dy = (width - opening) / 2
        surface(
            "guide",
            ((start + LIFT) / 2, sign * ((width + opening) / 4 + 0.005), 0.18),
            (math.hypot(run, dy) / 2, 0.005, 0.18),
            yaw=-sign * math.atan2(dy, run),
        )
        surface("rail", (0.50, sign * (opening / 2 + 0.005), 0.19), (0.20, 0.005, 0.19))
    lanes = 3 if over else 2
    path_width = width if over else gap
    pitch = path_width / lanes
    for lane in range(lanes):
        y = (lane - (lanes - 1) / 2) * pitch

        def along(s, off, y=y):
            return (s * cs - sn * off, y, s * sn + cs * off)

        spacing = 2 * r - 0.005
        first = 0.038
        last = length - 0.006
        if not over:
            surface(
                "belt",
                along((first + last) / 2, spacing + 0.005),
                ((last - first) / 2, (pitch - 0.012) / 2, 0.005),
                pitch=theta,
                drive=True,
                mu=q.traction,
            )
        n = 5 if over else 2
        for k in range(n):
            s = first + k * (last - first) / (n - 1)
            surface(
                "roller" if over else "pulley",
                along(s, spacing + DRUM),
                (DRUM, (pitch - 0.012) / 2),
                kind="cylinder",
                drive=True,
                mu=q.traction,
            )
    for i, p in enumerate(arrivals):
        body = ET.SubElement(world, "body", pos=vec(*p))
        ET.SubElement(body, "freejoint")
        ET.SubElement(
            body,
            "geom",
            name=f"piece_{i}",
            type="sphere",
            size=str(r),
            mass=str(q.mass_g / 1000),
            contype="1",
            conaffinity="3",
            friction=".5 .0001 0",
            solref=".008 1",
            solimp=".85 .95 .01",
        )
    model = mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
    data = mj.MjData(model)
    return model, data, drives, shapes, height


def simulate(q, over, arrivals, record=False):
    import mujoco as mj
    import numpy as np

    model, data, drives, shapes, height = mechanism(q, over, arrivals)
    dt = model.opt.timestep
    r = q.diameter_mm / 2000
    n = len(drives)
    poses = data.qpos[n:].reshape(COUNT, 7)
    vel = data.qvel[n:].reshape(COUNT, 6)
    vel[:, 0] = APPROACH
    vel[:, 4] = APPROACH / r
    collected = np.zeros(COUNT, dtype=bool)
    sink = np.arange(COUNT, dtype=float) + 4
    frames, events, exits = [], [], []
    stuck = np.zeros(COUNT, dtype=bool)
    stride = round(CADENCE / dt)
    window = round(STALL_S / CADENCE)
    history, track = deque(maxlen=window + 1), deque(maxlen=window + 1)
    labels = [model.geom(i).name.split("_")[0] for i in range(model.ngeom)]
    piece_indices = {model.geom(f"piece_{i}").id: i for i in range(COUNT)}
    for step in range(round(DURATION / dt) + 1):
        if step:
            data.qpos[:n] = 0
            data.qvel[:n] = drives
            mj.mj_step(model, data)
        t = round(step * dt, 5)
        crossed = (
            (~collected)
            & (poses[:, 0] >= EXIT + r)
            & (poses[:, 2] >= height + 0.75 * r)
            & (poses[:, 2] <= height + 3 * r)
            & (abs(poses[:, 1]) < q.width_mm / 2000)
        )
        if crossed.any():
            for i in np.flatnonzero(crossed):
                exits.append([t, int(i)])
            collected |= crossed
            poses[crossed, 0] = sink[crossed]
            poses[crossed, 2] = -3
            vel[crossed] = 0
        if step % stride:
            continue
        track.append(poses[:, :3].copy())
        hits = [set() for _ in range(COUNT)]
        for a, b in data.contact.geom:
            if a in piece_indices:
                hits[piece_indices[a]].add(labels[b])
            if b in piece_indices:
                hits[piece_indices[b]].add(labels[a])
        history.append(hits)
        if len(track) > window:
            still = np.ptp(np.array(track), axis=0).max(axis=1) < 0.20 * (2 * r)
            stalled = (
                still
                & (~collected)
                & (poses[:, 0] > -0.20)
                & (poses[:, 0] < EXIT + r)
                & (poses[:, 2] > 0)
                & (abs(poses[:, 1]) < q.width_mm / 2000 + r)
            )
            state = np.zeros(COUNT, dtype=int)
            for k in np.flatnonzero(stalled):
                contacts = Counter(label for sample in history for label in sample[k])
                constrained = sum(bool(sample[k] & PINCH) for sample in history)
                state[k] = 2 if constrained * 2 >= len(history) else 1
                if state[k] <= stuck[k]:
                    continue
                x, y, z = poses[k, :3]
                zone = (
                    "approach"
                    if x < -0.075
                    else "pickup mouth"
                    if x < 0.08
                    else "incline"
                    if x < LIFT - r
                    else "crest"
                    if x < LIFT + 0.05
                    else "exit"
                )
                events.append(
                    {
                        "t": t,
                        "i": int(k),
                        "at": [round(v * 1000) for v in (x, y, z)],
                        "zone": zone,
                        "kind": "jam" if state[k] == 2 else "stall",
                        "contacts": dict(contacts),
                        "constrained": constrained,
                    }
                )
            stuck = state
        if record:
            frames.append(
                [
                    [int(i), round(x * 1000), round(y * 1000), round(z * 1000), int(stuck[i])]
                    for i, (x, y, z) in enumerate(poses[:, :3])
                    if -0.61 < x < 0.75 and abs(y) < 0.5 and not collected[i]
                ]
            )
    if (
        data.time < DURATION - 2 * dt
        or not np.isfinite(poses).all()
        or any(w.number for w in data.warning)
    ):
        raise ValueError("Unstable physics step")
    result = {
        "count": len(exits),
        "t12": exits[11][0] if len(exits) >= 12 else None,
        "first": exits[0][0] if exits else None,
        "events": events,
        "stuck": int((stuck == 2).sum()),
        "slow": int((stuck == 1).sum()),
        "upstream": int(((~collected) & (poses[:, 0] < 0)).sum()),
    }
    if record:
        result.update(frames=frames, exits=exits, shapes=shapes)
    return result


def matching_paths(through, over):
    """A supported mechanism pair requires positive identification on both sides."""
    a, b = through["name"].casefold(), over["name"].casefold()
    return (
        "belt" in a
        and "through" in a
        and ("gap" in a or "opening" in a)
        and "roller" in b
        and "over" in b
    )


def suggest_paths(doc, rows, diameter, deck):
    """Do not apply a contact template based on project title or display order alone."""
    if not all(r["concept"] for r in rows) or not diameter or not deck:
        return None
    first, second = rows
    a, b = first["concept"], second["concept"]
    if not matching_paths(a, b) or any(
        first["parts"][k] != second["parts"][k] for k in ("storage", "transfer", "outlet")
    ):
        return None
    width = first["totals"]["width_mm"]
    if (
        width != second["totals"]["width_mm"]
        or first["parts"]["inlet"]["lanes"] != 2
        or second["parts"]["inlet"]["lanes"] != 3
    ):
        return None
    gaps = {
        float(v)
        for v in re.findall(
            r"\b(?:front )?gap (?:at |of )?(\d+(?:\.\d+)?)\s*mm\b", doc["notes"], re.IGNORECASE
        )
    }
    if len(gaps) != 1 or not a.get("id") or not b.get("id"):
        return None
    return {
        "brief_version": doc["brief_version"],
        "through": a["id"],
        "over": b["id"],
        "diameter_mm": diameter,
        "mass_g": 215,
        "gap_mm": gaps.pop(),
        "width_mm": width,
        "deck_mm": deck,
        "barrier_mm": 160,
    }


def check_review(q):
    doc = workflow_read(WorkflowProject(project=q.project, branch=q.branch))
    items = {x["id"]: x for x in (doc.get("review") or {}).get("concepts", [])}
    if (
        doc["brief_version"] != q.brief_version
        or doc["review_brief_version"] != q.brief_version
        or not {q.through, q.over} <= items.keys()
        or not matching_paths(items[q.through], items[q.over])
    ):
        raise ValueError(
            "Read the current review and select its through-gap belt and over-barrier roller concepts"
        )
    return doc["review"]


SCENARIOS = ("spread", "burst", "packed")


def summarize(trials):
    def stats(rows):
        times = [r["t12"] for r in rows if r["t12"] is not None]
        counts = [r["count"] for r in rows]
        jams = [next((e for e in r["events"] if e["kind"] == "jam"), None) for r in rows]
        return {
            "mean_count": mean(counts),
            "min_count": min(counts),
            "max_count": max(counts),
            "per_second": mean(counts) / DURATION,
            "mean_t12": mean(times) if times else None,
            "filled": len(times),
            "jam_trials": sum(bool(e) for e in jams),
            "jam_locations": dict(Counter(e["zone"] for e in jams if e)),
            "unresolved_trials": sum(r["stuck"] > 0 for r in rows),
            "stall_trials": sum(any(e["kind"] == "stall" for e in r["events"]) for r in rows),
        }

    return {
        scenario: [
            stats([x["rows"][i] for x in trials if x["scenario"] == scenario]) for i in range(2)
        ]
        for scenario in SCENARIOS
    }


def series(q, record):
    trials = []
    replay = {}
    for scenario in SCENARIOS:
        for repeat in range(q.trials):
            seed = q.seed + repeat
            release = incoming(q, scenario, seed)
            rows = [simulate(q, over, release, record=record) for over in (False, True)]
            if record:
                # Show the first paired run with a jam, or the first pair if none.
                jam = next((e for row in rows for e in row["events"] if e["kind"] == "jam"), None)
                frames = [{k: row.pop(k) for k in ("shapes", "frames", "exits")} for row in rows]
                if repeat == 0 or (jam and not replay[scenario]["jam"]):
                    replay[scenario] = {"seed": seed, "rows": frames, "jam": jam}
            trials.append({"scenario": scenario, "seed": seed, "rows": rows})
    return trials, replay


def viewer_path_compare(request: PathTest) -> dict[str, object]:
    """Run matched 3D contact trials of two saved sphere transport concepts. Use contact_request
    from viewer_goal_compare or viewer_design_preview(comparison=true). All geometry, friction
    and drive inputs are hypotheses. The isolated outlet ignores downstream capacity.
    """
    q = request
    source = check_review(q)
    trials, replay = series(q, True)
    summary = summarize(trials)
    sensitivity = None
    if q.check_step:
        other = 1.0 if q.step_ms == 0.5 else 0.5
        alternate, _ = series(q.model_copy(update={"step_ms": other}), False)
        sensitivity = {"step_ms": other, "summary": summarize(alternate), "trials": alternate}
    if check_review(q) != source:
        raise ValueError("The proposals changed during simulation. Reopen the comparison.")
    import mujoco as mj

    inputs = q.model_dump(exclude={"project", "branch", "through", "over"})
    params = dict(
        **inputs,
        duration=DURATION,
        cadence=CADENCE,
        approach=APPROACH,
        count=COUNT,
        stall_s=STALL_S,
        exit=EXIT,
        mujoco=mj.__version__,
    )
    results = {
        "parameters": params,
        "summary": summary,
        "trials": trials,
        "sensitivity": sensitivity,
    }
    payload = json.dumps(
        dict(**results, replay=replay), allow_nan=False, separators=(",", ":")
    ).replace("<", "\\u003c")
    view = Path(__file__).with_name("studio") / "path_compare.html"
    return dict(**results, html=view.read_text(encoding="utf8").replace("/*DATA*/", payload))
