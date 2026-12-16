"""Visualize the recorded MuJoCo states in plan, independently of the solver."""

import math
from itertools import chain, pairwise

import cv2 as cv
import numpy as np

from .video_frames import probe, writer
from .video_render import BG, INK, MUTED, ORANGE, TEAL, WHITE, text


def movie(root, cfg, width, finals, states, cal):
    n = len(finals)
    finals[1]
    names = ["Original outline", "Selected guide", "Alternate guide"]
    coords = np.array(
        list(
            chain(
                cfg.inner,
                *[r["outer"] for r in finals],
                [
                    [0.5 - cfg.spacing * max(cfg.loads), -0.52],
                    [cfg.outlet_x + 0.6, cfg.finish_y + 0.5],
                ],
            )
        )
    )
    mid = (coords.max(axis=0) + coords.min(axis=0)) / 2
    block = 1440 // n
    scale = min((block - 55) / np.ptp(coords[:, 1]), 424 / np.ptp(coords[:, 0]))

    def pt(j, p):
        dx, dy = (np.array(p) - mid) * scale
        return round(block * (0.5 + j) - dy), round(426 + dx)

    canvas = np.full((900, 1440, 3), BG, np.uint8)
    cv.rectangle(canvas, (0, 0), (1440, 118), INK, -1)
    text(canvas, "Outpace     /     GUIDE COMPARISON", 40, 48, 25, (155, 221, 185), 580, True)
    text(
        canvas,
        "MuJoCo    /    modeled motion    /    same drive and entry conditions",
        40,
        90,
        25,
        WHITE,
        1060,
    )
    for j, r in enumerate(finals):
        x = j * block
        cv.rectangle(canvas, (x + 12, 138), (x + block - 12, 744), WHITE, -1)
        text(canvas, names[j], x + 36, 180, 29, INK, block - 176, True)
        text(canvas, r["design"], x + block - 148, 180, 20, MUTED, 115)
        for wall in [cfg.inner, r["outer"]]:
            for diff in [1, 0]:
                if diff and (not j or wall == cfg.inner):
                    continue
                pts = np.int32([pt(j, p) for p in (cfg.outer if diff else wall)])
                cv.polylines(
                    canvas,
                    [pts],
                    False,
                    (202, 193, 178) if diff else INK if wall == cfg.inner or not j else TEAL,
                    max(3, round(scale * width) + 3),
                    cv.LINE_AA,
                )
        cv.line(
            canvas,
            pt(j, [cfg.outlet_x - cfg.exit_half_width, cfg.finish_y]),
            pt(j, [cfg.outlet_x + cfg.exit_half_width, cfg.finish_y]),
            ORANGE,
            3,
            cv.LINE_AA,
        )
    demo_seconds = min(18, max(r["history"][-1][0] for r in states))
    fps = 25
    with writer(root / "compare.mp4", 1440, 900, fps) as out:
        for i in range(round((demo_seconds + 3.7) * fps)):
            frame = canvas.copy()
            t = max(0, min(i / fps - 0.7, demo_seconds))
            text(frame, f"{t:05.2f} s", 1224, 75, 37, WHITE, 180, True)
            report = i / fps > demo_seconds + 0.7
            for j, r in enumerate(finals):
                x = j * block
                s = states[j]
                pts = s["history"][min(len(s["history"]) - 1, round(t / 0.02))][1]
                for k, q in enumerate(pts):
                    if q is None:
                        continue
                    a, b = pt(j, q[:2])
                    rad = round(scale / 2)
                    cv.circle(frame, (a, b), rad, (20, 187, 250), -1, cv.LINE_AA)
                    cv.circle(frame, (a, b), rad, (23, 110, 163), 2, cv.LINE_AA)
                    cv.line(
                        frame,
                        (a, b),
                        (round(a - rad * np.sin(q[2])), round(b + rad * np.cos(q[2]))),
                        (40, 132, 170),
                        2,
                        cv.LINE_AA,
                    )
                    cv.circle(frame, (a, b), max(3, rad // 8), INK, -1, cv.LINE_AA)
                total = sum(t0 is not None and t0 <= t for t0 in s["exit_s"])
                label = (
                    f"{total} / {len(pts)}    across exit"
                    if not report
                    else f"{r['passed']} / {sum(q['load'] for q in r['trials'])}   in all tests"
                )
                text(frame, label, x + 38, 706, 27, TEAL, block - 80, True)
            if report:
                text(
                    frame,
                    "Held-out simulation trials   /   the selected shape was locked before testing",
                    37,
                    802,
                    29,
                    INK,
                    1355,
                    True,
                )
                text(
                    frame,
                    f"Film check   /   predicted {cal['test_predicted_median_s'] or 0:.2f} s vs observed {cal['test_median_s']:.2f} s median between stations. Physical performance remains uncertain.",
                    37,
                    853,
                    23,
                    MUTED,
                    1355,
                )
            else:
                text(
                    frame,
                    "First held-out run at maximum load    /    orange line marks exit",
                    37,
                    802,
                    28,
                    INK,
                    1355,
                    True,
                )
                text(
                    frame,
                    "Planar model    /    assumed wall outline and material response    /    gray line shows original shape",
                    37,
                    853,
                    23,
                    MUTED,
                    1355,
                )
            out.write(frame.tobytes())
    probe(root / "compare.mp4", 1440)


def footprint(root, read, finals, cfg):
    from .video import Clip, path
    from .video_frames import still

    settings = read("settings.json")
    data = read("reference.json")
    im = still(path(Clip.model_validate(data["clip"])), data["info"], data["time_s"])
    origin = np.array(settings["entry_px"])
    axis = np.array(settings["exit_px"]) - origin
    axis /= np.linalg.norm(axis)
    basis = np.stack([axis, [-axis[1], axis[0]]]) * settings["diameter_px"]

    def projected(line):
        return np.int32(np.array(line) @ basis + origin)

    reference = projected(cfg.outer)
    pts = np.vstack([reference, projected(cfg.inner)])
    cx, cy = pts.mean(axis=0)
    size = max(100, np.ptp(pts, axis=0).max() * 1.32)
    scale = 440 / size
    matrix = np.array([[scale, 0, 220 - cx * scale], [0, scale, 220 - cy * scale]])
    canvas = np.full((702, len(finals) * 480, 3), BG, np.uint8)
    text(canvas, "Outpace     /     PROJECTED GUIDE OPTIONS", 26, 55, 32, INK, 930, True)
    text(
        canvas,
        "Assumed scale and viewpoint    /    fixed endpoints    /    dashed line shows reference",
        26,
        99,
        22,
        MUTED,
        1160,
    )
    for j, r in enumerate(finals):
        x = 480 * j + 20
        tile = cv.warpAffine(im, matrix, (440, 440), borderValue=INK)

        def local(points):
            return np.int32(points @ matrix[:, :2].T + matrix[:, 2])

        baseline = local(reference)
        if j:
            for a, b in pairwise(baseline):
                n = max(2, int(np.linalg.norm(b - a) // 5))
                for i in range(0, n, 2):
                    cv.line(
                        tile,
                        tuple(np.int32(a + (b - a) * i / n)),
                        tuple(np.int32(a + (b - a) * (i + 1) / n)),
                        WHITE,
                        3,
                        cv.LINE_AA,
                    )
        for points, col in [
            (cfg.inner, (141, 155, 176)),
            (r["outer"], (60, 194, 254) if j == 0 else (206, 243, 47)),
        ]:
            vertices = local(projected(points))
            cv.polylines(tile, [vertices], False, INK, 7, cv.LINE_AA)
            cv.polylines(tile, [vertices], False, col, 4, cv.LINE_AA)
        canvas[133:573, x : x + 440] = tile
        offset = max(np.linalg.norm(np.array(r["outer"]) - np.array(cfg.outer), axis=1))
        text(canvas, r["design"].upper(), x, 618, 27, INK, 435, True)
        text(canvas, f"Max node shift   {offset:.3f} diameters", x, 664, 21, TEAL, 430)
    cv.imwrite(str(root / "outline.jpg"), canvas)


def predicted(root, read, cfg, width, cal):
    """Compare later, complete tracks to the fitted model on the actual registered frames."""
    from .guide_physics import simulate
    from .video import Clip, path
    from .video_frames import frames
    from .video_render import clock

    items = [
        (r, m)
        for r, m in zip(
            (r for r in read("crossings.json") if r["group"] != "excluded"),
            cal["observations"],
            strict=True,
        )
        if r["group"] == "test"
        and m["predicted_s"] is not None
        and max(r["elapsed_s"], m["predicted_s"]) <= 9
    ]
    if not items:
        return
    cfg0 = read("settings.json")
    data = read("reference.json")
    registration = read("registration.json")
    src = path(Clip.model_validate(data["clip"]))
    info = data["info"]
    fps = info["fps"]
    p = np.array(cfg0["entry_px"])
    end = np.array(cfg0["exit_px"])
    axis = end - p
    axis /= np.linalg.norm(axis)
    basis = np.stack([axis, [-axis[1], axis[0]]])
    span = max(math.dist(p, end) + 1.8 * cfg0["diameter_px"], 2.5 * cfg0["half_width_px"])
    scale = 664 / span
    center = (p + end) / 2
    zoom = np.eye(3)
    zoom[:2, :2] *= scale
    zoom[:2, 2] = 332 - center * scale

    def pt(q):
        return tuple(np.int32(np.round((q - center) * scale + 332)))

    with writer(root / "prediction.mp4", 1350, 754, fps / 2) as stream:
        for event, result in items[:6]:
            start = event["start_s"]
            obs = event["elapsed_s"]
            pred = result["predicted_s"]
            trace = np.array(
                simulate(
                    cfg,
                    cfg.outer,
                    width,
                    {
                        "load": 1,
                        "speed": cal["speed_d_s"],
                        "grip": cfg.nominal_grip,
                        "turn": cfg.turn_x,
                        "heading": 0,
                        "starts": [event["trace"][0][2]],
                    },
                )["lead"]
            )
            i = event["first"]
            n = event["last"] - i + 1
            t0 = info["start_s"] + i / fps
            observed = np.array(event["trace"])
            source = []
            for j, im in enumerate(frames(src, info, t0, n / fps, fps)):
                if j >= n:
                    break
                m = zoom @ np.linalg.inv(np.vstack([registration[i + j], [0, 0, 1]]))
                source.append(cv.warpAffine(im, m[:2], (664, 664), borderValue=INK))
            if not source:
                raise ValueError("Cannot decode test passage")
            for j in range(math.ceil((max(pred, obs) + 0.62) * fps)):
                k = min(j, len(source) - 1)
                elapsed = max(0, t0 + j / fps - start)
                im = source[k].copy()
                for base in [p, end]:
                    cv.line(
                        im,
                        pt(base - basis[1] * cfg0["half_width_px"]),
                        pt(base + basis[1] * cfg0["half_width_px"]),
                        WHITE,
                        2,
                        cv.LINE_AA,
                    )
                for arr, current, color, r in [
                    (observed, min(elapsed, obs) + start, (240, 250, 28), 8),
                    (trace, min(elapsed, pred), (35, 125, 255), 20),
                ]:
                    pos = np.array([np.interp(current, arr[:, 0], arr[:, a]) for a in [1, 2]])
                    q = pt(p + pos @ basis * cfg0["diameter_px"])
                    cv.circle(im, q, r, INK, 9, cv.LINE_AA)
                    cv.circle(im, q, r, color, 5, cv.LINE_AA)
                frame = np.full((754, 1350, 3), BG, np.uint8)
                frame[:, :664] = INK
                frame[45:709, :664] = im
                text(frame, "Outpace    /    CHECK AGAINST FOOTAGE", 702, 64, 24, TEAL, 605, True)
                text(frame, f"Track {event['track']}     /     0.5x", 702, 133, 34, INK, 595, True)
                text(
                    frame,
                    "Source   " + clock(t0 + k / fps) + ("     held" if k < j else ""),
                    702,
                    184,
                    23,
                    MUTED,
                )
                for b, (s, label, c) in enumerate(
                    [(obs, "Observed", (240, 250, 28)), (pred, "Modeled", (35, 125, 255))]
                ):
                    y = 292 + 129 * b
                    cv.circle(frame, (731, y - 10), 14, INK, 5, cv.LINE_AA)
                    cv.circle(frame, (731, y - 10), 13, c, 5, cv.LINE_AA)
                    text(frame, label, 766, y, 29, INK, 320, True)
                    text(frame, f"{s:.2f} s", 1150, y, 30, INK, 180, True)
                    cv.rectangle(frame, (716, y + 27), (1300, y + 39), (222, 223, 209), -1)
                    cv.rectangle(
                        frame,
                        (716, y + 27),
                        (716 + round(584 * min(s, elapsed) / max(obs, pred)), y + 39),
                        TEAL if b == 0 else ORANGE,
                        -1,
                    )
                text(
                    frame,
                    f"Model   {abs(pred - obs):.2f} s " + ("early" if pred < obs else "late"),
                    702,
                    565,
                    32,
                    ORANGE,
                    600,
                    True,
                )
                text(frame, "Both markers stop at the second line.", 702, 642, 22, MUTED)
                text(
                    frame,
                    "Estimated scale   /   unseen motion is excluded",
                    702,
                    693,
                    21,
                    MUTED,
                    602,
                )
                stream.write(frame.tobytes())
    probe(root / "prediction.mp4", 1350)
