"""Measure complete crossings without extrapolating across track loss."""

import itertools
import math
from collections import defaultdict
from statistics import median

import cv2 as cv
import numpy as np

from .experiments import upstream
from .packages import save
from .video import VideoTrack, path
from .video_frames import frames, probe, writer
from .video_render import BG, INK, MUTED, ORANGE, TEAL, clock, point, text


def basis(cfg):
    origin = np.array(cfg.entry_px)
    axis = np.array(cfg.exit_px) - origin
    length = np.linalg.norm(axis)
    if length < 10:
        raise ValueError("Stations must be at least ten pixels apart")
    along = axis / length
    return origin, np.stack([along, [-along[1], along[0]]]), float(length)


def crossings(cfg, info, records):
    origin, axes, length = basis(cfg)
    d = cfg.diameter_px
    series = defaultdict(list)
    result = []
    for row in records:
        for spot in row["spots"]:
            x, y = axes @ (np.array(spot["point"]) - origin)
            size = math.sqrt(spot["area"] * 4 / math.pi) / d
            if (
                abs(y) <= cfg.half_width_px
                and cfg.diameter_range[0] <= size <= cfg.diameter_range[1]
            ):
                series[spot["track"]].append((row["i"], float(x), float(y), size))

    def time(i):
        return info["start_s"] + i / info["fps"]

    for track, samples in series.items():
        active = []
        for a, b in itertools.pairwise(samples):
            if a[0] + 1 != b[0] or b[1] < 0:
                active = []
                continue

            def on_plane(x, a=a, b=b):
                t = (x - a[1]) / (b[1] - a[1])
                return [time(a[0] + t), x / d, (a[2] + (b[2] - a[2]) * t) / d]

            if a[1] <= 0 < b[1]:
                active = [on_plane(0)]
                start = a[0]
            if not active:
                continue
            if a[1] < length <= b[1]:
                active.append(on_plane(length))
                if len(active) >= 4:
                    t0, t1 = active[0][0], active[-1][0]
                    group = (
                        "fit"
                        if t1 < cfg.holdout_from_s
                        else "test"
                        if t0 >= cfg.holdout_from_s
                        else "excluded"
                    )
                    result.append(
                        {
                            "track": track,
                            "first": start,
                            "last": b[0],
                            "group": group,
                            "start_s": t0,
                            "end_s": t1,
                            "elapsed_s": t1 - t0,
                            "trace": active,
                        }
                    )
                active = []
            else:
                active.append([time(b[0]), b[1] / d, b[2] / d])
    return sorted(result, key=lambda e: e["start_s"])


def observe(cfg, root):
    meta, read = upstream(cfg.handle, {"video-track"})
    info = read("info.json")
    records = read("observations.json")
    video = VideoTrack.model_validate(read("request.json"))
    movie = path(video.clip)
    save(
        root,
        "reference.json",
        {"clip": video.clip.model_dump(), "time_s": video.reference_s, "info": info},
    )
    origin, axes, length = basis(cfg)
    for p in [cfg.entry_px, cfg.exit_px]:
        if not (0 <= p[0] < info["width"] and 0 <= p[1] < info["height"]):
            raise ValueError("Stations must be inside the reference image")
    rows = crossings(cfg, info, records)
    if not rows:
        raise ValueError(
            "No complete isolated crossings. Recheck station position, scale and visibility."
        )
    save(root, "crossings.json", rows)
    save(root, "registration.json", [r.get("matrix") for r in records])
    groups = {}
    for group in ["fit", "test", "excluded"]:
        ts = [r["elapsed_s"] for r in rows if r["group"] == group]
        groups[group] = {"count": len(ts), "median_s": median(ts) if ts else None}
    idx = np.linspace(0, len(rows) - 1, min(cfg.snippets, len(rows))).round().astype(int)
    selected = [rows[i] for i in idx]
    fps = info["fps"]
    count = 0
    with writer(root / "crossings.mp4", 1116, 864, fps) as enc:
        for event in selected:
            # Decode from the same source time grid as the upstream measurement.
            first = max(0, event["first"] - fps // 2)
            last = min(len(records) - 1, event["last"] + fps // 2, first + 10 * fps - 1)
            t = info["start_s"] + first / fps
            for j, im in enumerate(frames(movie, info, t, (last - first + 1) / fps, fps)):
                i = j + first
                im = im.copy()
                if i > last:
                    break
                r = records[i]
                if "matrix" in r:
                    m = np.array(r["matrix"])
                    for k, center in enumerate([cfg.entry_px, cfg.exit_px]):
                        a, b = [point(m, center + axes[1] * u * cfg.half_width_px) for u in [-1, 1]]
                        cv.line(im, a, b, INK, 6, cv.LINE_AA)
                        cv.line(
                            im, a, b, (238, 235, 45) if k == 0 else (43, 164, 255), 3, cv.LINE_AA
                        )
                    pts = [
                        point(m, origin + axes.T @ np.array(q[1:]) * cfg.diameter_px)
                        for q in event["trace"]
                        if q[0] <= t + j / fps
                    ]
                    if pts:
                        cv.polylines(im, [np.int32(pts)], False, INK, 6, cv.LINE_AA)
                        cv.polylines(im, [np.int32(pts)], False, (250, 245, 90), 3, cv.LINE_AA)
                    for obj in r["spots"]:
                        if obj["track"] == event["track"]:
                            cv.circle(im, point(m, obj["point"]), 8, INK, -1, cv.LINE_AA)
                            cv.circle(im, point(m, obj["point"]), 5, (250, 245, 90), -1, cv.LINE_AA)
                canvas = np.full((864, 1116, 3), BG, np.uint8)
                canvas[:, :486] = INK
                h, w = im.shape[:2]
                s = min(486 / w, 864 / h)
                out = cv.resize(im, (round(w * s), round(h * s)), interpolation=cv.INTER_AREA)
                h, w = out.shape[:2]
                a = (864 - h) // 2
                b = (486 - w) // 2
                canvas[a : a + h, b : b + w] = out

                def write(msg, y, size=23, color=INK, bold=False, canvas=canvas):
                    text(canvas, msg, 526, y, size, color, 540, bold)

                write("Outpace     /     MEASURED MOTION", 60, 23, TEAL, True)
                write(clock(t + j / fps), 140, 50, INK, True)
                write("Source time     /     1x", 182, 22, MUTED)
                write(
                    f"TRACK  {event['track']}    /    {event['group'].upper()}", 277, 25, TEAL, True
                )
                write(f"{event['elapsed_s']:.2f} s", 365, 60, INK, True)
                write("Time between the two lines", 414)
                for n, label in enumerate(["fit", "test"]):
                    val = groups[label]
                    if val["count"]:
                        write(
                            f"{label.upper()}    {val['count']} crossings    /    {val['median_s']:.2f} s median",
                            535 + 51 * n,
                            23,
                            TEAL if n == 0 else ORANGE,
                            True,
                        )
                write("Only continuous tracks are timed.", 734, 22, MUTED)
                write("A crossing need not reach the outlet.", 776, 22, MUTED)
                enc.write(canvas.tobytes())
                count += 1
    probe(root / "crossings.mp4", 1116)
    return {
        "source_run": meta["run"],
        "samples_rendered": count,
        "stations_d": length / cfg.diameter_px,
        "groups": groups,
        "diameter_mm": cfg.diameter_mm,
        "scope": "Complete projected passages in the selected strip. Crowding and missed detections bias this sample. Scale is assumed.",
    }
