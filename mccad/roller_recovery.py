"""Compare uninterrupted flow against explicitly imposed drive interventions."""

import csv
import json

import numpy as np

from .dynamic_studies import Compliance
from .experiments import upstream
from .roller_scene import Solver, assembly
from .roller_trials import make_samples, setup, summarize


def compact(root, name, value):
    (root / name).write_text(json.dumps(value, allow_nan=False, separators=(",", ":")))


def ledger(root, name, rows):
    with (root / name).open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def speed_fit(pairs):
    if not pairs:
        return {"source": "assumed", "gain": 1.0, "samples": 0}
    x, y = np.array(pairs).T
    gain = float(x @ y / (x @ x))
    if gain > 4:
        raise ValueError("Check speed measurement units")
    return {
        "source": "supplied",
        "gain": gain,
        "samples": len(x),
        "rmse_m_s": float(np.mean((gain * x - y) ** 2) ** 0.5),
    }


def match(row, gap, tol):
    return any(abs(b - a - gap) <= tol for a, b in row["resumed_intervals_s"])


def run_set(solver, base, configs, trials, refine, deadline):
    cases = [
        setup(base | overrides, {"walls": overrides.get("walls", [])}, t, refine)
        for overrides in configs
        for t in trials
    ]
    rows = solver.batch(cases)
    for row in rows:
        row.pop("trace")
        row["passed"] = sum(x is not None and x <= deadline for x in row["exits"])
        row["delivered"] = sum(x is not None for x in row["exits"])
        row["remaining"] = len(row["exits"]) - row["delivered"] - row["lost"]
        if row["remaining"] < 0 or any(
            a is not None and b is not None
            for a, b in zip(row["spill_s"], row["exits"], strict=True)
        ):
            raise ValueError("Inconsistent passage accounting")
    return [rows[i : i + len(trials)] for i in range(0, len(rows), len(trials))]


def check_start(solver, base, trials):
    cases = [setup(base | {"duration": base["dt"]}, {"walls": []}, t) for t in trials]
    rows = solver.batch(cases)
    ratio = max(r["max_indentation"] for r in rows)
    if ratio > 0.10:
        raise ValueError(
            f"Initial contact exceeds 10% compression ({ratio:.2%}). Move starting loads clear."
        )
    return ratio


def metrics(fine, coarse, trials, deadline, gap, tol):
    result = summarize(fine, trials, None, deadline)
    result.update(
        coarse_exits=sum(x["passed"] for x in coarse),
        changed_cases=sum(a["passed"] != b["passed"] for a, b in zip(fine, coarse, strict=True)),
        loaded_gaps=sum(x["gap_s"] >= gap for x in fine),
        matches=sum(match(x, gap, tol) for x in fine),
        stable_matches=sum(
            match(a, gap, tol) and match(b, gap, tol) for a, b in zip(fine, coarse, strict=True)
        ),
        clean_complete=sum(
            t["load"] == 1 and x["passed"] == 1 for t, x in zip(trials, fine, strict=True)
        ),
        clean_cases=sum(t["load"] == 1 for t in trials),
    )
    return result


def effects(control, arm, gap):
    """A lingering first load and a restart are distinct experimental outcomes."""
    paired_rows = list(zip(control, arm, strict=True))
    stalled = [
        (a, b) for a, b in paired_rows if a["gap_s"] >= gap and a["delivered"] and a["remaining"]
    ]
    return {
        "improved": sum(b["passed"] > a["passed"] for a, b in paired_rows),
        "regressed": sum(b["passed"] < a["passed"] for a, b in paired_rows),
        "new_losses": sum(b["lost"] > a["lost"] for a, b in paired_rows),
        "control_long_wait_with_exits_and_residue": len(stalled),
        "additional_exits_in_wait_cases": sum(b["delivered"] > a["delivered"] for a, b in stalled),
        "cleared_wait_cases": sum(b["delivered"] == len(b["exits"]) for _, b in stalled),
    }


def replays(solver, base, trials, configs, names, fine, index):
    trial = trials[index]
    cases = [setup(base | c, {"walls": c.get("walls", [])}, trial, 2, True) for c in configs]
    rows = solver.solve(cases)
    for group, r in zip(fine, rows, strict=True):
        if any(group[index][key] != r[key] for key in ("exits", "spill_s", "resumed_intervals_s")):
            raise ValueError("Replayed event differs from scored result")
    return {"index": index, "trial": trial, "names": names, "results": rows}


def evaluate(cfg, scene, gap, root):
    fit = speed_fit(cfg.drive_samples)
    base = scene["base"]
    trials = make_samples(cfg, base)
    for t in trials:
        t["speed"] *= fit["gain"]
    solver = Solver(scene["surfaces"])
    preload = check_start(solver, base, trials)
    configs = [{}] + [{"bank": base["bank"] | {"program": p.changes}} for p in cfg.programs]
    names = ["Continuous"] + [p.name for p in cfg.programs]
    coarse, fine = [run_set(solver, base, configs, trials, k, cfg.deadline_s) for k in (1, 2)]
    tol = cfg.tolerance_s
    scores = [
        {"name": name} | metrics(f, c, trials, cfg.deadline_s, gap, tol) | effects(fine[0], f, gap)
        for f, c, name in zip(fine, coarse, names, strict=True)
    ]
    differences = []
    for j, name in enumerate(names):
        for i, t in enumerate(trials):
            row = fine[j][i]
            differences.append(
                {
                    "program": name,
                    "index": i,
                    "block": t["pair"],
                    "layout": t["layout"],
                    "speed_m_s": t["speed"],
                    "load": t["load"],
                    "passed": row["passed"],
                    "lost": row["lost"],
                    "remaining": row["remaining"],
                    "resumed_gap_s": row["recovered_gap_s"],
                    "near": match(row, gap, tol),
                    "coarse_near": match(coarse[j][i], gap, tol),
                    "baseline_passed": fine[0][i]["passed"],
                }
            )
    ledger(root, "programs.csv", scores)
    ledger(root, "events.csv", differences)
    compact(root, "outcomes.json", {"trials": trials, "coarse": coarse, "fine": fine})

    # Prefer reproducible gaps. A long terminal stall can never win the recovery criterion.
    def rank(i):
        def cost(j):
            return min(
                (abs(b - a - gap) for a, b in fine[j][i]["resumed_intervals_s"]), default=1e6
            )

        return (not (match(fine[0][i], gap, tol) and match(coarse[0][i], gap, tol)), cost(0), i)

    closest = min(range(len(trials)), key=rank)
    choices = [
        (i, j)
        for j in range(1, len(names))
        for i in range(len(trials))
        if match(fine[j][i], gap, tol)
    ]
    contrast = min(
        choices,
        key=lambda p: (
            not match(coarse[p[1]][p[0]], gap, tol),
            fine[0][p[0]]["delivered"] >= fine[p[1]][p[0]]["delivered"],
            p[0],
        ),
        default=(closest, 0),
    )[0]
    indices = list(dict.fromkeys([closest, contrast]))
    clips = [replays(solver, base, trials, configs, names, fine, i) for i in indices]
    compact(root, "playback.json", clips)
    return {
        "scores": scores,
        "calibration": fit,
        "shown": indices,
        "max_start_compression": preload,
    }, clips


def recovery(cfg, root):
    from .roller_movies import observed, study_movie

    survey, reader = upstream(cfg.handle, {"roller-survey"})
    bank = reader("bank.json")
    event = None
    gap = cfg.gap_s
    if cfg.reference_handle:
        _, old = upstream(cfg.reference_handle, {"roller-compare"})
        summary = old("summary.json")
        event = summary.get("event")
        if (
            summary["survey"] != survey["run"]
            or not event
            or not event["previous_pulse"]
            or not event["next_pulse"]
        ):
            raise ValueError("Choose a signed comparison with this survey and a bounded event")
        gap = event["gap_s"]
        if cfg.track_handle:
            tr, track = upstream(cfg.track_handle, {"video-track"})
            if old("settings.json").get("track_handle_run") != tr["run"] or not event.get(
                "windows"
            ):
                raise ValueError("Supply the original registered track")
            observed(root, track, event)
    if not cfg.tolerance_s < gap < cfg.duration_s:
        raise ValueError("Target must exceed tolerance and fit within the run")
    material = cfg.material
    provenance = "assumed"
    if cfg.material_handle:
        _, read = upstream(cfg.material_handle, {"material-identify"})
        info = read("material.json")
        if abs(bank["diameter_mm"] - info["diameter_mm"]) > 0.001:
            raise ValueError("Incompatible product diameters")
        material = Compliance.model_validate(info["material"])
        provenance = info["provenance"]
    scene = assembly(cfg, bank, material)
    compact(root, "scene.json", scene)
    result, clips = evaluate(cfg, scene, gap, root)
    study_movie(root, scene, clips, gap)
    return result | {
        "source": bank["source"],
        "survey": survey["run"],
        "material": provenance,
        "event": event,
        "target_s": gap,
        "tolerance_s": cfg.tolerance_s,
        "wheels": scene["wheels"],
        "boundaries": scene["boundaries"],
        "scope": "Continuous is the sole unforced baseline. Timed changes test interventions. A matching gap is not evidence of its cause. Wheel envelopes and selected stationary tessellations approximate contact. The exit is a local center gate.",
    }


def replay(cfg, root):
    from types import SimpleNamespace

    from .roller_movies import study_movie
    from .roller_search import config

    meta, read = upstream(cfg.handle, {"roller-recovery"})
    info = read("summary.json")
    scene = read("scene.json")
    base = scene["base"]
    entries = [("Installed", {}, 0)]
    if cfg.design_handle:
        _, design = upstream(cfg.design_handle, {"roller-redesign"})
        result = design("summary.json")
        if result["baseline"] != meta["run"] or not result["finalists"]:
            raise ValueError("Use a related design with a CAD-clear finalist")
        name = cfg.candidate or result["lead"]
        if name not in result["finalists"]:
            raise ValueError("Select a CAD-clear finalist")
        row = next(x for x in design("search.json")["ranking"] if x["name"] == name)
        cases = design("validation.json")
        j = cases["keys"].index({"name": name, "shift_mm": 0.0})
        entries.append((name, config(SimpleNamespace(**design("settings.json")), base, row), j))
    else:
        if cfg.candidate:
            raise ValueError("Supply a guide study for a candidate")
        cases = read("outcomes.json")
    if cfg.index >= len(cases["trials"]):
        raise ValueError("Release index out of range")
    trial = cases["trials"][cfg.index]
    solver = Solver(scene["surfaces"])
    factors = [f for f in [1, 2, 4, 8] if base["duration"] * f / base["dt"] <= 120000]
    if len(factors) < 2:
        raise ValueError("No refinement within the step limit")
    gap = info["target_s"]
    tol = info["tolerance_s"]
    rows = []
    clips = []
    comparisons = []
    overrides = []
    for name, params, j in entries:
        inputs = [
            setup(base | params, {"walls": params.get("walls", [])}, trial, f, True)
            for f in factors
        ]
        outputs = solver.solve(inputs)
        for k, label in enumerate(["coarse", "fine"]):
            original = cases[label][j][cfg.index]
            if any(
                original[field] != outputs[k][field]
                for field in ("exits", "spill_s", "resumed_intervals_s")
            ):
                raise ValueError("Replay disagrees with the signed result")
        names = []
        for case, r in zip(inputs, outputs, strict=True):
            names.append(f"{case['dt'] * 1000:g} ms")
            rows.append(
                {
                    "name": name,
                    "step_ms": case["dt"] * 1000,
                    "exits_s": r["exits"],
                    "losses": r["lost"],
                    "loaded_intervals": r["resumed_intervals_s"],
                    "max_resumed_s": r["recovered_gap_s"],
                    "match": match(r, gap, tol),
                }
            )
        clips.append(
            {
                "index": cfg.index,
                "trial": trial,
                "names": names,
                "results": outputs,
                "title": name,
                "guide": params,
            }
        )
        comparisons.append(outputs)
        overrides.append(params)
    compact(root, "resolution.json", clips)
    ledger(root, "resolution.csv", rows)
    study_movie(root, scene, clips, gap, refinement=True)
    if cfg.design_handle:
        compare = [
            {
                "index": cfg.index,
                "trial": trial,
                "names": [e[0] for e in entries],
                "results": [r[k] for r in comparisons],
                "step_ms": base["dt"] * 1000 / factors[k],
            }
            for k in (1, -1)
            if k == 1 or len(factors) > 2
        ]
        study_movie(root, scene, compare, gap, overrides)
    return {
        "source": scene["source"],
        "index": cfg.index,
        "target_s": gap,
        "tolerance_s": tol,
        "scores": rows,
        "all_steps_match": {
            name: all(r["match"] for r in rows if r["name"] == name) for name, _, _ in entries
        },
        "scope": "Continuous drive. The coarse and half-step event times must reproduce the signed trial. Matching the target at one resolution cannot validate a mechanism.",
    }
