"""Evidence and trajectory films using the original camera registration and solver states."""

import cv2 as cv
import numpy as np

from .spatial_movie import BG, INK, MUTED, ORANGE, TEAL, WHITE, at, label, sphere
from .video_frames import frames, probe, writer


def observed(root, track, event):
    from .video import Clip, path
    from .video_render import point

    request = track("request.json")
    source = path(Clip.model_validate(request["clip"]))
    info = track("info.json")
    samples = track("observations.json")
    fps = info["fps"]
    lead = min(1.25, event["start_s"] - info["start_s"])
    start = round((event["start_s"] - lead) * fps) / fps
    span = min(30.0, info["end_s"] - start, event["end_s"] - start + 1.6)
    first = round((start - info["start_s"]) * fps)
    boxes = [next(z for z in request["zones"] if z["box"] == w) for w in event["windows"]]
    plots = np.full((850, 1400, 3), BG, np.uint8)
    plots[:84] = INK
    label(plots, "01   /   Camera evidence", 32, 55, 33, WHITE, 770)
    label(plots, "Registered occupancy    /    % of window", 497, 267, 23, INK, 790)

    def x(t):
        return 514 + round(817 * (t - start) / span)

    a, b = x(event["start_s"]), x(event["end_s"])
    for j, (box, color) in enumerate(zip(boxes, [TEAL, ORANGE], strict=True)):
        y = 445 + j * 193
        cv.rectangle(plots, (514, y - 128), (1331, y), WHITE, -1)
        cv.rectangle(plots, (a, y - 128), (b, y), (220, 236, 245), -1)
        label(plots, ["Queue", "Outlet"][j], 514, y - 141, 20, color, 450)
        cv.line(
            plots,
            (514, y - round(box["threshold"] * 125)),
            (1331, y - round(box["threshold"] * 125)),
            MUTED,
            1,
        )
        prev = None
        for i, row in enumerate(samples[first : first + round(span * fps)]):
            value = row["zones"][box["name"]]
            p = None if value is None else (x(start + i / fps), y - round(value * 125))
            if p and prev:
                cv.line(plots, prev, p, color, 3, cv.LINE_AA)
            prev = p
    for t in [start, event["start_s"], event["end_s"], start + span]:
        label(plots, f"{t:.2f}", x(t) - 29, 677, 18, MUTED, 84)
    label(
        plots,
        "Shading marks the measured interval. Thin lines are detection thresholds.",
        497,
        735,
        22,
        INK,
        870,
    )
    label(
        plots,
        "Balls can move inside a loaded queue. The camera does not log drive commands.",
        497,
        780,
        21,
        MUTED,
        871,
    )
    label(
        plots,
        "Outlet occupancy is a proxy for passage. Overlapping objects can hide a crossing.",
        497,
        812,
        20,
        MUTED,
        871,
    )
    with writer(root / "observation.mp4", 1400, 850, fps) as enc:
        for i, im in enumerate(frames(source, info, start, span, fps)):
            t = start + i / fps
            out = plots.copy()
            row = samples[first + i]
            im = im.copy()
            if "matrix" in row:
                for (u, v, h, k), color in zip(event["windows"], [TEAL, ORANGE], strict=True):
                    pts = np.int32(
                        [
                            point(np.array(row["matrix"]), p)
                            for p in [(u, v), (h, v), (h, k), (u, k)]
                        ]
                    )
                    cv.polylines(im, [pts], True, INK, 8, cv.LINE_AA)
                    cv.polylines(im, [pts], True, color, 5, cv.LINE_AA)
            scale = min(452 / im.shape[1], 742 / im.shape[0])
            view = cv.resize(im, None, fx=scale, fy=scale)
            out[96 : 96 + len(view), 20 : 20 + view.shape[1]] = view
            label(out, f"Source    {t:.2f} s", 1062, 53, 25, WHITE, 303)
            before = t < event["start_s"] - 1e-4
            after = t >= event["end_s"] - 1e-4
            label(
                out,
                "Before the gap"
                if before
                else "Outlet activity resumes"
                if after
                else "Queue occupied",
                498,
                145,
                36,
                TEAL if after else INK,
                815,
            )
            elapsed = max(0.0, min(t - event["start_s"], event["gap_s"]))
            label(
                out,
                f"{elapsed:.2f} s    /    {event['gap_s']:.2f} s between outlet events",
                498,
                193,
                28,
                ORANGE,
                828,
            )
            cv.line(out, (x(t), 311), (x(t), 648), INK, 2)
            enc.write(out.tobytes())
    probe(root / "observation.mp4", 1400)


def background(scene, w, h, angle=-0.22, elev=1.09):
    from .roller_film import basis

    mat = basis(angle, elev)
    base = scene["base"]
    bank = base["bank"]
    pts = np.array([d["center"] for d in bank["drums"]] + [bank["lower"], bank["upper"]])
    low, high = np.array(bank["queue"])
    focus = (low + high) / 2
    focus[2] = np.median(pts[:, 2])
    reach = np.abs(mat[:2]) @ ((high - low) / 2 + base["diameter"] * 0.5)
    scale = min((w * 0.48) / reach[0], (h * 0.49) / reach[1])

    def xy(p):
        return np.int32(
            np.round(((np.asarray(p) - focus) @ mat[:2].T) * [scale, -scale] + [w / 2, h * 0.54])
        )

    img = np.full((h, w, 3), WHITE, np.uint8)
    for layer in scene["surfaces"]:
        points = xy(layer)
        mask = np.zeros((h, w), np.uint8)
        for tri in points:
            cv.fillConvexPoly(mask, tri, 255)
        contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        img[mask > 0] = (203, 213, 218)
        cv.drawContours(img, contours, -1, (166, 169, 165), 1, cv.LINE_AA)
    theta = np.linspace(0, 2 * np.pi, 36)
    for d in sorted(bank["drums"], key=lambda d: mat[2] @ d["center"]):
        axis = np.array(d.get("axis", [1.0, 0, 0]))
        u = np.cross(axis, np.eye(3)[np.argmin(abs(axis))])
        u /= np.linalg.norm(u)
        v = np.cross(axis, u)
        ring = d["radius"] * (np.outer(np.cos(theta), u) + np.outer(np.sin(theta), v))
        ends = [xy(d["center"] + ring + i * d["half"] * axis) for i in [-1, 1]]
        col = TEAL if "axis" in d else (182, 148, 85) if d["ratio"] >= 0 else (169, 125, 146)
        border = cv.convexHull(np.vstack(ends))
        cv.fillConvexPoly(img, border, col, cv.LINE_AA)
        cv.polylines(img, [border], True, INK, 1, cv.LINE_AA)
        cv.polylines(img, [ends[int(axis @ mat[2] > 0)]], True, WHITE, 1, cv.LINE_AA)
        a, b = xy(
            [d["center"] + i * d["half"] * axis + [0.0, 0.0, d["radius"] * 0.35] for i in [-1, 1]]
        )
        cv.line(img, a, b, tuple(int(x * 0.8 + 48) for x in col), 2, cv.LINE_AA)
    gate = xy(
        [
            [base["outlet"] + k * base["half_width"], base["finish"], np.mean(bank["gate_z"])]
            for k in [-1, 1]
        ]
    )
    cv.line(img, *gate, (48, 177, 53), 5, cv.LINE_AA)
    return img, xy, scale, mat


def rails(img, xy, config):
    for wall in config.get("walls", []):
        z = config["bank"]["wall_bottom"]
        a, b = [xy([[x, y, z + h] for x, y in wall]) for h in [0.0, config["height"]]]
        for j in range(len(a) - 1):
            cv.fillConvexPoly(
                img, np.array([a[j], b[j], b[j + 1], a[j + 1]]), (58, 92, 194), cv.LINE_AA
            )
        cv.polylines(img, [b], False, (25, 133, 250), 6, cv.LINE_AA)


def study_movie(root, scene, clips, gap, designs=None, refinement=False):
    revision = designs is not None
    dest = root / (
        "resolution.mp4" if refinement else "redesign.mp4" if revision else "recovery.mp4"
    )
    fps = 24
    n = len(clips[0]["names"])
    w = 1440
    cell = (w - 36) // n
    base = scene["base"]
    img, xy, scale, mat = background(scene, cell - 10, 465)
    setups = []
    for i in range(n):
        panel = img.copy()
        if revision:
            rails(panel, xy, designs[i])
        setups.append(panel)
    with writer(dest, w, 882, fps) as enc:
        for clip in clips:
            trial = clip["trial"]
            horizon = min(
                40.0 if refinement else 16.0,
                base["duration"],
                max(r["trace"][-1][0] for r in clip["results"]) + 0.4,
            )
            duration = max(4.0, horizon / (2.15 if revision else max(1.3, horizon / 14)))
            for frame in range(round(duration * fps) + fps):
                t = min(horizon, frame * horizon / (duration * fps))
                out = np.full((882, w, 3), BG, np.uint8)
                out[:88] = INK
                label(
                    out,
                    "04  /  Step size  /  " + clip["title"]
                    if refinement
                    else "03  /  Guide test"
                    + (f"    /    {clip['step_ms']:g} ms" if "step_ms" in clip else "")
                    if revision
                    else "02    /    Restart hypotheses",
                    31,
                    59,
                    35,
                    WHITE,
                    698,
                )
                label(
                    out,
                    f"Trial {clip['index']}    /    {trial['layout']}    /    {trial['speed']:.2f} m/s    /    {t:05.2f} s",
                    785,
                    55,
                    26,
                    WHITE,
                    608,
                )
                for j, (name, r) in enumerate(zip(clip["names"], clip["results"], strict=True)):
                    left = 24 + j * cell
                    p = setups[j].copy()
                    if refinement:
                        rails(p, xy, clip["guide"])
                    for c, m, d in sorted(
                        [q for q in at(r, t)[2] if q is not None], key=lambda q: mat[2] @ q[0]
                    ):
                        sphere(p, *xy(c), max(2, round(scale * base["diameter"] * 0.5)), m, mat, d)
                    passed = sorted(v for v in r["exits"] if v is not None and v <= t)
                    lost = sum(v is not None and v <= t for v in r["spill_s"])
                    pending = trial["load"] - len(passed) - lost
                    out[107:729, left : left + cell - 10] = WHITE
                    out[176:641, left : left + cell - 10] = p
                    label(out, name, left + 13, 148, 25, TEAL if j else INK, cell - 32)
                    label(
                        out,
                        f"{len(passed)} out    {pending} left    {lost} lost",
                        left + 13,
                        670,
                        21,
                        INK,
                        cell - 31,
                    )
                    drive = r["drive_trace"][min(round(t * 30), len(r["drive_trace"]) - 1)][1]
                    mode = "Reverse" if drive < 0 else "Stopped" if drive == 0 else "Forward"
                    label(out, mode, left + 13, 710, 20, ORANGE if drive <= 0 else TEAL, cell * 0.4)
                    longest = max(
                        (y - x for x, y in r["resumed_intervals_s"] if y <= t), default=0.0
                    )
                    label(
                        out,
                        f"Gap  {longest:.2f} s" if longest else "No exit pair",
                        left + round(cell * 0.44),
                        710,
                        19,
                        MUTED,
                        cell * 0.49,
                    )
                    x = lambda v, left=left, horizon=horizon: (
                        left + 6 + round(v / horizon * (cell - 21))
                    )
                    cv.line(out, (x(0), 751), (x(horizon), 751), (209, 211, 198), 4)
                    cv.line(out, (x(0), 751), (x(t), 751), TEAL, 4)
                    for v in passed:
                        cv.circle(out, (x(v), 751), 6, INK, -1, cv.LINE_AA)
                label(
                    out,
                    "Matched release    /    "
                    + (
                        f"Continuous drive    /    {gap:.2f} s target gap. Only the solver time step changes."
                        if refinement
                        else "Continuous drive throughout. Orange shows new rails."
                        if revision
                        else f"Target gap   {gap:.2f} s. Commands change after first exit only in intervention arms."
                    ),
                    27,
                    806,
                    25,
                    INK,
                    1388,
                )
                label(
                    out,
                    "Dots mark exits. Gap is the longest completed interval with a loaded queue. Gray shows selected CAD boundaries. Green marks the gate.",
                    27,
                    852,
                    20,
                    MUTED,
                    1388,
                )
                enc.write(out.tobytes())
    probe(dest, w)


def search_movie(root, scene, rows, winners, scores, fits, cfg):
    from .roller_search import config

    dest = root / "guides.mp4"
    img, xy, _scale, _mat = background(scene, 798, 622, 0.1, 1.34)
    controls = rows[0]
    n = len(rows) - 1
    fps = 20
    with writer(dest, 1440, 868, fps) as enc:
        for j in range(5 * fps + len(winners) * 4 * fps):
            out = np.full((868, 1440, 3), BG, np.uint8)
            out[:91] = INK
            label(out, "Outpace   /   Guide search", 32, 60, 36, WHITE, 700)
            label(out, "CAD clearance    +    matched flow", 841, 57, 26, WHITE, 554)
            view = img.copy()
            out[118:743, 853:1416] = WHITE
            page = (j - 5 * fps) // (4 * fps)
            if page < 0:
                count = 1 + int((n - 1) * j / max(1, 5 * fps - 1))
                for d in rows[1 : 1 + count]:
                    c = config(cfg, scene["base"], d)
                    for wall in c["walls"]:
                        pts = xy([[x, y, cfg.bottom_mm * 0.001 + c["height"]] for x, y in wall])
                        cv.polylines(view, [pts], False, (193, 170, 141), 1, cv.LINE_AA)
                rails(view, xy, config(cfg, scene["base"], rows[count]))
                label(out, "Search space", 878, 189, 31)
                label(out, f"{count} / {n}   rail profiles", 878, 252, 29, TEAL)
                label(out, "Alternatives shown in score order", 878, 300, 21, MUTED)
                label(
                    out,
                    f"Wall   {cfg.thickness_mm:g} mm    /    rise   {cfg.height_mm:g} mm",
                    878,
                    391,
                    24,
                )
                label(out, f"Minimum clearance    {cfg.clearance_mm:g} mm", 878, 442, 24)
                label(out, "Each trial uses the same initial loads.", 878, 532, 21)
                label(out, "Rank with continuous drive, then", 878, 579, 21)
                label(out, "check the shortlist in installed CAD.", 878, 613, 21)
                label(
                    out,
                    f"Training control    {controls['exits']} / {controls['attempts']} exits",
                    878,
                    693,
                    23,
                    TEAL,
                )
            else:
                winner = winners[page]
                rails(view, xy, config(cfg, scene["base"], winner))
                fit = next(r for r in fits if r["name"] == winner["name"])
                margin = min(x["closest"]["distance_mm"] for x in fit["checks"])
                label(out, winner["name"] + "   /   CAD clear", 877, 183, 30, TEAL)
                label(out, f"Clearance   >= {np.floor(margin * 100) / 100:.2f} mm", 877, 237, 24)
                label(out, "Held-out exits by deadline", 877, 315, 25)
                values = [s for s in scores if s["name"] == winner["name"]]
                for i, a in enumerate([scores[0]] + values):
                    y = 367 + i * 54
                    name = "Control" if not i else f"{a['shift_mm']:+g} mm"
                    label(out, name, 877, y, 21, INK, 123)
                    col = TEAL if i else MUTED
                    cv.rectangle(out, (1007, y - 18), (1230, y - 3), BG, -1)
                    cv.rectangle(
                        out,
                        (1007, y - 18),
                        (1007 + round(223 * a["exits"] / a["attempts"]), y - 3),
                        col,
                        -1,
                    )
                    label(out, f"{a['exits']} / {a['attempts']}", 1247, y, 20, col, 146)
                label(out, "STEP reopened    /    mount still needed", 877, 709, 20, MUTED)
            out[118:740, 26:824] = view
            label(
                out,
                "Orange    /    candidate rail        Green    /    exit gate        Teal    /    angled wheels",
                31,
                798,
                24,
                INK,
                1376,
            )
            label(
                out,
                "Gray shows selected contact surfaces. Fit uses the installed assembly. Training and validation use separate release sets.",
                31,
                840,
                21,
                MUTED,
                1376,
            )
            enc.write(out.tobytes())
    probe(dest, 1440)
