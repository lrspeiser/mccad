"""Align a logger and a camera with a measured clock transform. Never bridge dropouts."""

import math
from bisect import bisect_right
from itertools import pairwise
from statistics import mean

import cv2 as cv
import numpy as np

from .experiments import upstream
from .packages import save
from .video import Clip, path
from .video_events import runs
from .video_frames import frames, probe, writer
from .video_render import BG, INK, MUTED, ORANGE, TEAL, WHITE, clock, point, text


def align(cfg, times):
    x = np.array([c.video_s for c in cfg.ties])
    y = np.array([c.log_s for c in cfg.ties])
    if any(np.diff(x) <= 0) or any(np.diff(y) <= 0):
        raise ValueError("Supply increasing clock pairs")
    if len(x) == 1:
        rate = 1.0
        offset = float(y[0] - x[0])
    else:
        rate = float(((x - x.mean()) @ (y - y.mean())) / ((x - x.mean()) @ (x - x.mean())))
        offset = float(y.mean() - rate * x.mean())
    residual = float(max(abs(x * rate + offset - y)))
    if not 0.9 <= rate <= 1.1 or residual > cfg.time_error_s:
        raise ValueError("Clock drift or residual exceeds tolerance")
    ts = [s.t for s in cfg.samples]
    if any(b <= a for a, b in pairwise(ts)):
        raise ValueError("Log timestamps must increase")
    samples = []
    for t in times:
        tlog = rate * t + offset
        idx = bisect_right(ts, tlog + 1e-8) - 1
        row = {"t": t, "log_s": tlog, "state": "unknown"}
        samples.append(row)
        if idx < 0:
            continue
        a = cfg.samples[idx]
        if abs(tlog - a.t) < 1e-8:
            v, c = a.speed, a.current_a
        else:
            if idx + 1 >= len(ts) or ts[idx + 1] - a.t > cfg.max_gap_s + 1e-8:
                continue
            b = cfg.samples[idx + 1]
            f = (tlog - a.t) / (b.t - a.t)
            v = a.speed + (b.speed - a.speed) * f
            c = a.current_a + (b.current_a - a.current_a) * f
        if abs(a.command) < cfg.active_min:
            state = "inactive"
        elif abs(v) > cfg.slow_max:
            state = "moving"
        elif c >= cfg.high_current_a:
            state = "slow with high current"
        else:
            state = "slow"
        row.update(command=a.command, speed=v, current_a=c, state=state)
    return {"rate": rate, "offset_s": offset, "max_residual_s": residual, "ties": len(x)}, samples


def sync(cfg, root):
    src, read = upstream(cfg.handle, {"video-rig", "video-track"})
    info = read("info.json")
    rig = src["variant"] == "video-rig"
    settings = read("settings.json" if rig else "request.json")
    clip = path(Clip.model_validate(settings["clip"]))
    rows = read("poses.json" if rig else "observations.json")
    channels = {b["name"] for b in settings["bodies" if rig else "zones"]}
    if cfg.channel not in channels:
        raise ValueError("Select a named body or observation zone")
    fps = info["fps"]
    i, j = 0, len(rows)
    if cfg.window:
        if cfg.window.start_s < info["start_s"] or cfg.window.end_s > info["end_s"] + 0.001:
            raise ValueError("Window outside analysis")
        i, j = [
            math.ceil((s - info["start_s"]) * fps - 1e-7)
            for s in (cfg.window.start_s, cfg.window.end_s)
        ]
    j = min(j, len(rows))
    if not 2 <= j - i <= 4800:
        raise ValueError("Choose 2 to 4800 samples")
    start = info["start_s"] + i / fps
    rows = rows[i:j]
    calibration, data = align(cfg, [start + k / fps for k in range(len(rows))])
    errors = []
    for k, (r, d) in enumerate(zip(rows, data, strict=True)):
        if rig:
            b = r["bodies"].get(cfg.channel)
            d["visible"] = bool(b)
            if b:
                d["angle_deg"] = b["relative_deg"]
                if k and data[k - 1]["visible"] and cfg.speed_unit in {"deg/s", "rpm"}:
                    rate = math.remainder(d["angle_deg"] - data[k - 1]["angle_deg"], 360) * fps
                    d["image_speed"] = rate / (6 if cfg.speed_unit == "rpm" else 1)
                    if "speed" in d:
                        errors.append(abs(d["image_speed"] - d["speed"]))
        else:
            d["coverage"] = r["zones"][cfg.channel]
            d["visible"] = d["coverage"] is not None
    intervals = []
    for name in ["slow with high current", "slow", "unknown", "inactive"]:
        for a, b in runs(r["state"] == name for r in data):
            intervals.append(
                {
                    "state": name,
                    "start_s": start + a / fps,
                    "end_s": min(info["end_s"], start + b / fps),
                    "visible_samples": sum(r["visible"] for r in data[a:b]),
                    "samples": b - a,
                }
            )
    summary = {
        "source_run": src["run"],
        "clock": calibration,
        "provenance": cfg.provenance,
        "samples": len(data),
        "log_unknown": sum(d["state"] == "unknown" for d in data),
        "image_unknown": sum(not d["visible"] for d in data),
        "interval_count": len(intervals),
        "longest": sorted(intervals, key=lambda x: -x["samples"])[:6],
        "speed_mae": mean(errors) if errors else None,
        "compared_samples": len(errors),
        "speed_unit": cfg.speed_unit,
        "scope": "Commands held to next sample, speed and current interpolated across short gaps only. One tie assumes zero drift. Threshold flags do not establish overload or a jam. Use matching joint units, axis and gearing.",
    }
    save(root, "aligned.json", data)
    save(root, "review.json", {"intervals": intervals, "summary": summary})
    render(clip, root, info, start, rows, data, settings, cfg, rig)
    return summary


def render(clip, root, info, start, rows, data, settings, cfg, rig):
    fps = info["fps"]
    template = np.full((792, 1440, 3), BG, np.uint8)
    template[:108] = INK
    text(template, "Outpace     /     VIDEO + TELEMETRY", 38, 49, 29, WHITE, 740, True)
    text(
        template,
        f"{cfg.channel}     /     {cfg.provenance.upper()} LOG",
        38,
        87,
        22,
        (149, 227, 192),
        810,
    )
    charts = [
        ("command", "Command"),
        ("speed", "Speed  " + cfg.speed_unit),
        ("current_a", "Current  A"),
    ]
    for j, (key, title) in enumerate(charts):
        y = 328 + 139 * j
        text(template, title, 815, y, 21, INK, 350, True)
        cv.rectangle(template, (814, y + 16), (1396, y + 100), WHITE, -1)
        values = [d[key] for d in data if key in d]
        lo, hi = min([0, *values]), max([0, *values])

        def xy(i, v, y=y, lo=lo, hi=hi):
            return 815 + round(i * 580 / (len(data) - 1)), y + 95 - round(
                74 * (v - lo) / max(1e-9, hi - lo)
            )

        for i, (a, b) in enumerate(pairwise(data)):
            if key in a and key in b:
                cv.line(template, xy(i, a[key]), xy(i + 1, b[key]), TEAL, 2, cv.LINE_AA)
    count = 0
    with writer(root / "signals.mp4", 1440, 792, fps) as stream:
        for k, im in enumerate(frames(clip, info, start, len(rows) / fps, fps)):
            if k >= len(rows):
                break
            frame = template.copy()
            r, d = rows[k], data[k]
            im = im.copy()
            if d["visible"]:
                if rig:
                    marks = r["bodies"][cfg.channel]["marks_px"]
                    cv.arrowedLine(
                        im, *np.int32(np.round(marks)), INK, 3, cv.LINE_AA, tipLength=0.11
                    )
                else:
                    x, y, u, v = next(
                        z["box"] for z in settings["zones"] if z["name"] == cfg.channel
                    )
                    cv.polylines(
                        im,
                        [
                            np.int32(
                                [
                                    point(np.array(r["matrix"]), p)
                                    for p in [[x, y], [x, v], [u, v], [u, y]]
                                ]
                            )
                        ],
                        True,
                        TEAL,
                        3,
                    )
            h, w = im.shape[:2]
            scale = min(748 / w, 620 / h)
            pic = cv.resize(im, (round(w * scale), round(h * scale)))
            h, w = pic.shape[:2]
            y = 140 + (620 - h) // 2
            x = 18 + (748 - w) // 2
            frame[y : y + h, x : x + w] = pic
            text(frame, clock(d["t"]), 1178, 70, 34, WHITE, 236, True)
            state = d["state"]
            text(
                frame, state.upper(), 815, 185, 31, TEAL if state == "moving" else ORANGE, 568, True
            )
            visual = "Visual target unavailable"
            if d["visible"]:
                visual = (
                    f"Observed angle    {d['angle_deg']:+.1f} deg"
                    if rig
                    else f"Target coverage    {100 * d['coverage']:.1f}%"
                )
            text(frame, visual, 815, 240, 24, MUTED, 562)
            for j, (key, _) in enumerate(charts):
                text(
                    frame, f"{d[key]:.2f}" if key in d else "gap", 1290, 328 + 139 * j, 20, INK, 100
                )
            x = 815 + round(k * 580 / (len(data) - 1))
            cv.line(frame, (x, 342), (x, 707), ORANGE, 2)
            text(frame, "Flagged intervals require review.", 815, 758, 20, MUTED)
            stream.write(frame.tobytes())
            count += 1
    if count != len(data):
        raise ValueError("Incomplete video replay")
    probe(root / "signals.mp4", 1440)
