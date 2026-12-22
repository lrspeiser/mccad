"""Two-match brownout cross-check. Keep contemporaneous replay and forecasting separate."""

import csv
import io

import numpy as np

# Fixed before the match comparison. Microsecond clocks throughout.
STEP = 10_000
LEAD = 100_000
END = 350_000
RESET = 1_000_000


def episodes(times, active, segments):
    """Debounce repeated positive samples. Require a quiet second before rearming."""
    indices = np.flatnonzero(active)
    if not len(indices):
        return indices
    breaks = (np.diff(times[indices]) > RESET) | (np.diff(segments[indices]) != 0)
    return indices[np.r_[True, breaks]]


def pair_events(actual, predictions, early, late):
    """Assign each onset at most once, scoring from the start of each alarm."""
    remaining = list(map(int, predictions))
    pairs = []
    for t in actual:
        choices = [p for p in remaining if early <= int(t) - p <= late]
        if choices:
            chosen = min(choices, key=lambda p: abs(int(t) - p))
            remaining.remove(chosen)
            pairs.append((int(t), chosen))
    return pairs, remaining


def segments(data):
    """The JVM supplies time-ordered change records in enabled intervals only."""
    if not len(data) or not np.isfinite(data).all():
        raise ValueError("Missing or non-finite telemetry")
    t = data[:, 0].astype(np.int64)
    if np.any(np.diff(t) <= 0):
        raise ValueError("Invalid telemetry timeline")
    cut = (np.diff(data[:, 1]) != 0) | (np.diff(t) > 100_000)
    return np.cumsum(np.r_[True, cut])


def windows(data):
    # t, period, measured V, supply A, brownout, fitted V, default V.
    # Resample each span by looking back only. Never interpolate through a disable.
    parts = []
    seg = segments(data)
    if seg[-1] > 1024:
        raise ValueError("Too many gaps in telemetry")
    for k, block in enumerate(np.split(data, np.flatnonzero(np.diff(seg)) + 1), start=1):
        t = block[:, 0].astype(np.int64)
        if t[-1] - t[0] < 600_000:
            continue
        grid = np.arange(t[0], t[-1] + 1, STEP)
        rows = block[np.searchsorted(t, grid, side="right") - 1]
        now = np.arange(20, len(grid) - END // STEP)
        if not len(now):
            continue
        # Only the two raw sensors are inputs. The target is a future voltage
        # minimum, never a feature. Flags are reserved for independent scoring.
        features = np.column_stack(
            [rows[now - lag, col] for col in (2, 3) for lag in (0, 2, 5, 10, 20)]
        )
        low = np.minimum.reduce(
            [rows[now + lag, 2] for lag in range(LEAD // STEP, END // STEP + 1)]
        )
        parts.append((grid[now], np.full(len(now), k), features, low))
    if not parts:
        raise ValueError("Insufficient continuous enabled data for a warning test")
    return tuple(np.concatenate(arrays) for arrays in zip(*parts, strict=True))


def forecast(train_x, train_y, test_x):
    # A fixed ridge penalty. Neither scaling nor fitting uses holdout statistics.
    mean = train_x.mean(0)
    scale = np.maximum(train_x.std(0), 1e-6)
    z = (train_x - mean) / scale
    beta = np.linalg.solve(z.T @ z + np.eye(z.shape[1]), z.T @ (train_y - train_y.mean()))
    return train_y.mean() + ((test_x - mean) / scale) @ beta


def quality(target, estimate):
    return round(float(np.mean(np.abs(target - estimate))), 3)


def assess(folder, data, logs, samples, index):
    t = data[:, 0].astype(np.int64)
    seg = segments(data)
    measured, load, flags, replay, default = data[:, 2:].T
    limit = logs[index]["threshold_v"]
    truth = episodes(t, flags > 0, seg)
    starts = t[truth]
    raw = np.flatnonzero((flags > 0) & np.r_[True, (flags[:-1] == 0) | (np.diff(seg) != 0)])
    actual_dips = episodes(t, measured < limit, seg)
    future_time, period, x, y = samples[index]
    _, _, fit_x, fit_y = samples[1 - index]
    ahead = forecast(fit_x, fit_y, x)

    def score(clock, periods, estimate, low, high):
        alarms = episodes(clock, estimate < limit, periods)
        # A disable or data gap also interrupts the event matching clock.
        matched = []
        other = []
        for k in np.union1d(seg[truth], periods[alarms]):
            pairs, unmatched = pair_events(
                starts[seg[truth] == k], clock[alarms[periods[alarms] == k]], low, high
            )
            matched.extend(pairs)
            other.extend(unmatched)
        return (
            {
                "hits": len(matched),
                "missed": len(starts) - len(matched),
                "false_alarms": len(other),
            },
            dict(matched),
            other,
        )

    direct, by_replay, extra = score(t, seg, replay, -100_000, 100_000)
    stock, _, _ = score(t, seg, default, -100_000, 100_000)
    warning, by_alarm, extras = score(future_time, period, ahead, LEAD, END)
    baseline, _, _ = score(future_time, period, x[:, 0], LEAD, END)
    first = None
    if len(truth):
        i = int(truth[0])
        stop = int(truth[1]) if len(truth) > 1 else len(t)
        final = i + np.flatnonzero((flags[i:stop] > 0) & (seg[i:stop] == seg[i]))[-1]
        eligible = ahead[
            (period == seg[i]) & (future_time >= t[i] - END) & (future_time <= t[i] - LEAD)
        ]
        first = {
            "lowest_forecast_in_warning_window_v": round(float(eligible.min()), 3)
            if len(eligible)
            else None,
            "onset_log_s": int(t[i]) / 1e6,
            "from_enable_s": round(float(t[i] - t[0]) / 1e6, 3),
            "through_last_positive_s": round(float(t[final] - t[i]) / 1e6, 3),
            "measured_at_onset_v": round(float(measured[i]), 3),
            "replay_at_onset_v": round(float(replay[i]), 3),
            "warning_lead_ms": (int(t[i]) - by_alarm[t[i]]) / 1000 if t[i] in by_alarm else None,
            "late_alarm_offsets_s": [
                round((a - int(t[i])) / 1e6, 3) for a in extras if t[i] <= a <= t[final]
            ],
        }
    name = "match-" + str(logs[index]["match"])
    with (folder / (name + "-events.csv")).open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["kind", "log_time_s", "replay_onset_s", "warning_s", "warning_lead_ms"])
        for v in starts:
            w.writerow(
                [
                    "flag",
                    v / 1e6,
                    by_replay[v] / 1e6 if v in by_replay else "",
                    by_alarm[v] / 1e6 if v in by_alarm else "",
                    (v - by_alarm[v]) / 1000 if v in by_alarm else "",
                ]
            )
        for v in extra:
            w.writerow(["unmatched_replay", "", v / 1e6, "", ""])
        for v in extras:
            w.writerow(["unmatched_warning", "", "", v / 1e6, ""])
    np.savetxt(
        folder / (name + "-forecast.csv"),
        np.column_stack([future_time / 1e6, x[:, 0], x[:, 5], ahead, y]),
        delimiter=",",
        fmt="%.6f",
        header="issue_s,latest_v,partial_load_a,forecast_min_v,observed_future_min_v",
        comments="",
    )
    np.savetxt(
        folder / (name + "-voltage.csv"),
        np.column_stack([t / 1e6, measured, load, flags, replay, default]),
        delimiter=",",
        fmt="%.6f",
        header="log_s,measured_v,partial_load_a,browned_out,replay_v,default_v",
        comments="",
    )
    # Plot local minima at their actual timestamps and keep every episode onset.
    marks = set(map(int, truth))
    draw = marks | {0, len(t) - 1}
    for group in np.split(
        np.arange(len(t)), np.flatnonzero((np.diff(t // 250000) != 0) | (np.diff(seg) != 0)) + 1
    ):
        draw.add(int(group[np.argmin(measured[group])]))
        draw.add(int(group[np.argmin(replay[group])]))
    with (folder / f"voltage-{index}.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["time_s", "period", "actual", "replay", "onset", "threshold_v"])
        for i in sorted(draw):
            w.writerow([t[i] / 1e6, seg[i], measured[i], replay[i], int(i in marks), limit])
    used = logs[1 - index]
    return {
        "checked_match": logs[index]["match"],
        "calibration_match": used["match"],
        "threshold_v": limit,
        "controller_episodes": len(starts),
        "first_episode": first,
        "alarm_times_s": sorted(a / 1e6 for a in [*by_alarm.values(), *extras]),
        "flag_rises": len(raw),
        "measured_dips": len(actual_dips),
        "measured_min_v": round(float(measured.min()), 3),
        "replay_min_v": round(float(replay.min()), 3),
        "default_min_v": round(float(default.min()), 3),
        "peak_partial_a": round(float(load.max()), 2),
        "fitted_mohm": used["effective_mohm"],
        "fitted_v": used["intercept_v"],
        "replay_mae_v": quality(measured, replay),
        "default_mae_v": quality(measured, default),
        "replay": direct,
        "default_replay": stock,
        "forecast": warning,
        "forecast_mae_v": quality(y, ahead),
        "persistence_mae_v": quality(y, x[:, 0]),
        "persistence": baseline,
        "enabled_s": round(float(np.sum(np.diff(t)[np.diff(seg) == 0]) / 1e6), 3),
        "gaps": int(np.sum((np.diff(t) > 100000) & (np.diff(data[:, 1]) == 0))),
        "pd_samples": logs[index]["pd_current_samples"],
    }


def compare(folder, lines, metadata):
    rows = np.loadtxt(io.StringIO("\n".join(lines)), delimiter=",", ndmin=2)
    if rows.shape[1] != 8 or len(rows) > 200000:
        raise ValueError("Invalid replay result")
    data = [rows[rows[:, 0] == k, 1:] for k in range(2)]
    samples = [windows(block) for block in data]
    results = [assess(folder, data[i], metadata["logs"], samples, i) for i in range(2)]
    count = sum(r["controller_episodes"] for r in results)
    hits = sum(r["forecast"]["hits"] for r in results)
    false = sum(r["forecast"]["false_alarms"] for r in results)
    late = sum(len((m["first_episode"] or {}).get("late_alarm_offsets_s", [])) for m in results)
    status = (
        f"{hits}/{count} warned in advance" if count else "No logged episodes to test detection"
    )
    return {
        "engine": "battery_sag",
        "title": "Brownout check",
        "presentation": "Outpace automatically shows this result in chat. Compare match voltages opens both interactive voltage traces, trip and warning markers. Show files opens local CSVs. One run covers both directions. Repeating cannot reveal additional data.",
        "summary": f"{status} · {false} unmatched alerts" + (f" ({late} late)" if late else ""),
        "version": "WPILib BatterySim 2026.2.1",
        "team": metadata["team"],
        "event": metadata["event"],
        "supply_channels": metadata["motors"],
        "matches": results,
        "scoring": "Each match tested on a fit from the other. Enabled only. Group positives within 1 s. Controller BrownedOut is truth. WPILib voltage crossings matched within ±100 ms are replay, never warnings. Separate ridge forecast from present and past voltage/current predicts minimum 100–350 ms ahead. Count first warning onset in that lead window. Unmatched alerts include late warnings during a trip cluster. Persistence holds current voltage.",
        "limits": "Logged motor supply currents cover part of the load. The fitted resistance includes unmeasured effects. This test cannot predict from CAD alone. Sensor delivery latency is unknown. No positive episodes means sensitivity is unknown. Two matches cannot certify protection.",
    }


def card(value, fields):
    summary = [value["summary"]]
    for m in value["matches"]:
        name = f"Match {m['checked_match']}"
        events = m["controller_episodes"]
        summary.append(
            f"{name} · {events} {'trip' if events == 1 else 'trips'} · {m['measured_min_v']:.2f} V low · {m['replay_min_v']:.2f} V simulated"
        )
        fields.extend(
            [
                (
                    name + " · replay",
                    f"Fit on {m['calibration_match']} · {m['replay_mae_v']:.2f} V mean absolute error · {m['replay']['hits']} matched · {m['replay']['false_alarms']} unmatched",
                ),
                (
                    name + " · warnings",
                    f"{m['forecast']['hits']} early · {m['forecast']['missed']} missed · {m['forecast']['false_alarms']} unmatched",
                ),
            ]
        )
        if episode := m["first_episode"]:
            when = episode["warning_lead_ms"]
            timing = f"{when:.0f} ms early" if when is not None else "No advance warning"
            if late := episode["late_alarm_offsets_s"]:
                timing += " · late " + ", ".join(f"+{s:.2f} s" for s in late[:4])
            fields.append(
                (
                    name + " · first trip",
                    f"{episode['measured_at_onset_v']:.2f} V measured · {episode['replay_at_onset_v']:.2f} V simulated · {timing}",
                )
            )
    fields.extend([("Scoring", value["scoring"]), ("Limitations", value["limits"])])
    return {
        "tool": "run_simulator",
        "topic": "inline",
        "title": value["title"],
        "summary": "\n".join(summary)[:220],
        "simulationRun": value["evidence"],
        "component": False,
        "limited": False,
        "fields": [{"label": key, "value": text} for key, text in fields],
    }
