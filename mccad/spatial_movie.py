"""Orthographic review of solver states. Arrows, wall contours and marker stripes use world coordinates."""

import math

import cv2 as cv
import numpy as np

from .contact_model import solve
from .packages import save
from .video_frames import probe, writer
from .video_render import BG, INK, MUTED, ORANGE, TEAL, WHITE, text


def label(img, s, x, y, size=22, color=INK, width=500):
    text(img, s, x, y, size, color, width, size >= 25)


def sphere(frame, x, y, rad, orientation, basis, compressed):
    h, w = frame.shape[:2]
    x0 = max(0, x - rad)
    x1 = min(w, x + rad + 1)
    y0 = max(0, y - rad)
    y1 = min(h, y + rad + 1)
    if x1 <= x0 or y1 <= y0:
        return
    v, u = np.ogrid[y0 - y : y1 - y, x0 - x : x1 - x]
    u = u / rad
    v = -v / rad
    q = 1 - u * u - v * v
    keep = q >= 0
    z = np.sqrt(np.maximum(q, 0))
    # The painted band rotates with the integrated spin axis.
    a, b, c = basis @ np.array(orientation)
    dot = u * a + v * b + z * c
    light = np.maximum(0, -0.40 * u + 0.68 * v + 0.61 * z)
    shade = 0.57 + 0.45 * light
    tile = frame[y0:y1, x0:x1]
    color = shade[:, :, None] * np.array([29.0, 184.0, 249.0])
    dark = (abs(dot) < 0.041) | (dot > 0.966)
    color[dark] = np.array([82.0, 78.0, 42.0]) * shade[dark, None]
    color += (45 * light**25)[:, :, None]
    tile[keep] = np.uint8(np.minimum(255, color[keep]))
    if compressed > 0.055:
        cv.circle(frame, (x, y), rad, ORANGE, 2, cv.LINE_AA)


def scene(w, h, c, state, az=0.0, elev=0.82, close=False, show_reference=None):
    d = c["diameter"]
    walls = [np.array(q) / d for q in c["walls"]]
    t, rotation, items = state
    co, si = math.cos(az), math.sin(az)
    s, l = math.sin(elev), math.cos(elev)
    basis = np.array([[co, si, 0], [-si * s, co * s, l], [si * l, -co * l, s]])
    r = c["roller_radius"] / d
    u = c["outlet"] / d
    reach = c["drum_half"] / d
    y = c["roller_y"] / d
    height = c["height"] / d
    far = max(1.9, max(0, -min(p[0] for p in c["positions"]) / d) + 0.74)
    if close:
        far = 1.35
    xf = max(u + c["half_width"] / d + 0.35, max(q[:, 0].max() for q in walls) + 0.15)
    center = np.array([(xf - far) / 2, 0.24, 0.45])
    scale = min(
        (w - 24) / (far + xf + 0.4), (h - 16) / (2.72 * s + 1.63 * l + abs(si) * (far + xf))
    )

    def xy(points):
        q = (np.asarray(points) - center) @ basis[:2].T
        return np.int32(np.round(q * [scale, -scale] + [w / 2, h * 0.547]))

    def pt(*args):
        return tuple(xy(args))

    def poly(points, col, edge=None):
        verts = xy(points)
        cv.fillPoly(im, [verts], col, cv.LINE_AA)
        if edge:
            cv.polylines(im, [verts], True, edge, 1, cv.LINE_AA)

    im = np.full((h, w, 3), (247, 246, 241), np.uint8)
    y0, y1 = -0.94, c["finish"] / d + 0.47
    poly([[-far, y0, -0.11], [xf, y0, -0.11], [xf, y1, -0.11], [-far, y1, -0.11]], (117, 103, 85))
    poly([[-far, y0, 0], [xf, y0, 0], [xf, y1, 0], [-far, y1, 0]], (218, 220, 210), (155, 153, 136))
    for a in np.arange(-far + (t * c["speed"] / d) % 0.5, min(u, xf), 0.5):
        cv.line(im, pt(a, y0 + 0.05, 0), pt(a, y1 - 0.05, 0), (201, 204, 191), 1, cv.LINE_AA)
    for a in np.arange(-far + 0.26, u - 0.25, 1.0):
        cv.arrowedLine(
            im,
            pt(a, 0.01, 0),
            pt(a + 0.35, 0.01, 0),
            (157, 164, 149),
            2,
            cv.LINE_AA,
            tipLength=0.42,
        )
    for a in np.arange((t * c["speed"] / d) % 0.5, y1, 0.5):
        cv.line(im, pt(u - 0.57, a, 0), pt(u + 0.57, a, 0), (174, 180, 163), 1)
    # Draw the exposed crown of the motorized roller, including its angular phase.
    level = c["crown"] / d - r
    for a, b in zip(np.linspace(-1.571, 1.571, 41)[:-1], np.linspace(-1.571, 1.571, 41)[1:]):
        if c["crown"] <= 0.0 or r * math.cos(a) + level < -0.008:
            continue
        surface = [
            (u + offset, y - r * math.sin(theta), level + r * math.cos(theta))
            for theta, offset in [(a, -reach), (a, reach), (b, reach), (b, -reach)]
        ]
        poly(surface, (60, 75, 80) if math.cos(8 * (a - rotation)) < 0.6 else (154, 167, 159))
    cv.line(
        im,
        pt(u - c["half_width"] / d, c["finish"] / d, 0.01),
        pt(u + c["half_width"] / d, c["finish"] / d, 0.01),
        TEAL,
        4,
        cv.LINE_AA,
    )
    if show_reference is not None:
        cv.polylines(
            im, [xy([[a / d, b / d, 0.03] for a, b in show_reference])], False, (144, 141, 131), 2
        )

    def wall(pts, col):
        base = np.c_[pts, np.zeros(len(pts))]
        cap = base + [0, 0, height]
        for i in range(len(pts) - 1):
            poly([base[i], base[i + 1], cap[i + 1], cap[i]], col)
        cv.polylines(im, [xy(cap)], False, INK, 4, cv.LINE_AA)
        cv.polylines(im, [xy(cap)], False, (177, 196, 171), 2, cv.LINE_AA)

    wall(walls[1], (155, 160, 148))
    particles = sorted(
        [(basis[2] @ np.array(obj[0]), j, obj) for j, obj in enumerate(items) if obj is not None],
        key=lambda x: x[0],
    )
    for _, _, (p, _, _) in particles:
        a, b, _z = np.array(p) / d
        cv.ellipse(
            im,
            pt(a + 0.055, b - 0.027, 0),
            (int(0.47 * scale), int(0.42 * scale * s)),
            0,
            0,
            360,
            (144, 151, 136),
            -1,
            cv.LINE_AA,
        )
    for _, _, (p, marker, deform) in particles:
        px = xy(np.array(p) / d)
        sphere(im, *px, max(2, int(scale / 2)), marker, basis, deform)
    old = im.copy()
    wall(walls[0], (137, 148, 137))
    im = cv.addWeighted(im, 0.42, old, 0.58, 0.0)
    cv.polylines(
        im, [xy(np.c_[walls[0], np.full(len(walls[0]), height)])], False, TEAL, 3, cv.LINE_AA
    )
    return im


def at(run, t):
    trace = run["trace"]
    return trace[min(len(trace) - 1, round(t * 30))]


def compare_video(path, names, cases, runs, caption):
    n = len(names)
    w = 1440
    h = 150 + n * 270
    end = min(13.0, cases[0]["duration"])
    with writer(path, w, h, 24) as enc:
        for k in range(round((end + 1.3) * 24)):
            t = min(end, k / 24)
            canvas = np.full((h, w, 3), BG, np.uint8)
            canvas[:90] = INK
            label(canvas, "Outpace     /     3D CONTACT STUDY", 33, 56, 32, WHITE, 630)
            label(canvas, caption, 686, 53, 22, (184, 224, 204), 505)
            label(canvas, f"{t:05.2f} s", 1235, 57, 30, WHITE, 190)
            for j, (name, c, r) in enumerate(zip(names, cases, runs, strict=True)):
                state = at(r, t)
                y = 90 + 270 * j
                canvas[y : y + 268] = WHITE
                canvas[y : y + 268, 281:1060] = scene(779, 268, c, state, az=-0.06, elev=1.00)
                count = sum(v is not None and v <= t for v in r["exits"])
                spills = sum(v is not None and v <= t for v in r["spill_s"])
                label(canvas, name.upper(), 26, y + 75, 28, INK, 236)
                label(canvas, f"{count} / {len(r['exits'])}", 26, y + 150, 48, TEAL)
                label(canvas, f"Exits    /   {spills} off deck", 26, y + 198, 20, MUTED)
                previous = max([0] + [v for v in r["exits"] if v is not None and v <= t])
                label(canvas, "Time since exit or start", 1091, y + 73, 21, MUTED, 320)
                label(
                    canvas,
                    "Complete" if count == len(r["exits"]) else f"{t - previous:.2f} s",
                    1091,
                    y + 136,
                    36,
                    ORANGE if t - previous > 3 and count < len(r["exits"]) else TEAL,
                    310,
                )
                label(
                    canvas,
                    f"Roller    {c['speed'] * c['roller_ratio']:.2f} m/s target"
                    if c["crown"]
                    else "No roller",
                    1091,
                    y + 193,
                    20,
                    MUTED,
                    320,
                )
            label(
                canvas,
                "Simulation   /   translucent wall for visibility   /   contact compression is modeled at the surface   /   1x",
                29,
                h - 22,
                21,
                INK,
                1360,
            )
            enc.write(canvas.tobytes())
    probe(path, 1440)


def report(root, model, trials, fine, summary):
    from .spatial_transfer import case

    names = list(model["outer"])
    focus = []
    for layout in ["line", "stack"]:
        choices = [(k, v) for k, v in enumerate(trials) if v["layout"] == layout]
        if not choices:
            continue
        idx, trial = max(choices, key=lambda z: z[1]["load"])
        cases = [case(model, name, trial) for name in names]
        for c in cases:
            c.update(dt=c["dt"] / 2, record=True)
        runs = solve(cases)
        for j, r in enumerate(runs):
            if r["exits"] != fine[j][idx]["exits"]:
                raise ValueError("Playback does not match stored trial")
        save(root, layout + ".json", {"cases": cases, "outcomes": runs, "trial": idx})
        compare_video(
            root / (layout + ".mp4"),
            names,
            cases,
            runs,
            "First matched block    /    " + ("stacked" if layout == "stack" else "single file"),
        )
        focus.append(idx)
    summary["shown_cases"] = focus


def event_movie(root, source, event, c, run, registration):
    from .video import Clip, path
    from .video_frames import frames

    p = path(Clip.model_validate(source["clip"]))
    info = source["info"]
    times = sorted(v for v in run["exits"] if v is not None)
    if not times or event["gap_s"] > 27:
        return False
    lead = min(1.0, event["start_s"] - info["start_s"], times[0])
    start = event["start_s"] - lead
    fps = info["fps"]
    duration = lead + event["gap_s"] + 1.0
    with writer(root / "event.mp4", 1440, 840, fps) as enc:
        for i, im in enumerate(frames(p, info, start, duration, fps)):
            delta = i / fps - lead
            t = delta + times[0]
            from .video_render import CYAN, PEACH, point

            index = round((start - info["start_s"]) * fps) + i
            if 0 <= index < len(registration) and registration[index] is not None:
                im = im.copy()
                m = np.asarray(registration[index])
                for box, name, tint in zip(
                    event["windows"], ["Queue", "Outlet"], [CYAN, PEACH], strict=True
                ):
                    x0, y0, x1, y1 = box
                    corners = np.array(
                        [point(m, q) for q in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]], np.int32
                    )
                    cv.polylines(im, [corners], True, INK, 6, cv.LINE_AA)
                    cv.polylines(im, [corners], True, tint, 3, cv.LINE_AA)
                    x0, y0 = corners[0]
                    cv.rectangle(im, (x0 - 2, y0 - 32), (x0 + 85, y0 - 1), INK, -1)
                    label(im, name, x0 + 3, y0 - 9, 20, tint, 80)
            h, w = im.shape[:2]
            s = min(496 / w, 738 / h)
            img = np.full((840, 1440, 3), BG, np.uint8)
            a, b = round(w * s), round(h * s)
            x = (496 - a) // 2
            y = 100 + (738 - b) // 2
            img[y : y + b, x : x + a] = cv.resize(im, (a, b))
            img[:100] = INK
            label(img, "Recorded    /    " + f"{i / fps + start:.2f} s", 28, 61, 32, WHITE, 450)
            label(img, "3D model    /    reference guide", 535, 61, 32, WHITE, 645)
            label(img, f"{delta:+05.2f} s", 1240, 61, 32, WHITE, 185)
            img[144:602, 500:] = scene(940, 458, c, at(run, t), -0.15, 0.96)
            label(
                img,
                "Video    /    "
                + (
                    "before gap"
                    if delta < 0
                    else ("outlet occupied again" if event["next_pulse"] else "interval ended")
                    if delta >= event["gap_s"]
                    else "no outlet detection"
                ),
                547,
                661,
                27,
                ORANGE,
                835,
            )
            count = sum(a <= t for a in times)
            status = f"{count} of {len(run['exits'])} modeled exits"
            if len(times) > 1 and t >= times[1]:
                status += f"    /    next exit after {times[1] - times[0]:.2f} s"
            label(img, status, 547, 713, 27, TEAL, 865)
            label(
                img,
                "Clock zero aligns the start of the observed gap with the first modeled exit.",
                547,
                774,
                21,
                INK,
                859,
            )
            label(
                img,
                "Different starting loads and detection methods. No measured motor commands.",
                547,
                809,
                20,
                MUTED,
                870,
            )
            enc.write(img.tobytes())
    probe(root / "event.mp4", 1440)
    return True


def recovery_movie(root, cases, runs, event):
    """Show post-selected extreme with an additional smaller step when available."""
    span = cases[0]["duration"]
    w = 1440
    h = 250 + 360 * len(runs)
    with writer(root / "recovery.mp4", w, h, 20) as enc:
        for j in range(round(span * 10) + 20):
            t = min(span, j * 0.1)
            im = np.full((h, w, 3), BG, np.uint8)
            im[:87] = INK
            label(im, "Outpace    /    Longest reference recovery", 33, 56, 32, WHITE, 985)
            label(im, f"{t:05.2f} s    /    2x", 1124, 55, 28, WHITE, 275)
            label(
                im,
                f"Recorded outlet gap    {event['gap_s']:.2f} s      /      same initial conditions at each time step",
                32,
                139,
                26,
                INK,
                1352,
            )
            for k, (c, r) in enumerate(zip(cases, runs, strict=True)):
                y = 166 + k * 360
                im[y : y + 354] = WHITE
                im[y : y + 354, :880] = scene(880, 354, c, at(r, t), -0.06, 1.04)
                times = sorted(a for a in r["exits"] if a is not None and a <= t)
                label(im, f"{c['dt'] * 1000:.3g} ms integration step", 919, y + 70, 26, INK, 488)
                label(im, f"{len(times)} / {len(r['exits'])} exits", 919, y + 144, 38, TEAL, 481)
                msg = (
                    f"Since last exit    {t - times[-1]:.2f} s"
                    if times and len(times) < len(r["exits"])
                    else ("Complete" if times else "Waiting for first exit")
                )
                label(im, msg, 919, y + 224, 24, ORANGE, 481)
                label(
                    im,
                    f"Longest resumed gap    {r['recovered_gap_s']:.2f} s",
                    919,
                    y + 297,
                    22,
                    MUTED,
                    482,
                )
            label(
                im,
                "Selected after simulation for diagnosis. The contact model and the camera use different exit tests.",
                33,
                h - 31,
                22,
                INK,
                1360,
            )
            enc.write(im.tobytes())
    probe(root / "recovery.mp4", w)


def compare_beds(root, model, guide, hw, trial):
    from .spatial_transfer import case

    configs = [{}, hw, {"crown": 0.0}]
    cases = [
        case(model, guide, trial, change) | {"record": True, "dt": model["fitted"]["dt"] / 2}
        for change in configs
    ]
    runs = solve(cases)
    save(root, "bed-check.json", {"cases": cases, "outcomes": runs, "design": guide})
    names = [f"{1000 * c['crown']:.2f} mm" for c in cases[:2]] + ["Bed alone"]
    compare_video(root / "bed-check.mp4", names, cases, runs, guide + "    /    roller exposure")
