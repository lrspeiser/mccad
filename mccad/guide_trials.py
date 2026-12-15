"""Compare paired, held-back guide trials. The physical holdout never selects the winning design."""

import csv
import math
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from statistics import mean, median

import numpy as np

from .experiments import upstream
from .guide_physics import cases, profile, simulate, station, valid, variants, xml
from .packages import save


def fit(cfg, width, data, dist):
    training = [r for r in data if r["group"] == "fit"]
    test = [r for r in data if r["group"] == "test"]
    if len(training) < 2 or not test:
        raise ValueError("Need two early and one later intact crossings")
    dt = median(r["elapsed_s"] for r in training)
    nominal = dist / dt
    if not 0.08 < nominal < 7:
        raise ValueError("Choose an interval inside the supported speed range")
    start = median(r["trace"][0][2] for r in training)

    def predict(speed, offset):
        inputs = {
            "load": 1,
            "speed": speed,
            "grip": cfg.nominal_grip,
            "turn": cfg.turn_x,
            "heading": 0,
            "starts": [offset],
        }
        return station(simulate(cfg, cfg.outer, width, inputs), dist)

    sweep = []
    for ratio in np.linspace(0.65, 1.65, 31):
        speed = float(nominal * ratio)
        if speed > 7:
            continue
        m = predict(speed, start)
        if m:
            sweep.append((abs(m[0] - dt), speed, m[0]))
    if not sweep:
        raise ValueError("Model cannot reach the measurement station")
    _, speed, fitted = min(sweep)
    rows = []
    for r in training + test:
        entry = r["trace"][0][2]
        try:
            outcome = predict(speed, entry)
        except ValueError as exc:
            if "Initial piece" not in str(exc):
                raise
            outcome = None
        rows.append(
            {
                "track": r["track"],
                "group": r["group"],
                "observed_s": r["elapsed_s"],
                "predicted_s": outcome[0] if outcome else None,
                "lateral_error_d": outcome[1] - r["trace"][-1][2] if outcome else None,
            }
        )
    errors = [
        abs(r["predicted_s"] - r["observed_s"])
        for r in rows
        if r["group"] == "test" and r["predicted_s"] is not None
    ]
    return {
        "fit_median_s": dt,
        "station_d": dist,
        "fitted_s": fitted,
        "speed_d_s": speed,
        "test_median_s": median(r["elapsed_s"] for r in test),
        "test_count": len(test),
        "test_scored": len(errors),
        "test_mae_s": mean(errors) if errors else None,
        "test_predicted_median_s": median(
            r["predicted_s"] for r in rows if r["group"] == "test" and r["predicted_s"] is not None
        )
        if errors
        else None,
        "observations": rows,
        "method": "Fit effective drive to median training passage. Predict subsequent crossings using only entry offsets. An overlapping entry or unreached station has no timing prediction. No inferred contact material or commanded state.",
    }


def run_case(task):
    cfg, width, design, scenarios = task
    key, outer, params = design
    row = {"design": key, "outer": outer, "parameters": params}
    if not valid(outer, cfg.inner, width, cfg):
        return row | {"rejected": "clearance or outline"}
    trials = []
    for inputs in scenarios:
        try:
            sim = simulate(cfg, outer, width, inputs)
        except ValueError as exc:
            if "Initial piece" not in str(exc):
                raise
            return row | {"rejected": "overlap at start"}
        for k in ["lead", "history"]:
            del sim[k]
        trials.append(sim | inputs)
    return row | {
        "cost_s": mean(r["cost_s"] for r in trials),
        "passed": sum(t["delivered"] for t in trials),
        "max_penetration_d": max(t["penetration_d"] for t in trials),
        "trials": trials,
    }


def compare(cfg, reference, design, seed):
    a, b = reference["trials"], design["trials"]
    results = []
    for load in cfg.loads:
        pairs = [(x, y) for x, y in zip(a, b, strict=True) if x["load"] == load]
        diff = np.array([x["cost_s"] - y["cost_s"] for x, y in pairs])
        lo, hi = np.quantile(
            np.random.default_rng(seed).choice(diff, (2000, len(diff))).mean(axis=1), [0.025, 0.975]
        )
        results.append(
            {
                "load": load,
                "attempted": load * len(pairs),
                "reference": sum(x["delivered"] for x, _ in pairs),
                "alternative": sum(y["delivered"] for _, y in pairs),
                "saved_s": float(diff.mean()),
                "resampled_s": [float(lo), float(hi)],
                "faster": int(sum(diff > 0.01)),
                "slower": int(sum(diff < -0.01)),
                "pairs": len(pairs),
            }
        )
    return {
        "design": design["design"],
        "passed": design["passed"],
        "mean_cost_s": design["cost_s"],
        "loads": results,
    }


def export(root, cfg, design, d):
    import cadquery as cq

    solids = []
    for points in [design["outer"], cfg.inner]:
        face = profile(points, cfg.thickness_mm / d)
        polygon = [(float(x * d), float(y * d)) for x, y in list(face.exterior.coords)[:-1]]
        shape = cq.Workplane("XY").polyline(polygon).close().extrude(cfg.height_mm).val()
        if not shape.isValid() or len(shape.Solids()) != 1:
            raise ValueError("Failed to make guide solid")
        solids.append(shape)
    file = root / (design["design"] + ".step")
    model = cq.Compound.makeCompound(solids)
    cq.exporters.export(model, str(file))
    reloaded = cq.importers.importStep(str(file)).val()
    if (
        not reloaded.isValid()
        or len(reloaded.Solids()) != 2
        or not math.isclose(reloaded.Volume(), model.Volume(), rel_tol=0.0001)
    ):
        raise ValueError("Guide STEP readback failed")
    parts = reloaded.Solids()
    gap = parts[0].distance(parts[1])
    if gap < d:
        raise ValueError("STEP guide opening below nominal piece diameter")
    return {
        "design": design["design"],
        "min_gap_mm": gap,
        "volume_mm3": reloaded.Volume(),
        "valid_solids": len(parts),
    }


def study(cfg, root):
    from .guide_movie import footprint, movie, predicted

    src, read = upstream(cfg.handle, {"guide-observe"})
    source = read("summary.json")
    d = source["diameter_mm"]
    width = cfg.thickness_mm / d
    if not valid(cfg.outer, cfg.inner, width, cfg):
        raise ValueError("Initial walls must be simple and admit a piece with clearance")
    if cfg.variations * sum(cfg.loads) * cfg.deadline_s > 65000:
        raise ValueError("Reduce search size or duration")
    calibration = fit(cfg, width, read("crossings.json"), source["stations_d"])
    save(root, "calibration.json", calibration)
    speed = calibration["speed_d_s"]
    screen = cases(cfg.seed + 1, 3, cfg.loads, cfg, speed)
    designs = list(variants(cfg, width))
    tasks = [(cfg, width, item, screen) for item in designs]
    if len(tasks) > 24:
        with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
            rows = list(pool.map(run_case, tasks, chunksize=4))
    else:
        rows = list(map(run_case, tasks))
    ranked = sorted(
        [i for i in rows[1:] if "rejected" not in i], key=lambda i: (-i["passed"], i["cost_s"])
    )
    if "rejected" in rows[0] or not ranked:
        raise ValueError("No feasible guide comparison")
    selected = [rows[0], ranked[0]]
    # Show another materially different wall, independent of evaluation outcomes.
    diverse = max(ranked, key=lambda i: np.linalg.norm(np.array(i["outer"]) - ranked[0]["outer"]))
    if diverse["design"] != ranked[0]["design"]:
        selected.append(diverse)
    save(root, "search.json", [{k: v for k, v in r.items() if k != "trials"} for r in rows])
    with (root / "search.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["design", "screen_passages", "mean_capped_time_s", "peak_penetration_d", "rejected"]
        )
        for row in rows:
            writer.writerow(
                [
                    row.get(k)
                    for k in ["design", "passed", "cost_s", "max_penetration_d", "rejected"]
                ]
            )
    save(root, "screen-inputs.json", screen)
    save(
        root,
        "finalists.json",
        [{k: r[k] for k in ["design", "outer", "parameters"]} for r in selected],
    )
    unseen = cases(cfg.seed + 2, cfg.evaluation_pairs, cfg.loads, cfg, speed)
    finals = [
        run_case((cfg, width, (r["design"], r["outer"], r["parameters"]), unseen)) for r in selected
    ]
    if any("rejected" in r for r in finals):
        raise ValueError("Invalid held-out start geometry")
    save(root, "trials.json", finals)
    measures = [export(root, cfg, item, d) for item in finals]
    # Always show the first held-out case at maximum load, irrespective of outcome.
    demo = next(s for s in unseen if s["load"] == max(cfg.loads))
    states = []
    refinements = []
    for row in finals:
        run = simulate(cfg, row["outer"], width, demo, trace=True)
        refined = simulate(cfg, row["outer"], width, demo, refine=2)
        refinements.append(
            {
                "design": row["design"],
                "coarse_s": run["exit_s"],
                "fine_s": refined["exit_s"],
                "coarse_passed": run["delivered"],
                "fine_passed": refined["delivered"],
            }
        )
        states.append(run)
        (root / (row["design"] + ".xml")).write_text(
            xml(row["outer"], cfg.inner, width, demo["load"], 0.005)
        )
    save(root, "motion.json", {"scenario": demo, "states": states})
    footprint(root, read, finals, cfg)
    predicted(root, read, cfg, width, calibration)
    movie(root, cfg, width, finals, states, calibration)
    # Sensitivity only, computed after freezing all three outlines and primary scores.
    ratio = max(0.25, min(1.5, calibration["fitted_s"] / calibration["test_median_s"]))
    stress = []
    runs = []
    for factor, deadline in [(ratio, cfg.deadline_s), (ratio, min(60, cfg.deadline_s / ratio))]:
        if stress and abs(deadline - cfg.deadline_s) < 0.001:
            continue
        trial_cfg = cfg.model_copy(update={"deadline_s": deadline})
        altered = [{**i, "speed": i["speed"] * factor} for i in unseen]
        result = [
            run_case((trial_cfg, width, (r["design"], r["outer"], r["parameters"]), altered))
            for r in selected
        ]
        runs.append(result)
        stress.append(
            {
                "speed_factor": factor,
                "deadline_s": deadline,
                "outcomes": [
                    {"design": r["design"], "passed": r["passed"], "cost_s": r["cost_s"]}
                    for r in result
                ],
            }
        )
    save(root, "stress.json", {"settings": stress, "results": runs})
    return {
        "post_test_stress": stress,
        "source_run": src["run"],
        "models": len(rows),
        "eligible": len(ranked) + 1,
        "screen_cases": len(screen),
        "test_cases": len(unseen),
        "attempted": sum(x["load"] for x in unseen),
        "reference_passed": finals[0]["passed"],
        "reference_cost_s": finals[0]["cost_s"],
        "calibration": {k: v for k, v in calibration.items() if k != "observations"},
        "comparisons": [compare(cfg, finals[0], item, cfg.seed + 3) for item in finals[1:]],
        "cad": measures,
        "refinement": refinements,
        "max_penetration_d": max(r["max_penetration_d"] for r in finals),
        "scope": "Exploratory planar, rigid round pieces. Assumed wall profile and constant bed response. Trial time is the mean piece exit time capped at the deadline for non-exits. Resampling shows paired model variation only. No claims about real delivery or jam rates. STEP walls are unmounted study solids.",
    }
