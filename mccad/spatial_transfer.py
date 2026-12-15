"""Keep guide ranking separate from later hardware optimization and validation."""

import csv
import math
from statistics import mean, median

import numpy as np

from .contact_model import batch, defaults, solve
from .dynamic_studies import Compliance
from .experiments import upstream
from .packages import save


def load_study(cfg):
    guide, read = upstream(cfg.handle, {"guide-study"})
    obs, cross = upstream(cfg.passages, {"guide-observe"})
    if read("summary.json")["source_run"] != obs["run"]:
        raise ValueError("Use the measurements that generated the guide study")
    setting = read("settings.json")
    measured = cross("summary.json")
    d = measured["diameter_mm"] * 0.001
    if cfg.material_handle:
        _, material = upstream(cfg.material_handle, {"material-identify"})
        obj = material("material.json")
        if abs(obj["diameter_mm"] - d * 1000) > 0.001:
            raise ValueError("Material tests must match the reference diameter")
        m = Compliance.model_validate(obj["material"])
        provenance = obj["provenance"]
    else:
        m = cfg.material
        provenance = "assumed"
    hardware = {
        "roller_ratio": cfg.speed_ratio,
        "roller_mass": cfg.roller_mass_kg,
        "roller_radius": cfg.roller_radius_mm * 0.001,
        "roller_y": d * cfg.roller_center_d,
        "crown": cfg.crown_mm * 0.001,
        "torque": cfg.torque_nm,
    }
    nominal = (
        defaults(d, m)
        | hardware
        | {
            "turn": d * setting["turn_x"],
            "outlet": d * setting["outlet_x"],
            "finish": d * setting["finish_y"],
            "half_width": d * setting["exit_half_width"],
            "drum_half": d * cfg.drum_half_d,
            "height": setting["height_mm"] * 0.001,
            "thickness": setting["thickness_mm"] * 0.001,
            "station": measured["stations_d"] * d,
            "dt": cfg.timestep_ms * 0.001,
            "duration": setting["deadline_s"],
            "drop": cfg.entry_drop_d * d,
            "bias": setting["lateral_bias"],
        }
    )
    if not 0.02 <= d <= 0.65 or nominal["duration"] / nominal["dt"] > 60000:
        raise ValueError("Check diameter or integration budget")
    walls = {r["design"]: (np.array(r["outer"]) * d).tolist() for r in read("finalists.json")}
    inner = (np.array(setting["inner"]) * d).tolist()
    model = {
        "initial": nominal,
        "outer": walls,
        "inner": inner,
        "settings": setting,
        "material_source": provenance,
        "origin": guide["run"],
    }
    target = None
    if cfg.track_handle:
        track, events = upstream(cfg.track_handle, {"video-track"})
        if measured["source_run"] != track["run"]:
            raise ValueError("Timing evidence belongs to a different recording")
        events_config = events("request.json")
        relations = events_config["transfers"]
        if cfg.relation >= len(relations):
            raise ValueError("Select an observed transfer relation")
        a = relations[cfg.relation]
        target = [
            {
                "start_s": e["start_s"],
                "end_s": e["end_s"],
                "gap_s": e["duration_s"],
                "command": e["command"],
                "previous_pulse": e["previous_pulse"],
                "next_pulse": e["next_pulse"],
                "crowded_fraction": e["crowded_fraction"],
                "windows": [
                    next(z["box"] for z in events_config["zones"] if z["name"] == a[side])
                    for side in ("upstream", "downstream")
                ],
            }
            for e in events("diagnosis.json")["events"]
            if e["upstream"] == a["upstream"] and e["downstream"] == a["downstream"]
        ]
    return model, cross("crossings.json"), target


def material_grid(base, setting, rows, cfg):
    training = [r for r in rows if r["group"] == "fit"]
    test = [r for r in rows if r["group"] == "test"]
    d = base["diameter"]
    speed = base["station"] / median(r["elapsed_s"] for r in training)
    rng = np.random.default_rng(cfg.seed)
    options = []
    for k in range(cfg.fit_candidates):
        v = speed * (1.05 + 1.75 * k / max(1, cfg.fit_candidates - 1))
        params = base | {
            "speed": v,
            "initial": v * rng.uniform(0.25, 0.90),
            "bias": base["bias"] + rng.uniform(-0.16, 0.16),
        }
        if not cfg.material_handle:
            params.update(
                mu=base["mu"] * rng.uniform(0.65, 1.35), roll=base["roll"] * rng.uniform(0.55, 1.40)
            )
        options.append(params)

    def validate(candidates, collection):
        cases = []
        for option in candidates:
            for r in collection:
                y = float(np.clip(r["trace"][0][2], setting["entry_min"], setting["entry_max"]))
                cases.append(
                    option
                    | {"positions": [[0.0, y * d, 0.5 * d]], "duration": min(base["duration"], 5.0)}
                )
        results = batch(cases)
        ret = []
        for i, option in enumerate(candidates):
            metrics = []
            for r, case, out in zip(
                collection,
                cases[i * len(collection) : (i + 1) * len(collection)],
                results[i * len(collection) : (i + 1) * len(collection)],
                strict=True,
            ):
                val = out["station"]
                metrics.append(
                    {
                        "track": r["track"],
                        "observed_s": r["elapsed_s"],
                        "predicted_s": val[0] if val else None,
                        "start_y_d": r["trace"][0][2],
                        "modeled_start_y_d": case["positions"][0][1] / d,
                        "lateral_error_d": val[1] - r["trace"][-1][2] if val else None,
                    }
                )
            loss = mean(
                abs(math.log(q["predicted_s"] / q["observed_s"])) + 0.5 * abs(q["lateral_error_d"])
                if q["predicted_s"]
                else 5.0
                for q in metrics
            )
            ret.append((loss, i, metrics))
        return ret

    scored = validate(options, training[:20])
    best = sorted(scored, key=lambda a: a[0])
    _, ix, fit = best[0]
    if not any(r["predicted_s"] is not None for r in fit):
        raise ValueError("No motion candidate reaches the calibration station")
    chosen = options[ix]
    unseen = validate([chosen], test[:20])[0][2]
    validation = [r for r in unseen if r["predicted_s"] is not None]
    return chosen, {
        "fit": fit,
        "test": unseen,
        "fit_count": len(fit),
        "test_count": len(unseen),
        "scored": len(validation),
        "abs_error_s": mean(abs(r["observed_s"] - r["predicted_s"]) for r in validation)
        if validation
        else None,
        "median_prediction_s": median(r["predicted_s"] for r in validation) if validation else None,
        "median_observed_s": median(r["observed_s"] for r in unseen),
        "options": [
            dict(
                loss=loss, **{k: options[i][k] for k in ["speed", "initial", "bias", "mu", "roll"]}
            )
            for loss, i, _ in best
        ],
        "scope": "Ranked solely by early crossing time and lateral displacement. Entry offsets outside the allowed start strip are clipped and recorded. Constant effective drive, slip and spin are not independently measured.",
    }


def scenarios(model, count, seed, stacked=True, loads=None):
    rng = np.random.default_rng(seed)
    s = model["settings"]
    samples = []
    base = model["fitted"]
    d = base["diameter"]
    for pair in range(count):
        factor = rng.uniform(0.72, 1.28)
        turn = base["turn"] + d * rng.uniform(-s["turn_jitter"], s["turn_jitter"])
        heading = base["bias"] + rng.uniform(-0.10, 0.10)
        shared = {
            "pair": pair,
            "speed": factor * base["speed"],
            "initial": base["initial"] * factor,
            "turn": turn,
            "bias": heading,
            "mu": base["mu"] * rng.uniform(0.7, 1.3),
            "roll": base["roll"] * rng.uniform(0.65, 1.35),
            "force_10": base["force_10"] * rng.uniform(0.7, 1.3),
            "damping": base["damping"] * rng.uniform(0.8, 1.2),
        }
        for load in loads or s["loads"]:
            for upper in [False, True] if stacked and load >= 3 and s["spacing"] < 1.8 else [False]:
                layout = "stack" if upper else "line"
                bottom = math.ceil(load / 2) if upper else load
                pts = []
                for i in range(load):
                    x = -(i if i < bottom else i - bottom + 0.5) * s["spacing"]
                    y = rng.uniform(s["entry_min"], s["entry_max"])
                    pts.append([x * d, y * d, (0.5 if i < bottom else 1.5) * d])
                samples.append(shared | {"layout": layout, "load": load, "positions": pts})
    return samples


def case(model, name, trial, hardware=None):
    return (
        model["fitted"]
        | {k: v for k, v in trial.items() if k not in {"load", "pair", "layout"}}
        | {"walls": [model["outer"][name], model["inner"]]}
        | (hardware or {})
    )


def record(inp, result):
    times = result["exits"]
    passed = sum(v is not None for v in times)
    return {
        **{k: v for k, v in result.items() if k != "trace"},
        "passed": passed,
        "complete": passed == len(times),
        "cost_s": mean(v if v is not None else inp["duration"] for v in times),
    }


def evaluate(model, designs, trials, refine=1):
    work = [case(model, name, t, hardware) for name, hardware in designs for t in trials]
    for c in work:
        c["dt"] /= refine
    if sum(len(c["positions"]) * c["duration"] / c["dt"] for c in work) > 160000000:
        raise ValueError("Reduce scenario count, load or duration")
    result = batch(work)
    outcomes = [record(c, r) for c, r in zip(work, result, strict=True)]
    return [outcomes[i : i + len(trials)] for i in range(0, len(work), len(trials))]


def score(rows, trials):
    def group(ix):
        return {
            "pieces": sum(trials[i]["load"] for i in ix),
            "passed": sum(rows[i]["passed"] for i in ix),
            "runs": len(ix),
            "complete": sum(rows[i]["complete"] for i in ix),
            "lost": sum(rows[i]["lost"] for i in ix),
            "time_s": mean(rows[i]["cost_s"] for i in ix),
            "quiet_3s": sum(rows[i]["gap_s"] >= 3 for i in ix),
        }

    return group(range(len(rows))) | {
        "by_load": {
            f"{l}-{n}": group(
                [i for i, t in enumerate(trials) if t["load"] == n and t["layout"] == l]
            )
            for l, n in sorted({(t["layout"], t["load"]) for t in trials})
        },
        "worst_compression": max(r["max_indentation"] for r in rows),
        "peak_n": max(r["peak_n"] for r in rows),
        "first_passages": sum((r["station"] is not None) for r in rows),
    }


def paired(ref, rows, trials):
    keys = sorted({t["pair"] for t in trials})
    values = [
        sum(
            b["passed"] - a["passed"]
            for t, a, b in zip(trials, ref, rows, strict=True)
            if t["pair"] == p
        )
        for p in keys
    ]
    lo, hi = np.quantile(
        np.random.default_rng(31).choice(values, (3000, len(keys))).sum(axis=1), [0.025, 0.975]
    )
    return {
        "delta": sum(values),
        "resampled_delta": [float(lo), float(hi)],
        "wins": sum(x > 0 for x in values),
        "ties": values.count(0),
        "losses": sum(x < 0 for x in values),
        "matched_blocks": len(keys),
    }


def near_event(result, gap):
    return any(abs(end - start - gap) <= 1.0 for start, end in result["resumed_intervals_s"])


def uncertainty(cfg, root, model, options, designs, trials, baseline, event, duration):
    """Freeze training-only fits and common random draws before evaluating an event."""
    fits = [r for r in options if r["loss"] <= 1.10 * options[0]["loss"]]
    summaries = []
    audit = []
    for rank, row in enumerate(fits[: cfg.sensitivity_fits]):
        alternate = model | {
            "fitted": model["fitted"] | {k: v for k, v in row.items() if k != "loss"}
        }
        matched = scenarios(alternate, cfg.comparisons, cfg.seed + 1, cfg.stacked)
        if [r["positions"] for r in trials] != [r["positions"] for r in matched]:
            raise ValueError("Inconsistent load comparison")
        outcomes = (
            baseline
            if rank == 0
            else evaluate(
                alternate, [(name, {"duration": duration}) for name, _ in designs], matched, 2
            )
        )
        data = {}
        for (name, _), runs in zip(designs, outcomes, strict=True):
            data[name] = {
                "passed": sum(
                    x is not None and x <= model["fitted"]["duration"]
                    for r in runs
                    for x in r["exits"]
                ),
                "single_passed": sum(
                    r["passed"] for t, r in zip(matched, runs, strict=True) if t["load"] == 1
                ),
            }
            if event:
                data[name].update(
                    recovered_at_least_as_long=sum(
                        r["recovered_gap_s"] >= event["gap_s"] for r in runs
                    ),
                    within_one_second=sum(near_event(r, event["gap_s"]) for r in runs),
                )
        audit.append({"fit": row, "results": outcomes})
        summaries.append({"fit_rank": rank + 1, "loss": row["loss"], "designs": data})
    save(root, "sensitivity.json", audit)
    return {
        "eligible": len(fits),
        "fit_runs": summaries,
        "event_horizon_s": duration,
        "exit_horizon_s": model["fitted"]["duration"],
        "scope": "Same draws across plausible early fits. Count each case once for any resumed interval within one second. Single-item count uses the full horizon. Retrospective sensitivity only.",
    }


def compare(cfg, root):
    model, rows, target = load_study(cfg)
    base = model["initial"] | {"walls": [model["outer"]["reference"], model["inner"]]}
    if base["crown"] and not all(
        mechanical_fit(model | {"fitted": base}, k, {}) for k in model["outer"]
    ):
        raise ValueError("Roller conflicts with a guide or lies outside the turn")
    fitted, cal = material_grid(base, model["settings"], rows, cfg)
    model["fitted"] = fitted
    save(root, "model.json", model)
    save(root, "fit.json", cal)
    trials = scenarios(model, cfg.comparisons, cfg.seed + 1, cfg.stacked)
    designs = [(k, {}) for k in model["outer"]]
    coarse = evaluate(model, designs, trials)
    fine = evaluate(model, designs, trials, 2)
    save(root, "trials.json", {"cases": trials, "coarse": coarse, "fine": fine, "designs": designs})
    with (root / "results.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "design",
                "block",
                "layout",
                "load",
                "exits",
                "refined_exits",
                "quiet_s",
                "capped_time_s",
                "compression_fraction",
                "peak_N",
            ]
        )
        for (name, _), main, detail in zip(designs, coarse, fine, strict=True):
            for trial, r, s in zip(trials, main, detail, strict=True):
                writer.writerow(
                    [
                        name,
                        trial["pair"],
                        trial["layout"],
                        trial["load"],
                        r["passed"],
                        s["passed"],
                        r["gap_s"],
                        r["cost_s"],
                        r["max_indentation"],
                        r["peak_n"],
                    ]
                )
    summary = {
        "fitting": {k: v for k, v in cal.items() if k not in {"fit", "test", "options"}},
        "material": model["material_source"],
        "dt_s": base["dt"],
        "results": {},
    }
    for (name, _), first, second in zip(designs, coarse, fine, strict=True):
        summary["results"][name] = score(second, trials) | {
            "paired": paired(fine[0], second, trials),
            "coarse_passed": score(first, trials)["passed"],
            "changed_runs": sum(
                a["passed"] != b["passed"] for a, b in zip(first, second, strict=True)
            ),
        }
    summary["alternate_pairs"] = [
        {"against": k, "design": l, **paired(fine[i], fine[j], trials)}
        for i, (k, _) in enumerate(designs)
        for j, (l, _) in enumerate(designs)
        if 0 < i < j
    ]
    summary["reference_gaps"] = target
    real = None
    if cfg.event_s is not None and not target:
        raise ValueError("No event in selected relation")
    if target:
        real = (
            next((e for e in target if abs(e["start_s"] - cfg.event_s) < 0.1), None)
            if cfg.event_s is not None
            else None
        )
        if cfg.event_s is not None and real is None:
            raise ValueError("No event at this time in the selected transfer")
        if real:
            summary["event_check"] = {
                "observation": real,
                "designs": [
                    {
                        "design": key,
                        "quiet_at_least_as_long": sum(r["gap_s"] >= real["gap_s"] for r in dataset),
                        "between_two_exits": sum(
                            r["recovered_gap_s"] >= real["gap_s"] for r in dataset
                        ),
                        "longest_between_two_exits_s": max(r["recovered_gap_s"] for r in dataset),
                    }
                    for (key, _), dataset in zip(designs, fine, strict=True)
                ],
            }

    summary["scope"] = (
        "Modeled exit counts at the refined timestep. Group resampling measures simulated variability only. Loaded periods without a center crossing are not equivalent to observed outlet mask intervals. Command state and mechanical cause cannot be inferred."
    )
    from .spatial_movie import report

    report(root, model, trials, fine, summary)
    if cfg.event_s is not None:
        duration = max(fitted["duration"], min(45.0, max(25.0, real["gap_s"] * 2 + 5)))
        if duration / (fitted["dt"] / 2) > 120000:
            raise ValueError("Increase the time step for an extended event check")
        long = evaluate(model, [(k, {"duration": duration}) for k, _ in designs], trials, 2)
        save(root, "extended.json", long)
        summary["extended"] = {
            "duration_s": duration,
            "cases_per_design": len(trials),
            "designs": [
                {
                    "design": key,
                    "passed": sum(r["passed"] for r in runs),
                    "quiet_at_least_as_long": sum(r["gap_s"] >= real["gap_s"] for r in runs),
                    "between_two_exits": sum(r["recovered_gap_s"] >= real["gap_s"] for r in runs),
                    "longest_between_two_exits_s": max(r["recovered_gap_s"] for r in runs),
                }
                for (key, _), runs in zip(designs, long, strict=True)
            ],
        }
        # Recheck the longest recovered interval for each guide. These cases
        # are deliberately selected after the comparison, never for tuning.
        sensitivity = []
        for (key, _), results in zip(designs, long, strict=True):
            k = max(range(len(results)), key=lambda i: results[i]["recovered_gap_s"])
            interval = results[k]["recovered_gap_s"]
            if interval <= 0:
                continue
            record_case = case(
                model,
                key,
                trials[k],
                {"duration": duration, "record": True, "dt": fitted["dt"] / 2},
            )
            probe = [record_case]
            if duration / (fitted["dt"] / 4) <= 120000:
                probe.append(record_case | {"dt": fitted["dt"] / 4})
            replay = solve(probe)
            if replay[0]["exits"] != results[k]["exits"]:
                raise ValueError("Recovery playback mismatch")
            sensitivity.append(
                {
                    "design": key,
                    "index": k,
                    "gap_s": interval,
                    "quarter_step_gap_s": replay[1]["recovered_gap_s"] if len(replay) > 1 else None,
                    "within_one_second": sum(near_event(row, real["gap_s"]) for row in results),
                }
            )
            if key == "reference":
                from .spatial_movie import recovery_movie

                save(root, "recovery.json", {"cases": probe, "outcomes": replay, "index": k})
                recovery_movie(root, probe, replay, real)
        summary["extended"]["longest_recoveries"] = sensitivity
        _, evidence = upstream(cfg.passages, {"guide-observe"})
        from .spatial_movie import event_movie

        j = summary["shown_cases"][0]
        c = case(
            model,
            "reference",
            trials[j],
            {"duration": duration, "record": True, "dt": fitted["dt"] / 2},
        )
        run = solve([c])[0]
        if run["exits"] != long[0][j]["exits"]:
            raise ValueError("Event playback mismatch")
        summary["event_replay"] = event_movie(
            root, evidence("reference.json"), real, c, run, evidence("registration.json")
        )
        save(root, "event.json", {"case": c, "run": run, "index": j})
    if cfg.sensitivity_fits > 1:
        summary["sensitivity"] = uncertainty(
            cfg,
            root,
            model,
            cal["options"],
            designs,
            trials,
            long if real else fine,
            real,
            duration if real else fitted["duration"],
        )
    save(root, "metrics.json", summary)
    return summary


def mechanical_fit(model, name, hardware):
    from shapely.geometry import LineString, box

    q = model["fitted"] | hardware
    y = q["roller_y"]
    half = q["drum_half"]
    c = q["outlet"]
    # Reject any interference at the widest exposed chord, above deck level.
    edge = math.sqrt(2 * q["roller_radius"] * q["crown"] - q["crown"] ** 2)
    patch = box(c - half, y - edge, c + half, y + edge)
    return (
        y + edge < q["finish"]
        and y > edge
        and all(
            LineString(wall).distance(patch) > q["thickness"] / 2
            for wall in [model["outer"][name], model["inner"]]
        )
    )


def export_roller(model, name, hardware, root, filename="proposal.step"):
    import cadquery as cq

    from .guide_physics import profile

    q = model["fitted"] | hardware
    parts = []
    for pts in [model["outer"][name], model["inner"]]:
        outline = profile(pts, q["thickness"])
        xy = [(1000 * x, 1000 * y) for x, y in list(outline.exterior.coords)[:-1]]
        parts.append(cq.Workplane("XY").polyline(xy).close().extrude(q["height"] * 1000).val())
    R, h, x, y, z = [
        1000 * n
        for n in [
            q["roller_radius"],
            q["drum_half"],
            q["outlet"],
            q["roller_y"],
            q["crown"] - q["roller_radius"],
        ]
    ]
    roller = cq.Solid.makeCylinder(R, h * 2, (x - h, y, z), (1, 0, 0))
    if any(roller.distance(p) < 0.001 for p in parts):
        raise ValueError("Drum conflicts with the guide")
    model = cq.Compound.makeCompound([*parts, roller])
    dest = root / filename
    cq.exporters.export(model, str(dest))
    checked = cq.importers.importStep(str(dest)).val()
    if (
        not checked.isValid()
        or len(checked.Solids()) != 3
        or not math.isclose(model.Volume(), checked.Volume(), rel_tol=1e-5)
    ):
        raise ValueError("Invalid mechanical witness")
    return {
        "solids": 3,
        "min_wall_gap_mm": min(roller.distance(p) for p in parts),
        "drum_diameter_mm": 2 * R,
        "protrusion_mm": 1000 * q["crown"],
        "drum_center_mm": [x, y, z],
        "surface_target_m_s": q["roller_ratio"] * q["speed"],
        "nominal_rpm": q["roller_ratio"] * q["speed"] / q["roller_radius"] * 30 / math.pi,
        "torque_limit_nm": q["torque"],
    }


def optimize(cfg, root):
    from .spatial_movie import compare_video

    src, read = upstream(cfg.handle, {"transfer-3d"})
    model = read("model.json")
    central = model["fitted"]
    rng = np.random.default_rng(cfg.seed)
    s = model["settings"]
    names = list(model["outer"])
    choices = []
    # Stratify each continuous setting. Pair every proposed drive with all eligible wall profiles.
    grid = np.array(
        [
            (rng.permutation(cfg.candidates) + rng.random(cfg.candidates)) / cfg.candidates
            for _ in range(5)
        ]
    ).T
    bounds = np.array(
        [
            cfg.radius_range_mm,
            cfg.crown_range_mm,
            cfg.drum_position_d,
            cfg.speed_ratio_range,
            cfg.torque_range_nm,
        ]
    )
    for row in bounds[:, 0] + grid * (bounds[:, 1] - bounds[:, 0]):
        r, h, y, v, n = row
        hardware = {
            "roller_radius": r * 0.001,
            "crown": h * 0.001,
            "roller_y": y * central["diameter"],
            "roller_ratio": v,
            "torque": n,
        }
        if not all(mechanical_fit(model, k, hardware) for k in names):
            continue
        choices.append(hardware)
    if not choices:
        raise ValueError("No common roller envelope for these walls")
    tasks = [(k, h) for h in choices for k in names]
    screen = scenarios(model, 1, cfg.seed + 1, True, sorted({min(s["loads"]), max(s["loads"])}))
    results = evaluate(model, tasks, screen)

    def order(data):
        return (
            -sum(t["passed"] for t in data),
            sum(t["lost"] for t in data),
            mean(t["cost_s"] for t in data),
        )

    shortlist = sorted(range(len(tasks)), key=lambda i: order(results[i]))[: min(24, len(tasks))]
    further = scenarios(model, 3, cfg.seed + 2, True)
    advanced = evaluate(model, [tasks[i] for i in shortlist], further)
    best = shortlist[min(range(len(advanced)), key=lambda i: order(advanced[i]))]
    winner, hw = tasks[best]
    save(
        root,
        "candidates.json",
        [
            {"guide": name, **hardware, "selection": order(score0)}
            for (name, hardware), score0 in zip(tasks, results, strict=True)
        ],
    )
    save(
        root,
        "selection.json",
        {
            "shortlist": shortlist,
            "outcomes": [order(x) for x in advanced],
            "index": best,
            "guide": winner,
            "changes": hw,
        },
    )
    # Fresh simulated blocks, baseline and selected hardware on every guide.
    test = scenarios(model, cfg.pairs, cfg.seed + 3, True)
    designs = [(n, h) for h in [{}, hw] for n in names]
    coarse = evaluate(model, designs, test)
    fine = evaluate(model, designs, test, 2)
    save(
        root, "evaluation.json", {"cases": test, "designs": designs, "coarse": coarse, "fine": fine}
    )
    scores = []
    for (n, h), rough, refined in zip(designs, coarse, fine, strict=True):
        scores.append(
            {
                "design": n,
                "drive": "new" if h else "initial",
                **score(refined, test),
                "coarse_passed": score(rough, test)["passed"],
                "changed_runs": sum(
                    a["passed"] != b["passed"] for a, b in zip(rough, refined, strict=True)
                ),
                "paired": paired(fine[names.index(n)], refined, test),
            }
        )
    save(root, "scores.json", scores)
    comparisons = [
        {"against": k, "design": n, **paired(fine[len(names) + i], fine[len(names) + j], test)}
        for i, k in enumerate(names)
        for j, n in enumerate(names)
        if j > i
    ]
    save(root, "drive-pairs.json", comparisons)
    # Keep the original selection frozen while making the other CAD options inspectable.
    alternatives = {k: export_roller(model, k, hw, root, k + ".step") for k in names}
    save(root, "concepts.json", alternatives)
    sweep = []
    for crown in sorted(
        {0.0, hw["crown"], central["crown"], central["crown"] / 2, central["crown"] * 1.5}
    ):
        if crown >= central["roller_radius"]:
            continue
        altered = {"crown": crown}
        if not all(mechanical_fit(model, k, altered) for k in names):
            continue
        compared = evaluate(model, [(n, altered) for n in names], test, 2)
        sweep.append(
            {
                "crown_mm": 1000 * crown,
                "outcomes": {
                    k: score(x, test)["passed"] for k, x in zip(names, compared, strict=True)
                },
            }
        )
    controls = []
    for label, tune in [
        ("initial with slot", {"cutout": True}),
        ("revised with slot", hw | {"cutout": True}),
        ("revised with slot and zero target", hw | {"cutout": True, "roller_ratio": 0.0}),
        ("bed alone", {"crown": 0.0}),
    ]:
        curves = evaluate(model, [(k, tune) for k in names], test, 2)
        controls.append(
            {
                "label": label,
                "changes": tune,
                "values": {
                    k: {
                        "passed": sum(r["passed"] for r in rr),
                        "lost": sum(r["lost"] for r in rr),
                        "contact_s": sum(r["contact_s"][2] for r in rr),
                    }
                    for k, rr in zip(names, curves, strict=True)
                },
            }
        )
    save(root, "controls.json", controls)
    sample = next(
        i for i, t in enumerate(test) if t["layout"] == "line" and t["load"] == max(s["loads"])
    )
    cases = [
        case(model, k, test[sample], hw) | {"record": True, "dt": central["dt"] / 2} for k in names
    ]
    runs = solve(cases)
    if any(r["exits"] != fine[j + len(names)][sample]["exits"] for j, r in enumerate(runs)):
        raise ValueError("Redesign replay mismatch")
    save(root, "replay.json", {"cases": cases, "runs": runs})
    compare_video(
        root / "redesign.mp4", names, cases, runs, "Selected roller    /    first new block"
    )
    from .spatial_movie import compare_beds

    compare_beds(root, model, winner, hw, test[sample])
    return {
        "source_run": src["run"],
        "screened": len(tasks),
        "proposed_drums": cfg.candidates,
        "eligible_drums": len(choices),
        "selected_before_evaluation": winner,
        "cad": export_roller(model, winner, hw, root),
        "outcomes": [
            {
                k: r[k]
                for k in [
                    "design",
                    "drive",
                    "passed",
                    "pieces",
                    "lost",
                    "complete",
                    "runs",
                    "coarse_passed",
                    "changed_runs",
                    "time_s",
                ]
            }
            for r in scores
        ],
        "protrusion_only": sweep,
        "revised_pairs": comparisons,
        "controls": controls,
        "scope": "Simulated comparisons of nominal components. Roller axis and protrusion are assumed. STEP contains walls and roller only. Brackets, deck opening, power limits, shaft support, release geometry and manufacturing tolerance still need independent checks.",
    }
