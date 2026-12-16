"""Render observations on their original sample grid, never interpolating missing detections."""

import math

import cv2 as cv
import numpy as np

from .video_frames import frames, probe, writer

INK = (56, 37, 16)
MUTED = (118, 100, 73)
GRAY = (229, 223, 211)
BG = (250, 248, 242)
TEAL = (117, 119, 0)
ORANGE = (32, 78, 190)
CYAN = (232, 243, 78)
PEACH = (65, 158, 255)
WHITE = (255, 255, 255)


def text(frame, s, x, y, size=23, color=INK, limit=560, bold=False):
    face = cv.FONT_HERSHEY_DUPLEX if bold else cv.FONT_HERSHEY_SIMPLEX
    scale = size / 29
    width = 2 if bold and size > 24 else 1
    length = cv.getTextSize(s, face, scale, width)[0][0]
    cv.putText(
        frame, s, (x, y), face, scale * min(1, limit / max(1, length)), color, width, cv.LINE_AA
    )


def point(m, p):
    return tuple(round(v) for v in m @ [p[0], p[1], 1])


def clock(t):
    return f"{int(t // 60):02d}:{t % 60:05.2f}"


def mark(frame, records, cfg, i, fields, cad):
    b = frame.copy()
    rec = records[i]
    if "matrix" not in rec:
        return b
    m = np.array(rec["matrix"])
    if "pixel_to_xy" in cad:
        inv = np.linalg.inv(np.array(cad["pixel_to_xy"]))

        def pixel(a):
            q = inv @ np.r_[a, 1.0]
            return point(m, q[:2] / q[2])

        origin = cfg.cad.start_marker_mm
        target = np.array(origin) + cfg.cad.expected_delta_mm
        cv.arrowedLine(b, pixel(origin), pixel(target), PEACH, 3, cv.LINE_AA, tipLength=0.035)
        cv.drawMarker(b, pixel(target), INK, cv.MARKER_CROSS, 28, 3)
    for j, z in enumerate(cfg.zones):
        x, y, u, v = z.box
        corners = np.array([point(m, p) for p in [(x, y), (u, y), (u, v), (x, v)]], np.int32)
        shade = {"unknown": GRAY, "clear": WHITE, "occupied": CYAN}[fields[z.name]]
        cv.polylines(b, [corners], True, INK, 4, cv.LINE_AA)
        cv.polylines(b, [corners], True, shade, 2, cv.LINE_AA)
        q = tuple(corners[0])
        cv.circle(b, q, 12, shade, -1, cv.LINE_AA)
        text(b, chr(65 + j), q[0] - 6, q[1] + 6, 21, INK, bold=True)
    for obj in rec["spots"]:
        history = []
        for r in reversed(records[max(0, i - cfg.fps) : i + 1]):
            prior = next((x for x in r["spots"] if x["track"] == obj["track"]), None)
            if not prior:
                break
            history.append(point(m, prior["point"]))
        if len(history) > 1:
            cv.polylines(b, [np.int32(history)], False, INK, 5, cv.LINE_AA)
            cv.polylines(b, [np.int32(history)], False, CYAN, 2, cv.LINE_AA)
        x, y = history[0]
        cv.circle(b, (x, y), 7, INK, -1, cv.LINE_AA)
        cv.circle(b, (x, y), 4, CYAN, -1, cv.LINE_AA)
    return b


def prepare(cfg, info, data, records):
    panels = {}
    for z in cfg.zones:
        flags = np.zeros(len(records), np.int8)
        for j, r in enumerate(records):
            if r["zones"][z.name] is None:
                flags[j] = -1
        for seg in data["zones"][z.name]["occupied_intervals"]:
            start, end = [round((seg[k] - info["start_s"]) * cfg.fps) for k in ("start_s", "end_s")]
            flags[start:end] = 1
        panels[z.name] = flags
    return panels


def overlay(im, cfg, info, records, data, i, panels, speed):
    t = info["start_s"] + i / cfg.fps
    rec = records[i]
    cad = data.get("cad", {})
    fields = {
        key: {-1: "unknown", 1: "occupied", 0: "clear"}[flags[i]] for key, flags in panels.items()
    }
    marked = mark(im, records, cfg, i, fields, cad)
    h, w = im.shape[:2]
    height = 864 if w < h else 720
    left = round(height * w / h / 2) * 2 if w < h else 934
    left = min(950, max(414, left))
    canvas = np.full((height, left + 630, 3), BG, np.uint8)
    canvas[:, :left] = INK
    scale = min(left / w, height / h)
    width, high = round(scale * w), round(scale * h)
    dx, dy = (left - width) // 2, (height - high) // 2
    canvas[dy : dy + high, dx : dx + width] = cv.resize(
        marked, (width, high), interpolation=cv.INTER_AREA
    )

    def line(label, y, size=22, c=INK, x=34, bold=False, limit=560):
        text(canvas, label, left + x, y, size, c, limit, bold)

    def bar(y, a, b, color, h=6):
        cv.rectangle(canvas, (left + 34 + a, y), (left + 34 + b, y + h), color, -1)

    line("Outpace    /    MOTION REVIEW", 49, 22, TEAL, bold=True)
    line(f"{speed:g}x", 49, 23, MUTED, x=535)
    line(clock(t), 120, 46, INK, bold=True)
    line("Source time", 116, 21, MUTED, x=332)
    bar(145, 0, 560, GRAY, 3)
    bar(145, 0, round(i * 560 / len(records)), TEAL, 3)
    event = next((e for e in data["events"] if e["start_s"] <= round(t, 5) < e["end_s"]), None)
    if cfg.cad:
        if "observed_mm" in cad:
            line("CALIBRATED XY TRAVEL", 195, 20, MUTED, bold=True)
            line(
                f"{cad['observed_mm']:.1f} mm   /   {cad['planned_mm']:.1f} mm",
                255,
                42,
                TEAL,
                bold=True,
            )
            line("Observed peak    /    planned travel", 291, 21, MUTED)
            line(cad["state"].upper(), 363, 31, ORANGE, bold=True)
            line(f"Estimated uncertainty   +/- {cad['uncertainty_estimate_mm']:.1f} mm", 404)
            hit = cad["first_planned_overlap"]
            if hit:
                line(f"First sampled overlap at {hit['travel_mm']:.1f} mm", 478, 25, INK, bold=True)
                line("Check " + ", ".join(hit["overlap_mm3"]), 516, 22)
            elif cfg.cad.obstacles:
                line("No sampled overlap with selected obstacles", 478)
            else:
                line("No obstacles selected for testing", 478)
            line("Orange line indicates planned travel", height - 103, 21, MUTED)
        else:
            line("INCONCLUSIVE", 236, 30, ORANGE, bold=True)
            line(cad["reason"], 290)
    elif cfg.zones:
        line("OBSERVATION AREAS", 193, 20, MUTED, bold=True)
        length = min(90, int((height - 454) / len(cfg.zones)))
        for n, z in enumerate(cfg.zones):
            y = 228 + n * length
            state = fields[z.name]
            line(chr(65 + n) + "    " + z.name, y, min(24, length - 3), INK, bold=True, limit=335)
            line(
                state.upper(),
                y,
                min(21, length - 4),
                TEAL if state == "occupied" else MUTED,
                x=449,
                limit=145,
                bold=True,
            )
            if length >= 48:
                bar(y + 17, 0, 560, GRAY, 7)
                value = rec["zones"][z.name]
                if value:
                    bar(y + 17, 0, round(560 * value), TEAL, 7)
                bar(y + 12, round(z.threshold * 560), round(z.threshold * 560) + 2, INK, 16)
        y = height - 260
        if event:
            line("REVIEW INTERVAL", y, 21, ORANGE, bold=True)
            line(f"{event['duration_s']:.2f} s without a pulse", y + 48, 32, ORANGE, bold=True)
            line(
                event["upstream"] + " occupied   /   " + event["downstream"] + " clear", y + 88, 22
            )
            line("Command " + event["command"] + "   /   cause unconfirmed", y + 120, 20, MUTED)
            move = event.get("upstream_motion")
            if move:
                line(
                    f"Upstream track   {move['net_px']:.0f} px net in {move['span_s']:.2f} s",
                    y + 149,
                    20,
                    TEAL,
                )
            else:
                line("Upstream motion unresolved", y + 149, 20, MUTED)
        else:
            line("VISUAL EVIDENCE", y, 20, MUTED, bold=True)
            if "matrix" not in rec:
                line("Camera reference lost", y + 48, 29, ORANGE, bold=True)
            elif "unknown" in fields.values():
                line("Partial view", y + 48, 29, ORANGE, bold=True)
            elif "occupied" in fields.values():
                line("Target visible", y + 48, 29, TEAL, bold=True)
            else:
                line("No accepted pulse", y + 48, 29, INK, bold=True)
            line("Bars show target coverage in each area.", y + 88, 22)
            line("A pulse records visible target coverage.", y + 125, 20, MUTED)
    else:
        line("TRACKING", 222, 23, MUTED, bold=True)
        line(f"{len(rec['spots'])} detections", 278, 37, TEAL, bold=True)
        line("A trail stops when tracking is lost.", 338)
    bar(height - 91, 0, 560, GRAY, 1)
    line("Dots and trails show isolated targets only.", height - 54, 20, MUTED)
    line(
        "Camera reference lost"
        if "matrix" not in rec
        else "Uncalibrated view"
        if not cfg.cad
        else "Planar measurements only",
        height - 24,
        18,
        MUTED,
    )
    return canvas


def render(root, p, cfg, info, records, data, edit):
    intervals = edit["windows"] or [{"start_s": info["start_s"], "end_s": info["end_s"]}]
    prev = -1
    selected = []
    for window in intervals:
        a, b = window["start_s"], window["end_s"]
        if a < info["start_s"] or b > info["end_s"] + 0.00001 or a < prev:
            raise ValueError("Choose ordered, non-overlapping windows within the tracked interval")
        start, end = [math.ceil((t - info["start_s"]) * cfg.fps - 1e-6) for t in (a, b)]
        if start >= min(end, len(records)):
            raise ValueError("Empty replay window")
        selected.append((start, min(end, len(records))))
        prev = b
    panels = prepare(cfg, info, data, records)
    sample = overlay(
        np.zeros((info["height"], info["width"], 3), np.uint8),
        cfg,
        info,
        records,
        data,
        0,
        panels,
        edit["speed"],
    )
    h, w = sample.shape[:2]
    if sum(y - x for x, y in selected) / cfg.fps / edit["speed"] > 1200:
        raise ValueError("Select shorter replay windows")
    output = root / "annotated.mp4"
    count = 0
    chosen = {i for start, end in selected for i in range(start, end)}
    with writer(output, w, h, cfg.fps * edit["speed"]) as stream:
        # Decode on the analysis grid, including exact VFR rounding before each cut.
        for i, im in enumerate(
            frames(p, info, info["start_s"], info["end_s"] - info["start_s"], cfg.fps)
        ):
            if i not in chosen:
                continue
            frame = overlay(im, cfg, info, records, data, i, panels, edit["speed"])
            if i == selected[0][0]:
                cv.imwrite(str(root / "preview.jpg"), frame)
            stream.write(frame.tobytes())
            count += 1
    if count != len(chosen):
        raise ValueError("Replay lost source frames")
    result = probe(output, max(w, h))
    if abs(result["duration_s"] - count / (cfg.fps * edit["speed"])) > 0.05:
        raise ValueError("Replay duration mismatch")
    return result | {
        "samples": count,
        "source_windows": intervals,
        "speed": edit["speed"],
        "audio": False,
        "track_run": edit["run"],
    }
