"""Paired discrete flow trials. The search and holdout random streams are disjoint."""

import math

import numpy as np

from .goal_model import SERVICE, STAGES, architectures, decompose, screen

DT = 0.0625
VERSION = "discrete-flow.v2"


def simulate(m, rows, seed, trials, *, partition=0, trace=False, dt=DT):
    """Backpressure at both finite buffers. Sub-tick service credit never banks at idle."""
    steps = round(m.duration / dt)
    collect = round(m.collect_s / dt)
    start = steps - round(m.deliver_s / dt)
    rng = np.random.default_rng([seed, partition])
    shape = (len(rows), trials)
    cap = np.array([r["parts"]["storage"]["capacity"] for r in rows])[:, None]
    raw = np.full(shape, m.preload if m.mode == "burst" else 0, dtype=np.int32)
    ready = np.zeros_like(raw)
    exits = np.zeros_like(raw)
    arrivals = raw.copy()
    credit = np.zeros((3, *shape))
    samples = rng.uniform(1 - m.speed_spread, 1, (3, 1, trials))
    defs = [[row["parts"][s] for row in rows] for s in SERVICE]

    def column(k):
        return np.array([[p[k] for p in group] for group in defs])[:, :, None]

    lanes = column("lanes")
    rate = column("rate") * samples * dt
    risk = 1 - np.exp(-column("stops_per_min") * dt / 60)
    recovery = np.ceil(column("recovery_s") / dt).astype(np.int32)
    active = np.arange(4)[None, None, None, :] < lanes[:, :, :, None]
    down = np.zeros((3, *shape, 4), dtype=np.int32)
    stops = np.zeros(shape, dtype=np.int32)
    failures = bool(np.any((risk > 0) & (recovery > 0)))
    trace_rows = []
    for tick in range(steps):
        taking = m.mode == "continuous" or (m.mode == "cycle" and tick < collect)
        moving = tick >= start
        live = lanes
        if failures:
            run = np.stack(
                (
                    taking & (raw < cap),
                    moving & (raw > 0) & (ready < m.staging_slots),
                    moving & (ready > 0),
                )
            )
            # Same shock per phase/trial/lane across architectures and counterfactuals.
            hits = (
                (rng.random((3, 1, trials, 4)) < risk[..., None])
                & active
                & (down == 0)
                & run[..., None]
                & (recovery[..., None] > 0)
            )
            stops += hits.sum(axis=(0, 3), dtype=np.int32)
            down = np.where(hits, recovery[..., None], down)
            live = lanes - (down > 0).sum(axis=3)
            np.maximum(down - 1, 0, out=down)
        work = rate * live
        work[0] = np.minimum(work[0], m.supply_per_s * dt)
        credit += work
        possible = np.floor(credit + 1e-10).astype(np.int32)
        # Drain before filling. One minimum tick per handoff, no same-tick transit.
        out = np.minimum(ready, possible[2]) if moving else 0
        exits += out
        ready -= out
        blocked = (raw == 0) | (ready >= m.staging_slots)
        mid = np.minimum(np.minimum(raw, m.staging_slots - ready), possible[1]) if moving else 0
        ready += mid
        raw -= mid
        into = np.minimum(cap - raw, possible[0]) if taking else 0
        arrivals += into
        raw += into
        credit -= possible
        credit[0] *= (raw < cap) & taking
        credit[1] *= (~blocked) & (raw > 0) & (ready < m.staging_slots) & moving
        credit[2] *= (ready - mid > 0) & moving
        if trace:
            trace_rows.append(
                [
                    round((tick + 1) * dt, 6),
                    *[int(v[0, 0]) for v in (arrivals, raw, ready, exits, stops)],
                ]
            )
    if not np.array_equal(arrivals, raw + ready + exits):
        raise ArithmeticError("Inventory balance failed")
    return exits * m.yield_fraction / m.duration, stops, trace_rows


def metrics(scores, stops):
    return {
        "mean": round(float(np.mean(scores)), 6),
        "lower_decile": round(float(np.quantile(scores, 0.1, method="lower")), 6),
        "zero_fraction": round(float(np.mean(scores == 0)), 5),
        "stops_per_run": round(float(np.mean(stops)), 5),
    }


def tests_for(row, m):
    """Single changes isolate local leverage. These probes can exceed resource caps."""
    tests = [("baseline", row)]
    for s in STAGES:
        if s == "inlet" and m.mode == "burst":
            continue
        p = row["parts"][s]
        if s == "storage":
            if m.mode == "burst":
                continue
            change = {"capacity": math.ceil(p["capacity"] * 1.25)}
        else:
            change = {"rate": p["rate"] * 1.25}
        tests.append((s, {**row, "parts": {**row["parts"], s: {**p, **change}}}))
    tests.append(
        (
            "no_stops",
            {**row, "parts": {s: {**p, "stops_per_min": 0} for s, p in row["parts"].items()}},
        )
    )
    return tests


def diagnose(g, row):
    tests = tests_for(row, g.mission)
    scores, _, trace = simulate(
        g.mission, [r for _, r in tests], g.seed, g.trials, partition=2, trace=True
    )
    delta = [
        {"change": k, "delta_per_s": round(float(np.mean(s - scores[0])), 6)}
        for (k, _), s in zip(tests[1:], scores[1:], strict=True)
    ]
    delta.sort(key=lambda x: -x["delta_per_s"])
    biggest = delta[0]["delta_per_s"]
    levers = [d["change"] for d in delta if d["delta_per_s"] == biggest and biggest > 0]
    return {
        "levers": levers,
        "changes": delta,
        "baseline_mean": round(float(np.mean(scores[0])), 6),
        "protocol": "Paired mean change for +25% rate, +25% storage rounded up, or eliminating stops. Diagnostic only, caps relaxed.",
        "next_test": (
            "Measure "
            + ", ".join(levers)
            + " against the same input sequence and check resource limits."
            if levers
            else "No single improvement resolved the limit. Vary supply, timing and pairs of stages together."
        ),
    }, trace


def shortlist(rows, budget, order):
    """Reserve a place per module family before filling remaining slots by score."""
    ranked = sorted(rows, key=order)
    chosen = []
    rest = []
    seen = set()
    for r in ranked:
        key = tuple(p["index"] for p in r["parts"].values())
        if key in seen:
            rest.append(r)
        else:
            chosen.append(r)
            seen.add(key)
    return (chosen + rest)[:budget]


def optimize(g):
    rows = architectures(g)
    m = g.mission
    summary = {
        **screen(rows),
        "model": VERSION,
        "title": g.title,
        "item": g.item,
        "objective": m.objective,
        "mode": m.mode,
        "duration_s": m.duration,
        "mission": m.model_dump(),
        "step_s": DT,
        "step_warning": False,
        "target_per_s": m.target_per_s,
        "assumptions": g.assumptions,
        "limits": g.limits.model_dump(exclude_none=True),
        "status": "infeasible",
        "simulated": 0,
        "trial_count": 0,
        "finalists": [],
        "decision": None,
        "diagnosis": None,
        "target_met": None,
        "scope": "Assumed capacities. Independent lane outages, shared queues and expected yield. No contact physics or hardware qualification.",
    }
    details = {"plan": decompose(g), "trace": [], "rows": rows, "trials": {}}
    eligible = [r for r in rows if not r["rejected"]]
    if not eligible:
        return summary, details
    budget = min(768, max(24, int(2500000 / (g.trials * m.duration / DT))))
    if g.simulation_limit is not None:
        budget = min(g.simulation_limit, int(25000000 / (g.trials * m.duration / DT)))
    pool = shortlist(eligible, budget, lambda r: (-r["ideal_per_s"], r["totals"]["cost"], r["id"]))
    scores, stops, _ = simulate(m, pool, g.seed, g.trials)
    for r, s, j in zip(pool, scores, stops, strict=True):
        r["screen"] = metrics(s, j)

    def order(r):
        v = r["screen"]
        return (
            -v[m.objective],
            -v["mean"],
            -v["lower_decile"],
            r["totals"]["cost"],
            r["totals"]["mass_kg"],
            r["id"],
        )

    # Lock the proposed design before scoring fresh scenarios. Never tune it on the holdout.
    final = shortlist(pool, g.finalists, order)
    scores, stops, _ = simulate(m, final, g.seed, g.trials, partition=1)
    for r, s, j in zip(final, scores, stops, strict=True):
        r["holdout"] = metrics(s, j)
        details["trials"][r["id"]] = {"per_s": s.tolist(), "stops": j.tolist()}
    # A second grid tests the sensitivity of the selected family to batching at handoffs.
    # The jitter draw is shared. Per-tick stop draws differ, so this is a robustness check.
    finer, _, _ = simulate(m, final, g.seed, g.trials, partition=1, dt=DT / 2)
    for r, s in zip(final, finer, strict=True):
        r["half_step_mean"] = round(float(np.mean(s)), 6)
    chosen = final[0]
    best = max(r["holdout"][m.objective] for r in final)
    result = chosen["holdout"][m.objective]
    stable = result == best
    diag, details["trace"] = diagnose(g, chosen)
    summary.update(
        simulated=len(pool),
        step_warning=abs(chosen["half_step_mean"] - chosen["holdout"]["mean"])
        > max(0.01, chosen["holdout"]["mean"] * 0.05),
        half_step_s=DT / 2,
        resolution_trials=len(final) * g.trials,
        diagnostic_trials=len(tests_for(chosen, m)) * g.trials,
        trials_per_design=g.trials,
        trial_count=(len(pool) + len(final)) * g.trials,
        status="no_output" if best == 0 else ("provisional" if stable else "ranking_changed"),
        decision=chosen["id"],
        diagnosis=diag,
        target_met=None if m.target_per_s is None else result >= m.target_per_s,
        finalists=[{k: v for k, v in r.items() if k not in {"parts", "rejected"}} for r in final],
        holdout_leaders=[r["id"] for r in final if r["holdout"][m.objective] == best],
    )
    return summary, details
