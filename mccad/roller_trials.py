"""Compare a bank of installed finite rollers. All designs share exactly the same entry states."""

import csv
import math
from itertools import combinations
from statistics import mean

import numpy as np

from .contact_model import batch, solve
from .experiments import upstream
from .packages import save
from .spatial_transfer import near_event, paired


def frame(cfg):
    x, y = np.array(cfg.across), np.array(cfg.forward)
    axes = np.array([x, y, np.cross(x, y)])
    if not np.allclose(axes @ axes.T, np.eye(3), atol=1e-7, rtol=0):
        raise ValueError("Specify perpendicular unit vectors")
    return axes


def bank_data(cfg, bank, axes):
    origin = np.asarray(cfg.origin_mm)
    drums = []
    for r in bank["rollers"]:
        if abs(axes[0] @ r["axis"]) < 1 - 1e-9:
            raise ValueError("Select only parallel rollers aligned with the across vector")
        drums.append(
            {
                "center": (axes @ (r["center_mm"] - origin) * 0.001).tolist(),
                "radius": r["diameter_mm"] * 0.0005,
                "half": r["length_mm"] * 0.0005,
                "ratio": r["ratio"],
            }
        )
    return drums


def calculate_bank(cfg, model, bank):
    a = frame(cfg)
    p = model["fitted"]
    d = p["diameter"]
    if abs(bank["diameter_mm"] - d * 1000) > 0.001:
        raise ValueError("Different product diameters")
    drums = bank_data(cfg, bank, a)
    centers = np.asarray([r["center"] for r in drums])
    ext = np.asarray([[r["half"], r["radius"], r["radius"]] for r in drums])
    centers_bottom = centers - ext
    centers_top = centers + ext
    lo = centers_bottom.min(axis=0) - [0.45 * d, 0.55 * d, 0.0]
    hi = centers_top.max(axis=0) + [0.45 * d, 0.55 * d, 3 * d]
    hi[1] = max(hi[1], p["finish"] + d * 0.55)
    # Gate floor follows the nearest supporting tread. The upper bound rejects flyovers.
    support = [
        r
        for r in drums
        if r["ratio"] >= 0 and abs(r["center"][0] - p["outlet"]) < r["half"] + 0.45 * d
    ]
    if not support:
        raise ValueError("No lower roller supports the outlet centerline")
    last = min(support, key=lambda r: abs(r["center"][1] - p["finish"]))
    if abs(last["center"][1] - p["finish"]) > d:
        raise ValueError("Outlet too far from the support bank")
    low = last["center"][2] + last["radius"]
    limits = {"drums": drums, "lower": lo.tolist(), "upper": hi.tolist(), "gate_z": [low, low + d]}
    nominal = p | {
        "bank": limits,
        "drop": 0.0,
        "initial": 0.0,
        "crown": 0.0,
        "roller_ratio": 0.0,
        "roller_mass": cfg.roller_mass_kg,
        "torque": cfg.torque_nm,
        "dt": cfg.step_ms * 0.001,
        "duration": cfg.duration_s,
        "record": False,
    }
    return nominal


def guide_sets(model, cfg):
    return [{"name": "Bare rollers", "shift_mm": 0.0, "walls": []}] + [
        {
            "name": k,
            "shift_mm": shift,
            "walls": [
                (np.asarray(w) + [0.0, shift * 0.001]).tolist() for w in (wall, model["inner"])
            ],
        }
        for shift in cfg.wall_shift_mm
        for k, wall in model["outer"].items()
    ]


def make_samples(cfg, base):
    axes = frame(cfg)
    rng = np.random.default_rng(cfg.seed)
    samples = []
    for block in range(cfg.repeats):
        modifiers = {
            k: float(base[k] * rng.uniform(a, b))
            for k, a, b in [
                ("mu", 0.7, 1.3),
                ("roll", 0.65, 1.35),
                ("force_10", 0.7, 1.3),
                ("damping", 0.8, 1.2),
            ]
        }
        for layout in cfg.layouts:
            pts = np.asarray(layout.centers_mm)
            pts += rng.uniform(-1.0, 1.0, pts.shape) * layout.jitter_mm
            local = (pts - cfg.origin_mm) @ axes.T * 0.001
            vel = axes @ layout.velocity_m_s
            if (
                np.any(local < base["bank"]["lower"])
                or np.any(local > base["bank"]["upper"])
                or local[:, 1].max() >= base["finish"]
            ):
                raise ValueError(
                    "Release centers must start inside the transport region, before the exit"
                )
            if any(math.dist(i, j) < base["diameter"] - 1e-7 for i, j in combinations(local, 2)):
                raise ValueError("Product starting positions overlap")
            for speed in cfg.speeds_m_s:
                samples.append(
                    {
                        "pair": block,
                        "layout": layout.name,
                        "load": len(pts),
                        "positions": local.tolist(),
                        "velocity": vel.tolist(),
                        "speed": speed,
                        "modifiers": modifiers,
                    }
                )
    return samples


def setup(base, design, trial, refine=1, record=False):
    return (
        base
        | trial["modifiers"]
        | {
            "positions": trial["positions"],
            "speed": trial["speed"],
            "dt": base["dt"] / refine,
            "record": record,
            "walls": design["walls"],
            "bank": base["bank"] | {"entry_velocity": trial["velocity"]},
        }
    )


def runs(base, designs, trials, refine, deadline):
    cases = [setup(base, a, t, refine) for a in designs for t in trials]
    outcomes = batch(cases)
    for r in outcomes:
        r.pop("trace")
        r["passed"] = sum(x is not None and x <= deadline for x in r["exits"])
        r["delivered"] = sum(x is not None for x in r["exits"])
        r["remaining"] = len(r["exits"]) - r["delivered"] - r["lost"]
        if r["remaining"] < 0 or any(
            x is not None and y is not None for x, y in zip(r["exits"], r["spill_s"], strict=True)
        ):
            raise ValueError("Inconsistent object accounting")
    return [outcomes[j : j + len(trials)] for j in range(0, len(outcomes), len(trials))]


def summarize(series, trials, event, deadline):
    out = {
        "cases": len(series),
        "attempts": sum(t["load"] for t in trials),
        "exits": sum(x["passed"] for x in series),
        "eventual": sum(x["delivered"] for x in series),
        "complete": sum(x["passed"] == len(x["exits"]) for x in series),
        "lost": sum(x["lost"] for x in series),
        "remaining": sum(x["remaining"] for x in series),
        "mean_capped_s": mean(
            min(x, deadline) if x is not None else deadline for r in series for x in r["exits"]
        ),
        "max_compression": max(x["max_indentation"] for x in series),
        "max_resumed_s": max(x["recovered_gap_s"] for x in series),
        "resumed_cases": sum(x["recovered_gap_s"] > 0 for x in series),
    }
    if event:
        out.update(
            quiet=sum(x["gap_s"] >= event["gap_s"] for x in series),
            resumed_at_least_as_long=sum(x["recovered_gap_s"] >= event["gap_s"] for x in series),
            resumed_within_one_second=sum(near_event(x, event["gap_s"]) for x in series),
        )
    return out


def simulate(cfg, model, bank, event):
    base = calculate_bank(cfg, model, bank)
    designs = guide_sets(model, cfg)
    trials = make_samples(cfg, base)
    initial = validate_placement(base, designs, trials)
    coarse = runs(base, designs, trials, 1, cfg.deadline_s)
    fine = runs(base, designs, trials, 2, cfg.deadline_s)
    scores = []
    details = []
    for i, design in enumerate(designs):
        score = summarize(fine[i], trials, event, cfg.deadline_s)
        key = {"name": design["name"], "shift_mm": design["shift_mm"]}
        scores.append(
            key
            | score
            | {
                "coarse_exits": sum(x["passed"] for x in coarse[i]),
                "changed": sum(
                    x["passed"] != y["passed"] for x, y in zip(coarse[i], fine[i], strict=True)
                ),
            }
        )
        for layout in cfg.layouts:
            for speed in cfg.speeds_m_s:
                selected = [
                    j
                    for j, r in enumerate(trials)
                    if r["layout"] == layout.name and r["speed"] == speed
                ]
                details.append(
                    key
                    | {"layout": layout.name, "speed_m_s": speed}
                    | summarize(
                        [fine[i][j] for j in selected],
                        [trials[j] for j in selected],
                        event,
                        cfg.deadline_s,
                    )
                )
    differences = [
        dict(
            a=left["name"],
            b=right["name"],
            shift_mm=left["shift_mm"],
            **paired(fine[i], fine[j], trials),
        )
        for i, left in enumerate(designs)
        for j, right in enumerate(designs)
        if j > i > 0 and left["shift_mm"] == right["shift_mm"]
    ]
    return {
        "initial": initial,
        "base": base,
        "designs": designs,
        "trials": trials,
        "coarse": coarse,
        "fine": fine,
        "scores": scores,
        "details": details,
        "differences": differences,
    }


def guide_solids(cfg, model, design):
    import cadquery as cq

    from .guide_physics import profile

    ax = frame(cfg)
    base = np.asarray(cfg.origin_mm)
    wp = cq.Plane(origin=tuple(base), xDir=tuple(ax[0]), normal=tuple(ax[2]))
    solids = []
    for w in design["walls"]:
        face = profile(w, model["fitted"]["thickness"])
        points = [(1000 * x, 1000 * y) for x, y in list(face.exterior.coords)[:-1]]
        solids.append(
            cq.Workplane(wp)
            .polyline(points)
            .close()
            .extrude(model["fitted"]["height"] * 1000)
            .val()
        )
    return solids


def mounting(cfg, model, bank, designs, root):
    from .roller_measure import cylinder, geometry, witness

    tree, ids, load = geometry(bank["source"])
    for r in bank["rollers"]:
        if r["instance"] not in ids or r["placement"] != ids[r["instance"]]["matrix"]:
            raise ValueError("Roller placement has changed")
    cylinders = [cylinder(r) for r in bank["rollers"]]
    reports = []
    bodies = {}

    def overlap(box, lim):
        return all(
            min(hi, lim[k + 3]) - max(lo, lim[k]) > 1e-5
            for k, (lo, hi) in enumerate(
                [(box.xmin, box.xmax), (box.ymin, box.ymax), (box.zmin, box.zmax)]
            )
        )

    for design in designs:
        if not design["walls"]:
            continue
        guides = guide_solids(cfg, model, design)
        collisions = []
        unresolved = []
        checked = 0
        clearance = min(a.distance(b) for a in guides for b in cylinders)
        for side, guide in enumerate(guides):
            box = guide.BoundingBox()
            for k, row in ids.items():
                if not overlap(box, row["bounds"]):
                    continue
                if checked >= 500:
                    raise ValueError("Too many nearby parts to verify this fit")
                meta = tree["definitions"][row["ref"]]
                if not meta["valid"] or meta["kind"] != "Solid":
                    unresolved.append(k)
                    continue
                if k not in bodies:
                    bodies[k] = load(k)
                checked += 1
                try:
                    common = guide.intersect(bodies[k])
                    if not common.isValid():
                        raise ValueError("Invalid intersection")
                    volume = abs(common.Volume())
                except (RuntimeError, ValueError):
                    unresolved.append(k)
                    continue
                if volume > 0.0001:
                    collisions.append(
                        {
                            "instance": k,
                            "side": side,
                            "name": row["names"][-1],
                            "overlap_mm3": volume,
                            "centroid_mm": list(common.Center().toTuple()),
                        }
                    )
        report = {
            "name": design["name"],
            "shift_mm": design["shift_mm"],
            "checked": checked,
            "interference": collisions,
            "unresolved": sorted(set(unresolved)),
            "min_contact_clearance_mm": clearance,
            "fit": "blocked"
            if collisions or clearance < 0.001
            else "unknown"
            if unresolved
            else "clear in installed pose",
        }
        if design["shift_mm"] == 0.0:
            report["step"] = design["name"] + "-review.step"
            witness(root, report["step"], cylinders + guides)
        reports.append(report)
    save(root, "mounting.json", reports)
    return reports


def validate_placement(base, designs, trials):
    from shapely.geometry import LineString, Point

    walls = [LineString(w) for design in designs for w in design["walls"]]
    minimum = float("inf")
    preload = 0.0
    for t in trials:
        for p in t["positions"]:
            for wall in walls:
                lateral = max(0.0, wall.distance(Point(p[:2])) - base["thickness"] / 2)
                distance = math.hypot(lateral, max(0.0, -p[2], p[2] - base["height"]))
                minimum = min(minimum, distance - base["diameter"] / 2)
            for drum in base["bank"]["drums"]:
                dx, dy, dz = np.subtract(p, drum["center"])
                delta = math.hypot(
                    max(0.0, abs(dx) - drum["half"]), max(0.0, math.hypot(dy, dz) - drum["radius"])
                )
                preload = max(preload, base["diameter"] / 2 - delta)
    if minimum < -0.00001:
        raise ValueError(
            f"Release overlaps a guide by up to {-minimum * 1000:.3f} mm. Use a common clear entry"
        )
    if preload > base["diameter"] * 0.1:
        raise ValueError("Initial roller preload exceeds 10 percent of product diameter")
    return {
        "min_initial_guide_clearance_mm": minimum * 1000,
        "max_initial_roller_preload_mm": preload * 1000,
    }


def playbacks(data, cfg, root):
    from .roller_film import comparison_movie

    # Show the first paired trial of every load and the fastest command. Avoid
    # selecting only those trials in which a particular candidate worked.
    nominal = [i for i, x in enumerate(data["designs"]) if x["shift_mm"] == 0]
    displays = [
        i
        for i, x in enumerate(data["trials"])
        if x["pair"] == 0 and x["speed"] == max(cfg.speeds_m_s)
    ]
    clips = []
    for j in displays:
        t = data["trials"][j]
        inputs = [setup(data["base"], data["designs"][i], t, 2, True) for i in nominal]
        result = solve(inputs)
        for n, i in enumerate(nominal):
            ref = data["fine"][i][j]
            if result[n]["exits"] != ref["exits"] or result[n]["spill_s"] != ref["spill_s"]:
                raise ValueError("Playback differs from the original solve")
        clips.append({"layout": t["layout"], "index": j, "results": result})
    save(root, "replay.json", clips)
    comparison_movie(root, data, nominal, clips)
    return displays


def compare(cfg, root):
    from .roller_film import fit_movie

    previous, old = upstream(cfg.handle, {"transfer-3d"})
    source, scan = upstream(cfg.survey_handle, {"roller-survey"})
    bank = scan("bank.json")
    model = old("model.json")
    event = old("metrics.json").get("event_check", {}).get("observation")
    if event and cfg.duration_s <= event["gap_s"]:
        raise ValueError("Increase the run duration beyond the observed event interval")
    replay = None
    if cfg.track_handle:
        tr, track = upstream(cfg.track_handle, {"video-track"})
        if (
            tr["run"] != old("settings.json").get("track_handle_run")
            or not event
            or "windows" not in event
        ):
            raise ValueError(
                "Use the original track of an event comparison with registered windows"
            )
    data = simulate(cfg, model, bank, event)
    fits = mounting(cfg, model, bank, data["designs"], root)
    save(root, "trials.json", data)
    for name in ["details", "scores"]:
        with (root / (name + ".csv")).open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(data[name][0]))
            writer.writeheader()
            writer.writerows(data[name])
    frames = playbacks(data, cfg, root)
    fit_movie(root, data, fits, cfg)
    if cfg.track_handle:
        from .roller_film import event_movie

        replay = event_movie(root, data, track, event, cfg.replay_layout, cfg)
    return {
        "source": bank["source"],
        "survey": source["run"],
        "guides": previous["run"],
        "rollers": len(bank["rollers"]),
        "shown": frames,
        "initial": data["initial"],
        "event": event,
        "event_replay": replay,
        "nominal": [s for s in data["scores"] if not s["shift_mm"]],
        "guide_pairs": data["differences"],
        "mounts": [
            {k: m[k] for k in ["name", "shift_mm", "fit", "min_contact_clearance_mm"]}
            | {"intersections": len(m["interference"]), "unresolved": len(m["unresolved"])}
            for m in fits
        ],
        "scope": "Only the measured cylindrical lands and guide walls interact with round loads. Bare rollers omit all walls. Other installed components are checked separately for static interference. Blocked inserts are counterfactual. Shaft speeds, compliance, initial loads, wall placement and the gate are hypotheses. Image occupancy is distinct from modeled center crossings.",
    }
