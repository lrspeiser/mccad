"""Power-source identification, concurrent-load replay and protected design search.

All times in seconds, currents in A, resistances in ohms. No product or logger
conventions belong here. Decoders supply a separate CSV for each independent run.
"""

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .power_study import END, LEAD, STEP, episodes, pair_events

DT = STEP / 1e6
TAU = 0.5
ID = re.compile(r"[a-zA-Z0-9_-]{1,32}")
REQUIRED = {"t_s", "segment", "bus_v", "limit_v", "trip"}
OPTIONS = {"source_id", "total_a", "pack_v"}


@dataclass
class Run:
    name: str
    source: str | None
    fields: tuple
    values: np.ndarray

    def __getitem__(self, key):
        return self.values[:, self.fields.index(key)]

    @property
    def groups(self):
        return [k for k in self.fields if k.startswith(("keep_", "flex_"))]


def read_run(path: Path):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 48_000_000:
        raise ValueError("Invalid power recording size")
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, strict=True)
        header = next(rows, [])
        if (
            len(header) > 40
            or len(set(header)) != len(header)
            or not (REQUIRED | {"run_id"}) <= set(header)
        ):
            raise ValueError(
                "Expected one run per file with run_id, t_s, segment, bus_v, limit_v, trip and load channels"
            )
        ix = header.index("run_id")
        sid = header.index("source_id") if "source_id" in header else None
        cols = [i for i in range(len(header)) if i not in (ix, sid)]
        fields = tuple(header[i] for i in cols)
        for k in fields:
            if k not in REQUIRED | OPTIONS and not re.fullmatch(
                r"(?:(?:keep|flex)_[a-zA-Z0-9_]{1,32}_a|metric_[a-zA-Z0-9_]{1,40})", k
            ):
                raise ValueError("Unexpected telemetry column")
        name = source = None
        vals = []
        for row in rows:
            if len(row) != len(header) or len(vals) >= 100000:
                raise ValueError("Invalid or oversized run")
            if not vals:
                name, source = row[ix], row[sid] if sid is not None else None
                if not ID.fullmatch(name) or (source is not None and not ID.fullmatch(source)):
                    raise ValueError("Use short alphanumeric run and source identifiers")
            if row[ix] != name or (sid is not None and row[sid] != source):
                raise ValueError("Multiple run or source identifiers in one file")
            vals.append(
                [
                    float("nan")
                    if not row[i] and header[i].startswith("metric_")
                    else float(row[i])
                    for i in cols
                ]
            )
    if len(vals) < 100:
        raise ValueError("Not enough telemetry")
    run = Run(name, source, fields, np.array(vals))
    if (
        not run.groups
        or any(not np.isfinite(run[k]).all() for k in fields if not k.startswith("metric_"))
        or np.nanmax(np.abs(run.values)) > 1e9
        or np.any(np.diff(run["t_s"]) <= 0)
        or np.any(np.diff(run["segment"]) < 0)
        or not np.isin(run["trip"], [0, 1]).all()
        or np.ptp(run["limit_v"])
        or run["limit_v"][0] <= 0
        or np.any(run["bus_v"] <= 0)
        or ("pack_v" in fields and ("total_a" not in fields or np.any(run["pack_v"] <= 0)))
    ):
        raise ValueError("Check limits, current groups, timing, pack measurements or flags")
    return run


def spans(group):
    return np.split(np.arange(len(group)), np.flatnonzero(np.diff(group)) + 1)


def smooth(values, groups):
    """One-pole polarization state, reset across discontinuities."""
    out = np.empty_like(values)
    alpha = 1 - np.exp(-DT / TAU)
    for ids in spans(groups):
        prev = values[ids[0]]
        for i in ids:
            prev += alpha * (values[i] - prev)
            out[i] = prev
    return out


@dataclass
class Series:
    run: Run
    t: np.ndarray
    segment: np.ndarray
    v: np.ndarray
    total: np.ndarray
    flex: np.ndarray
    lag: np.ndarray
    pack: np.ndarray | None
    truth: np.ndarray
    truth_seg: np.ndarray
    rows: np.ndarray
    raw_seg: np.ndarray


def resample(run):
    t = np.rint(run["t_s"] * 1e6).astype(np.int64)
    if np.any(np.diff(t) <= 0):
        raise ValueError("Telemetry requires distinct microsecond timestamps")
    seg = np.cumsum(np.r_[True, (np.diff(run["segment"]) != 0) | (np.diff(t) > 100000)])
    starts = episodes(t, run["trip"] > 0, seg)
    if seg[-1] > 1024 or np.sum(np.diff(t)[np.diff(seg) == 0]) > 900_000_000:
        raise ValueError("Run too long or fragmented")
    grid = np.concatenate([np.arange(t[b[0]], t[b[-1]] + 1, STEP) for b in spans(seg)])
    idx = np.searchsorted(t, grid, side="right") - 1
    group = seg[idx]
    total = run["total_a"] if "total_a" in run.fields else sum(run[k] for k in run.groups)
    flex = sum(
        (np.maximum(0, run[k]) for k in run.groups if k.startswith("flex_")),
        start=np.zeros_like(t, dtype=float),
    )
    total = total[idx]
    if len(grid) < 500 or np.ptp(total) < 1e-5:
        raise ValueError("Run needs a varying electrical load and five seconds of samples")
    return Series(
        run,
        grid,
        group,
        run["bus_v"][idx],
        total,
        flex[idx],
        smooth(total, group),
        run["pack_v"][idx] if "pack_v" in run.fields else None,
        t[starts],
        seg[starts],
        idx,
        seg,
    )


@dataclass(frozen=True)
class Circuit:
    emf: float
    series: float
    slow: float
    wire: float | None

    def info(self):
        return {
            "intercept_v": round(self.emf, 4),
            "fast_mohm": round(self.series * 1000, 4),
            "slow_mohm": round(self.slow * 1000, 4),
            "tau_s": TAU,
            "wire_mohm": None if self.wire is None else round(self.wire * 1000, 4),
        }

    def simulate(self, current, lag):
        return self.emf - (self.series + (self.wire or 0)) * current - self.slow * lag


def identify(training):
    """Constrained least squares. Only paired upstream sensing can isolate wire loss."""
    current = np.concatenate([s.total for s in training])
    lag = np.concatenate([s.lag for s in training])
    bus = np.concatenate([s.v for s in training])
    target = bus
    wire = None
    if all(s.pack is not None for s in training):
        target = np.concatenate([s.pack for s in training])
        wire = max(0, float(current @ (target - bus) / (current @ current)))
    best = None
    for a, b in ((True, True), (True, False), (False, True), (False, False)):
        x = np.column_stack([np.ones(len(bus)), -current * a, -lag * b])
        params = np.linalg.lstsq(x, target, rcond=None)[0]
        if min(params[1:]) < -1e-10 or params[0] <= 0:
            continue
        loss = float(np.mean((target - x @ params) ** 2))
        if best is None or loss < best[0]:
            best = (
                loss,
                Circuit(
                    float(params[0]), max(0.0, float(params[1])), max(0.0, float(params[2])), wire
                ),
            )
    if not best:
        raise ValueError("Unidentifiable source")
    return best[1]


def features(s):
    # Construct predictions independently of target availability. In particular
    # the final 350 ms still receive predictions, even without a complete label.
    offsets = np.arange(len(s.t))
    age = offsets - np.maximum.accumulate(
        np.where(np.r_[True, np.diff(s.segment) != 0], offsets, 0)
    )
    ids = offsets[age >= 20]
    if not len(ids):
        raise ValueError("Insufficient contiguous history")
    return ids, np.column_stack(
        [a[ids - k] for a in (s.v, s.total) for k in (0, 2, 5, 10, 20)]
        + [s.lag[ids], s.total[ids] - s.lag[ids]]
    )


def examples(s):
    ids, x = features(s)
    ok = ids + END // STEP < len(s.t)
    ok[ok] = s.segment[ids[ok]] == s.segment[ids[ok] + END // STEP]
    ids = ids[ok]
    if len(ids) < 150:
        raise ValueError("Insufficient forecasting examples")
    return x[ok], np.minimum.reduce(
        [s.v[ids + lag] for lag in range(LEAD // STEP, END // STEP + 1)]
    )


@dataclass(frozen=True)
class WarningModel:
    coef: np.ndarray
    offset: float
    cuts: np.ndarray
    correction: np.ndarray

    def predict(self, x):
        center = x @ self.coef + self.offset
        return center, center + self.correction[np.searchsorted(self.cuts, center)]

    def info(self):
        return {
            "coef": self.coef.tolist(),
            "offset": self.offset,
            "deciles": self.cuts.tolist(),
            "lower_tail": self.correction.tolist(),
        }


def warning_model(training):
    # Train and calibrate the lower-tail screen on development records only.
    x, y = (np.concatenate(z) for z in zip(*(examples(s) for s in training), strict=True))
    scale = np.maximum(1e-6, x.std(0))
    center = x.mean(0)
    z = (x - center) / scale
    coef = np.linalg.solve(z.T @ z + np.eye(x.shape[1]), z.T @ (y - y.mean())) / scale
    offset = float(y.mean() - center @ coef)
    predicted = x @ coef + offset
    cuts = np.quantile(predicted, np.arange(1, 10) / 10)
    bucket = np.searchsorted(cuts, predicted)
    err = y - predicted
    tail = [
        min(0.0, float(np.quantile(err[bucket == k] if np.sum(bucket == k) >= 50 else err, 0.05)))
        for k in range(10)
    ]
    return WarningModel(coef, offset, cuts, np.array(tail))


def score(s, ids, estimate):
    limit = s.run["limit_v"][0]
    t, seg = s.t[ids], s.segment[ids]
    low = estimate < limit
    sustained = low & np.r_[False, low[:-1] & (np.diff(seg) == 0)]
    alarms = episodes(t, sustained, seg)
    hits, miss = [], []
    for k in np.unique(seg[alarms]):
        pairs, other = pair_events(
            s.truth[s.truth_seg == k], t[alarms[seg[alarms] == k]], LEAD, END
        )
        hits.extend(pairs)
        miss.extend(other)
    report = {
        "hits": len(hits),
        "missed": len(s.truth) - len(hits),
        "unmatched": len(miss),
        "lead_ms": [(v - p) / 1000 for v, p in hits],
    }
    if len(s.truth):
        dt = s.truth[0] - t
        mask = (dt >= LEAD) & (dt <= END) & (seg == s.truth_seg[0])
        report["min_before_v"] = round(float(estimate[mask].min()), 4) if mask.any() else None
        report["alarm_offsets_s"] = [
            round(float(val - s.truth[0]) / 1e6, 4) for val in t[alarms][:12]
        ]
    return report, ids[alarms]


@dataclass(frozen=True)
class Option:
    label: str
    reduction: float = 0.0
    wire_reduction: float = 0.0
    delay: int = 0


def candidates(paired, flexible):
    options = [
        Option("As recorded"),
        Option("10% lower fast resistance", 0.1),
        Option("20% lower fast resistance", 0.2),
    ]
    if paired:
        options.extend(
            [
                Option("20% lower wiring resistance", wire_reduction=0.2),
                Option("20% lower source and wiring resistance", 0.2, 0.2),
            ]
        )
    if flexible:
        options.extend(
            [
                Option("Spread flexible loads by 100 ms", delay=10),
                Option("Spread flexible loads by 250 ms", delay=25),
            ]
        )
    return options


def spread(s, cap, delay):
    """FIFO current-time budget. Force overdue work, never cross a reset."""
    result = np.zeros_like(s.flex)
    shifted = unfinished = 0.0
    for ids in spans(s.segment):
        due = np.cumsum(s.flex[ids])
        done = 0.0
        for j, i in enumerate(ids):
            spare = max(0.0, cap - (s.total[i] - s.flex[i]))
            required = due[j - delay] if j >= delay else 0.0
            next_done = max(required, min(due[j], done + spare))
            result[i] = next_done - done
            shifted += max(s.flex[i] - max(spare - (due[j] - s.flex[i] - done), 0.0), 0.0)
            done = next_done
        unfinished += max(0.0, due[-1] - done)
    return result, shifted * DT, unfinished * DT


def response(s, circuit, plan, cap):
    base = circuit.simulate(s.total, s.lag)
    amps, lag = s.total, s.lag
    shifted = lost = 0.0
    if plan.delay:
        dispatched, shifted, lost = spread(s, cap, plan.delay)
        amps = s.total - s.flex + dispatched
        lag = smooth(amps, s.segment)
    series = circuit.series * (1 - plan.reduction) + (circuit.wire or 0) * (1 - plan.wire_reduction)
    change = circuit.emf - series * amps - circuit.slow * lag - base
    return base + change, change, shifted, lost


def choose(training, circuit, sources):
    cap = float(np.quantile(np.concatenate([s.total for s in training]), 0.8))
    options = candidates(
        circuit.wire is not None, any(k.startswith("flex_") for k in training[0].run.groups)
    )
    scores = []
    for item in options:
        floor = float("inf")
        lost = 0.0
        for s in training:
            _, delta, _, unfinished = response(s, sources.get(s.run.source, circuit), item, cap)
            floor = min(floor, float(np.min(s.v + delta) - s.run["limit_v"][0]))
            lost += unfinished
        scores.append(
            {
                "label": item.label,
                "dev_margin_v": round(floor, 4),
                "unfinished_as": round(lost, 4),
                "unchanged_schedule": not item.delay,
            }
        )
    # No changed timing, even for flexible loads, in the performance-preserving shortlist.
    selected = max(
        (i for i, p in enumerate(options) if not p.delay), key=lambda i: scores[i]["dev_margin_v"]
    )
    return options, selected, scores, cap


def freeze(training):
    model = warning_model(training)
    common = identify(training)
    sources = {
        name: identify([s for s in training if s.run.source == name])
        for name in sorted({s.run.source for s in training if s.run.source})
    }
    options, index, ranks, cap = choose(training, common, sources)
    record = {
        "training": [s.run.name for s in training],
        "circuit": common.info(),
        "by_source": {k: v.info() for k, v in sources.items()},
        "forecast": model.info(),
        "peak_cap_a": cap,
        "options": ranks,
        "choice": index,
    }
    record["model_id"] = hashlib.sha256(
        json.dumps(record, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    return model, common, sources, options, record


def test_run(folder, s, frozen, index):
    model, common, sources, options, record = frozen
    if s.run.name in record["training"]:
        raise ValueError("Cannot score a calibration recording")
    circuit = sources.get(s.run.source, common)
    limit = s.run["limit_v"][0]
    ids, x = features(s)
    center, lower = model.predict(x)
    point, point_indices = score(s, ids, center)
    risk, risk_indices = score(s, ids, lower)
    pred = circuit.simulate(s.total, s.lag)
    masks = []
    variants = []
    for option in options:
        _, delta, deferred, unfinished = response(s, circuit, option, record["peak_cap_a"])
        # Lift the observed trace by just the modeled delta. Do not erase
        # unexplained losses. This diagnostic never feeds the warning model.
        adjusted = s.v + delta
        masks.append(adjusted)
        variants.append(
            {
                "label": option.label,
                "low_v": round(float(adjusted.min()), 4),
                "below_s": round(float(np.sum(adjusted < limit) * DT), 3),
                "deferred_as": round(deferred, 3),
                "unfinished_as": round(unfinished, 4),
                "unchanged_schedule": not option.delay,
            }
        )
    chosen = record["choice"]
    scenario = masks[chosen]
    primary = np.full(len(s.t), np.nan)
    caution = primary.copy()
    primary[ids], caution[ids] = center, lower
    flag = np.zeros_like(s.t)
    flag[np.minimum(np.searchsorted(s.t, s.truth), len(flag) - 1)] = 1
    point_alert = np.zeros_like(flag)
    risk_alert = np.zeros_like(flag)
    point_alert[point_indices] = 1
    risk_alert[risk_indices] = 1
    # Always score from raw event timestamps. The chart is resampled.
    run = s.run
    event = None
    if len(s.truth):
        onset = s.truth[0]
        group = s.truth_seg[0]
        offset = s.t - onset
        pre = (offset >= -1_000_000) & (offset < 0) & (s.segment == group)
        post = (offset >= 0) & (offset < 1_000_000) & (s.segment == group)

        def summary(values):
            return [
                round(float(np.mean(values[m])), 3) if m.any() else None
                for m in (pre & np.isfinite(values), post & np.isfinite(values))
            ]

        event = {
            "log_s": int(onset) / 1e6,
            "from_start_s": (int(onset) - int(s.t[0])) / 1e6,
            "group_current_a": {k: summary(run[k][s.rows]) for k in run.groups},
            "observed_metrics": {
                k: summary(run[k][s.rows]) for k in run.fields if k.startswith("metric_")
            },
        }
    columns = [
        "t_s",
        "segment",
        "bus_v",
        "load_a",
        "replay_v",
        "forecast_v",
        "risk_v",
        "onset",
        "alarm",
        "risk_alarm",
    ]
    values = [
        s.t / 1e6,
        s.segment,
        s.v,
        s.total,
        pred,
        primary,
        caution,
        flag,
        point_alert,
        risk_alert,
    ]
    for i, trace in enumerate(masks):
        columns.append(f"scenario_{i}_v")
        values.append(trace)
    for k in run.fields:
        if k.startswith(("metric_", "keep_", "flex_")):
            columns.append(k)
            values.append(run[k][s.rows])
    np.savetxt(
        folder / f"power-{index}.csv",
        np.column_stack(values),
        delimiter=",",
        header=",".join(columns),
        comments="",
        fmt="%.6f",
    )
    # Keep extrema, all markers and the full lead window for interactive review.
    points = {0, len(s.t) - 1, *point_indices, *risk_indices, *np.flatnonzero(flag)}
    if event:
        points.update(np.flatnonzero(np.abs(offset) <= 1_000_000))
    for block in spans(
        np.cumsum(np.r_[True, (np.diff(s.t // 250000) != 0) | (np.diff(s.segment) != 0)])
    ):
        for trace in (s.v, scenario, caution):
            points.add(block[np.argmin(trace[block])])
    plot = np.column_stack(
        [
            (s.t - s.t[0]) / 1e6,
            s.segment,
            s.v,
            primary,
            caution,
            scenario,
            flag,
            point_alert,
            risk_alert,
        ]
    )
    np.savetxt(folder / f"plot-{index}.csv", plot[sorted(points)], delimiter=",", fmt="%.6f")
    # Diagnostic only. A series loss correction cannot restore a positive
    # voltage deficit when measured net current is zero or negative.
    below = s.v < limit
    unsupported = below & (s.total <= 0)
    deficit = np.maximum(limit - s.v, 0)
    diagnostic = {
        "deficit_v": round(float(deficit.max()), 4),
        "chosen_deficit_v": round(max(0.0, float(limit - scenario.min())), 4),
        "below_with_nonpositive_current_s": round(float(np.sum(unsupported) * DT), 3),
        "minimizing_current_a": round(float(s.total[np.argmin(scenario)]), 3),
        "observed_performance_verified": False,
    }
    if event:
        diagnostic["at_onset_v"] = round(
            float(run["bus_v"][np.searchsorted(np.rint(run["t_s"] * 1e6), s.truth[0])]), 4
        )
    return {
        "name": run.name,
        "screen": diagnostic,
        "limit_v": float(limit),
        "source_model": circuit.info(),
        "source_specific": run.source in sources,
        "enabled_s": round(float((len(s.t) - s.segment[-1]) * DT), 2),
        "min_v": round(float(run["bus_v"].min()), 4),
        "sampled_low_v": variants[0]["low_v"],
        "replay_min_v": round(float(pred.min()), 4),
        "replay_mae_v": round(float(np.mean(np.abs(pred - s.v))), 4),
        "episodes": len(s.truth),
        "point": point,
        "risk": risk,
        "first": event,
        "choice": chosen,
        "variants": variants,
        "model_id": record["model_id"],
    }


def study(folder, runs, reserve):
    names = [run.name for run in runs]
    if len(set(names)) != len(runs) or not 4 <= len(runs) <= 16 or reserve not in names:
        raise ValueError("Provide 4–16 distinct runs and the exact reserved run_id")
    if len({r.fields for r in runs}) != 1:
        raise ValueError("Use matching telemetry channels and units")
    # Never fit even a validation fold on the reserved run.
    development = [resample(r) for r in runs if r.name != reserve]
    final = freeze(development)
    models = [final[-1]]
    results = []
    for i, s in enumerate(development, 1):
        frozen = freeze([r for r in development if r is not s])
        models.append(frozen[-1])
        results.append(test_run(folder, s, frozen, i))
    (folder / "models.json").write_text(json.dumps(models, allow_nan=False, indent=2))
    held = resample(runs[names.index(reserve)])
    results.insert(0, test_run(folder, held, final, 0))
    first = results[0]
    # Diagnostics only, once all folds have been locked and scored. Never
    # describe a run-level effective resistance as a particular battery.
    diagnostics = {s.run.name: identify([s]).info() for s in development}
    (folder / "calibration.json").write_text(json.dumps(diagnostics, indent=2))
    report = {"runs": results}
    (folder / "review.json").write_text(json.dumps(report, allow_nan=False))

    def totals(key, subset):
        return {
            field: sum(r[key][field] for r in subset) for field in ("hits", "missed", "unmatched")
        }

    source_note = (
        "Source IDs available."
        if held.run.source
        else "No physical source IDs. Estimates apply to the combined system."
    )
    current = (
        "Total current measured."
        if "total_a" in held.run.fields
        else "Partial branch currents only."
    )
    wire = (
        "Separate wire estimate."
        if held.pack is not None
        else "No independent wiring measurement. Cable and source losses cannot be separated."
    )
    return {
        "engine": "power_design",
        "title": "Power design",
        "version": "Dynamic source and load model 1",
        "reserve": reserve,
        "training": models[0]["training"],
        "model_id": first["model_id"],
        "source_model": first["source_model"],
        "calibration_range_mohm": [
            min(v["fast_mohm"] for v in diagnostics.values()),
            max(v["fast_mohm"] for v in diagnostics.values()),
        ],
        "source_specific": first["source_specific"],
        "protected": [k for k in held.run.groups if k.startswith("keep_")],
        "flexible": [k for k in held.run.groups if k.startswith("flex_")],
        "interpretation": "Voltage benefit scales with logged current and can reverse at negative values. Below-limit samples with no net positive current indicate that lower fast resistance alone cannot explain or remove the shortfall in this replay. Do not infer a physical cause. Compare target tracking and throughput on hardware under identical loads before accepting a design.",
        "limits": f"{source_note} {current} {wire} Sampled sensitivity tests hold other voltage losses fixed. Unchanged requests do not establish unchanged physical performance. No hardware changes.",
        "runs": len(results),
        "enabled_s": round(sum(r["enabled_s"] for r in results), 2),
        "episodes": sum(r["episodes"] for r in results),
        "point": totals("point", results),
        "risk": totals("risk", results),
        "held": first,
        "control_runs": [
            {
                "name": r["name"],
                "low_v": r["min_v"],
                "episodes": r["episodes"],
                "warnings": r["point"]["unmatched"],
                "risk_alerts": r["risk"]["unmatched"],
            }
            for r in results[1:]
        ],
        "design_screen": models[0]["options"],
        "peak_cap_a": round(models[0]["peak_cap_a"], 2),
        "scoring": "Each other run tested on remaining development runs only. Predict the 100–350 ms minimum from past and present voltage and current. Point forecast and lower 5% training residual by prediction decile are separate. A risk alert is not a predicted trip. Two consecutive 10 ms estimates below limit required. One second reset. First onset only per cluster. Unmatched includes late alerts. Currents and metrics compare one second before versus after first onset.",
        "optimization": "Maximize worst development voltage margin among unchanged schedules. Fast resistance includes all unresolved losses. Scenario voltages apply modeled differences to the measured 10 ms replay, not forecasts. Timing candidates cap aggregate demand at development p80 by deferring flexible branches only. Check charge backlog. No measured counterfactual speed or throughput.",
        "presentation": "Review power study opens all runs, options, telemetry and local CSVs in chat. No rerun needed. Onset metrics are measured observations, not estimates for altered designs.",
    }


def card(value, fields):
    held = value["held"]
    p, r = held["point"], held["risk"]
    choice = held["variants"][held["choice"]]
    statement = (
        f"{p['hits']}/{held['episodes']} predicted · {r['hits']} early risk alerts"
        if held["episodes"]
        else "No trip recorded in reserved run"
    )
    model = held["source_model"]
    wire = "unresolved" if model["wire_mohm"] is None else f"{model['wire_mohm']:.2f} mΩ"
    fields.append(
        (
            "Source model",
            f"{model['intercept_v']:.2f} V intercept · {model['fast_mohm']:.2f} mΩ fast · {model['slow_mohm']:.2f} mΩ slow · wiring {wire}",
        )
    )
    if held["episodes"]:
        if p["min_before_v"] is not None:
            fields.append(
                (
                    "Before first trip",
                    f"Forecast {p['min_before_v']:.2f} V · risk estimate {r['min_before_v']:.2f} V · limit {held['limit_v']:.2f} V",
                )
            )
        for name, values in held["first"]["observed_metrics"].items():
            if None not in values:
                fields.append(
                    (
                        name.removeprefix("metric_").replace("_", " "),
                        f"{values[0]:.2f} → {values[1]:.2f} · measured 1 s before and after",
                    )
                )
        if held["screen"]["below_with_nonpositive_current_s"]:
            fields.append(("Model check", value["interpretation"]))
    fields.extend(
        [
            ("Protection", ", ".join(value["protected"]) or "None specified"),
            ("Data limits", value["limits"]),
            ("Timing", value["scoring"]),
            ("Design", value["optimization"]),
        ]
    )
    return {
        "tool": "run_simulator",
        "topic": "inline",
        "title": value["title"],
        "summary": f"Run {held['name']} held out · {statement}\n{value['runs']} runs · {value['risk']['unmatched']} unmatched risk alerts\n{choice['label']} · {choice['low_v']:.2f} V estimated low",
        "simulationRun": value["evidence"],
        "component": False,
        "limited": False,
        "fields": [{"label": k, "value": v} for k, v in fields],
    }
