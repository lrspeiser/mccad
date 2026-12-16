"""Metric orthographic views of installed contact surfaces and solver states."""

import math

import cv2 as cv
import numpy as np

from .spatial_movie import BG, INK, MUTED, ORANGE, TEAL, WHITE, label
from .video_frames import probe, writer

COLORS = [
    (178, 142, 66),
    (121, 145, 14),
    (39, 101, 222),
    (183, 114, 89),
    (186, 114, 89),
    (134, 111, 105),
]


def basis(az, el):
    c, s = math.cos(az), math.sin(az)
    a, b = math.cos(el), math.sin(el)
    return np.array([[c, s, 0], [-s * b, c * b, a], [s * a, -c * a, b]])


def paint_roller(img, p, q, r, col):
    a, b = np.array(p), np.array(q)
    A, B = tuple(a), tuple(b)
    r = max(2, round(r))
    side = np.array([a[1] - b[1], b[0] - a[0]]) / max(1.0, np.linalg.norm(b - a))
    cv.line(img, A, B, INK, 2 * r + 2, cv.LINE_AA)
    cv.line(img, A, B, col, 2 * r, cv.LINE_AA)
    for offset, level in [(-0.55, 0.70), (0.37, 1.24)]:
        d = np.int32(side * r * offset)
        cv.line(
            img,
            tuple(a + d),
            tuple(b + d),
            tuple(min(255, int(v * level)) for v in col),
            max(1, r // 3),
            cv.LINE_AA,
        )
    cv.circle(img, A, r, INK, -1, cv.LINE_AA)
    cv.circle(img, A, max(1, r - 1), tuple(int(x * 0.89) for x in col), -1, cv.LINE_AA)
    cv.circle(img, A, max(1, r // 4), WHITE, -1, cv.LINE_AA)


def survey_movie(root, bank):
    items = bank["rollers"]
    types = list(dict.fromkeys(a["group"] for a in items))
    coords = np.array([r[k] for r in items for k in ["start_mm", "end_mm"]])
    center = (np.max(coords, axis=0) + np.min(coords, axis=0)) / 2
    size = max(np.ptp(coords, axis=0).max(), max(r["diameter_mm"] for r in items))
    count = len(items)
    valid = [p for p in bank["opposing_pairs"] if p["minimum_solid_distance_mm"] is not None]
    pairs = valid[:1] + [p for p in bank["opposing_pairs"] if p not in valid][:1]
    if not pairs:
        pairs = valid[:2]
    rate = 24
    with writer(root / "survey.mp4", 1440, 900, rate) as enc:
        for idx in range(rate * 13):
            t = idx / rate
            im = np.full((900, 1440, 3), BG, np.uint8)
            im[:92] = INK
            im[112:807, 972:1418] = WHITE
            label(im, "Outpace    /    Roller survey", 32, 60, 35, WHITE, 690)
            label(
                im,
                "STEP    /    " + bank["source"][:12] + "    /    mm",
                947,
                57,
                23,
                (183, 230, 207),
                465,
            )
            n = min(count, 1 + int(t * count / 4.6))
            angle = -0.45 + 1.03 * math.sin(0.41 * t)
            mat = basis(angle, 0.60 + 0.22 * math.cos(t * 0.45))
            span = np.ptp((coords - center) @ mat[:2].T, axis=0)
            scale = min(861 / (span[0] + size * 0.12), 512 / (span[1] + size * 0.12))

            def xy(p, mat=mat, scale=scale):
                return np.int32((mat[:2] @ (np.asarray(p) - center)) * [scale, -scale] + [480, 441])

            for r in sorted(items[:n], key=lambda q: mat[2] @ q["center_mm"]):
                a, b = xy(r["start_mm"]), xy(r["end_mm"])
                if mat[2] @ r["axis"] > 0:
                    a, b = b, a
                paint_roller(
                    im,
                    a,
                    b,
                    r["diameter_mm"] * scale / 2,
                    COLORS[types.index(r["group"]) % len(COLORS)],
                )
            label(im, f"{n} of {count} contact surfaces", 37, 151, 29, INK, 900)
            label(im, "Installed groups", 1001, 164, 27)
            for j, key in enumerate(types[:5]):
                y = 213 + j * 49
                cv.circle(im, (1014, y - 7), 8, COLORS[j], -1, cv.LINE_AA)
                label(im, key, 1035, y, 20, INK, 172)
                label(
                    im,
                    f"{sum(r['group'] == key for r in items[:n])} rollers",
                    1223,
                    y,
                    19,
                    MUTED,
                    165,
                )
            label(im, "Outside diameters", 1000, 483, 22, MUTED)
            label(
                im,
                " / ".join(f"{d:g}" for d in sorted({round(r["diameter_mm"], 3) for r in items})),
                1001,
                528,
                27,
                INK,
                393,
            )
            if t < 5 or not pairs:
                r = items[n - 1]
                label(im, "Occurrence   " + r["instance"], 1001, 618, 21, MUTED, 390)
                label(im, f"Land   {r['length_mm']:.2f} mm", 1001, 674, 29, TEAL, 391)
                label(
                    im,
                    "XYZ    " + "   ".join(f"{v:.1f}" for v in r["center_mm"]),
                    1001,
                    728,
                    20,
                    INK,
                    392,
                )
            else:
                row = pairs[min(len(pairs) - 1, int((t - 5) / 4))]
                label(im, row["a"] + "    /    " + row["b"], 1001, 601, 21, MUTED, 395)
                label(im, f"Gap   {row['land_gap_mm']:.2f} mm", 1001, 652, 29, TEAL, 389)
                label(
                    im,
                    f"Product minus gap   {row['diameter_minus_gap_mm']:+.2f} mm",
                    1001,
                    697,
                    21,
                    INK,
                    396,
                )
                label(
                    im,
                    "Checked against both solids"
                    if row["minimum_solid_distance_mm"] is not None
                    else "Contact faces only",
                    1001,
                    754,
                    21,
                    ORANGE,
                    393,
                )
                for r in items:
                    if r["instance"] in [row["a"], row["b"]]:
                        p = xy(r["center_mm"])
                        cv.circle(
                            im,
                            tuple(p),
                            int(r["diameter_mm"] * scale * 0.5) + 8,
                            ORANGE,
                            3,
                            cv.LINE_AA,
                        )
            label(
                im,
                "Contact model    /    exterior cylindrical faces in assembly coordinates",
                35,
                784,
                23,
                MUTED,
                895,
            )
            label(
                im,
                f"Product diameter   {bank['diameter_mm']:.3f} mm      /      {sum(not r['solid_valid'] for r in items)} parent bodies flagged      /      Bare geometry does not determine grip or speed.",
                36,
                867,
                22,
                INK,
                1370,
            )
            enc.write(im.tobytes())
    probe(root / "survey.mp4", 1440)


def render_bank(w, h, base, design, angle=-0.32, elev=0.9):
    drums = base["bank"]["drums"]
    mat = basis(angle, elev)
    items = []
    for d in drums:
        v = np.array([d["half"], 0.0, 0.0])
        items.append(
            (np.array(d["center"]) - v, np.array(d["center"]) + v, d["radius"], d["ratio"])
        )
    extent = np.array([p for a, b, *_ in items for p in (a, b)])
    lo, hi = extent.min(axis=0), extent.max(axis=0)
    hi[2] += base["diameter"] * 0.93
    corners = np.array(
        [[x, y, z] for x in [lo[0], hi[0]] for y in [lo[1], hi[1]] for z in [lo[2], hi[2]]]
    )
    span = np.ptp(corners @ mat[:2].T, axis=0) + base["diameter"] * 0.49
    scale = min((w - 42) / span[0], (h - 14) / span[1])
    center = (hi + lo) * 0.5

    def xy(p):
        return np.int32((mat[:2] @ (np.asarray(p) - center)) * [scale, -scale] + [w * 0.5, h * 0.5])

    im = np.full((h, w, 3), WHITE, np.uint8)
    for a, b, r, ratio in sorted(items, key=lambda p: mat[2] @ p[0]):
        if mat[2] @ (a - b) < 0:
            a, b = b, a
        paint_roller(im, xy(a), xy(b), r * scale, COLORS[2 if ratio < 0 else 0])

    def path(points, z):
        return np.array([xy([x, y, z]) for x, y in points], np.int32)

    front = []
    for wall in design["walls"]:
        edge = path(wall, base["height"])
        bottom = path(wall, 0.0)
        layer = im.copy()
        for k in range(len(edge) - 1):
            cv.fillPoly(
                layer,
                [np.array([edge[k], edge[k + 1], bottom[k + 1], bottom[k]])],
                (131, 158, 128),
                cv.LINE_AA,
            )
        im = cv.addWeighted(layer, 0.78, im, 0.22, 0.0)
        cv.polylines(im, [edge], False, TEAL, 4, cv.LINE_AA)
        front.append(edge)
    gate = path(
        [(base["outlet"] + k * base["half_width"], base["finish"]) for k in [-1, 1]],
        base["bank"]["gate_z"][0],
    )
    cv.polylines(im, [gate], False, (58, 188, 72), 5, cv.LINE_AA)
    return im, xy, scale, mat, front


def fit_movie(root, data, fits, cfg):
    from .roller_trials import frame

    ax = frame(cfg)
    subset = [r for r in fits if r["shift_mm"] == 0]
    choices = [d for d in data["designs"] if d["shift_mm"] == 0 and d["walls"]]
    with writer(root / "fit.mp4", 1440, 890, 20) as enc:
        for m, d in zip(subset, choices, strict=True):
            hits = sorted(m["interference"], key=lambda x: -x["overlap_mm3"])
            for j in range(80):
                im = np.full((890, 1440, 3), BG, np.uint8)
                im[:96] = INK
                label(im, "Outpace     /     Installed fit", 29, 63, 34, WHITE, 767)
                label(im, m["name"].upper(), 1012, 61, 32, WHITE, 390)
                view, xy, _, _, _ = render_bank(
                    955,
                    682,
                    data["base"],
                    d,
                    -0.13 + 0.35 * math.sin(math.pi * j / 79),
                    1.16 + 0.27 * math.sin(math.pi * j / 79),
                )
                for i, item in enumerate(hits):
                    center = tuple(xy(ax @ (np.array(item["centroid_mm"]) - cfg.origin_mm) * 0.001))
                    cv.circle(view, center, 8, (55, 45, 215), -1, cv.LINE_AA)
                    cv.circle(view, center, 10, WHITE, 2, cv.LINE_AA)
                    if i < 4:
                        cv.circle(
                            view,
                            center,
                            round(16 + 6 * math.sin(0.16 * j)),
                            (54, 40, 176),
                            2,
                            cv.LINE_AA,
                        )
                im[114:796, 15:970] = view
                label(
                    im,
                    m["fit"].upper(),
                    1000,
                    179,
                    33,
                    ORANGE if m["fit"] == "blocked" else INK,
                    395,
                )
                label(im, f"{len(hits)} intersections", 1000, 249, 28, INK, 391)
                label(im, f"{len(m['unresolved'])} unresolved pairs", 1000, 293, 22, MUTED, 403)
                label(
                    im,
                    f"Roller clearance    {m['min_contact_clearance_mm']:.2f} mm",
                    1000,
                    348,
                    21,
                    TEAL,
                    410,
                )
                label(im, "Largest overlaps", 1000, 433, 24, INK, 410)
                for i, item in enumerate(hits[:4]):
                    label(im, item["name"][:33], 1000, 484 + 78 * i, 21, INK, 405)
                    label(
                        im,
                        f"{item['instance']}    {item['overlap_mm3']:.1f} mm^3",
                        1000,
                        515 + 78 * i,
                        18,
                        MUTED,
                        405,
                    )
                label(
                    im,
                    "Red dots mark intersections with installed parts. Context parts hidden. Guide mounting position assumed.",
                    28,
                    855,
                    22,
                    INK,
                    1384,
                )
                enc.write(im.tobytes())
    probe(root / "fit.mp4", 1440)


def comparison_movie(root, data, nominal, clips):
    from .spatial_movie import at, sphere

    w = 1440
    h = 930
    backgrounds = [
        render_bank(698, 300, data["base"], data["designs"][i], -0.21, 0.98) for i in nominal
    ]
    with writer(root / "comparison.mp4", w, h, 18) as enc:
        for clip in clips:
            trial = data["trials"][clip["index"]]
            duration = min(data["base"]["duration"], 10.0)
            for j in range(74):
                t = min(duration, j / 65 * duration)
                im = np.full((h, w, 3), BG, np.uint8)
                im[:85] = INK
                label(im, "Outpace    /    Measured rollers", 26, 56, 30, WHITE, 558)
                label(
                    im,
                    clip["layout"] + f"    /    {trial['speed']:.2f} m/s",
                    619,
                    53,
                    24,
                    (195, 231, 213),
                    562,
                )
                label(im, f"{t:05.2f} s", 1232, 56, 31, WHITE, 180)
                for k, (i, run, layer) in enumerate(
                    zip(nominal, clip["results"], backgrounds, strict=True)
                ):
                    x = 13 + 715 * (k % 2)
                    y = 100 + 382 * (k // 2)
                    im[y : y + 365, x : x + 698] = WHITE
                    label(im, data["designs"][i]["name"].upper(), x + 20, y + 44, 26, INK, 276)
                    passed = sum(v is not None and v <= t for v in run["exits"])
                    spills = sum(v is not None and v <= t for v in run["spill_s"])
                    label(
                        im,
                        f"{passed}/{trial['load']} exits      {spills} lost",
                        x + 330,
                        y + 43,
                        21,
                        TEAL if passed else MUTED,
                        360,
                    )
                    bg, xy, scale, mat, _ = layer
                    img = bg.copy()
                    _, _, objects = at(run, t)
                    for p, m, z in sorted(
                        (q for q in objects if q is not None), key=lambda q: mat[2] @ q[0]
                    ):
                        sphere(
                            img,
                            *xy(p),
                            max(2, round(scale * data["base"]["diameter"] / 2)),
                            m,
                            mat,
                            z,
                        )
                    im[y + 56 : y + 356, x : x + 698] = img
                label(
                    im,
                    "First matched block at the fastest input    /    accelerated playback    /    guide walls only    /    other hardware omitted",
                    23,
                    905,
                    20,
                    INK,
                    1395,
                )
                enc.write(im.tobytes())
    probe(root / "comparison.mp4", w)


def event_movie(root, data, track, event, layout, cfg):
    from .contact_model import solve
    from .roller_trials import setup
    from .spatial_movie import at, sphere
    from .video import Clip, path
    from .video_frames import frames
    from .video_render import CYAN, PEACH, point

    source = path(Clip.model_validate(track("request.json")["clip"]))
    info = track("info.json")
    observations = track("observations.json")
    fps = info["fps"]
    selected = next(
        j
        for j, x in enumerate(data["trials"])
        if x["layout"] == layout and x["pair"] == 0 and x["speed"] == max(cfg.speeds_m_s)
    )
    trial = data["trials"][selected]
    indexes = [i for i, d in enumerate(data["designs"]) if not d["shift_mm"]]
    runs = solve([setup(data["base"], data["designs"][k], trial, 2, True) for k in indexes])
    if any(
        run["exits"] != data["fine"][k][selected]["exits"]
        for k, run in zip(indexes, runs, strict=True)
    ):
        raise ValueError("Paired event replay differs from trial")
    starts = [min([x for x in r["exits"] if x is not None], default=None) for r in runs]
    lead = min(
        event["start_s"] - info["start_s"],
        1.0,
        min((v for v in starts if v is not None), default=0.0),
    )
    start = event["start_s"] - lead
    span = lead + min(event["gap_s"] + 1.2, 24.0)
    blocks = [render_bank(460, 258, data["base"], data["designs"][k], -0.18, 1.20) for k in indexes]
    with writer(root / "event.mp4", 1440, 888, fps) as enc:
        for i, original in enumerate(frames(source, info, start, span, fps)):
            t = i / fps - lead
            pos = round((start - info["start_s"]) * fps) + i
            im = np.full((888, 1440, 3), BG, np.uint8)
            im[:83] = INK
            original = original.copy()
            if 0 <= pos < len(observations) and "matrix" in observations[pos]:
                m = np.asarray(observations[pos]["matrix"])
                for box, title, col in zip(
                    event["windows"], ["Queue", "Outlet"], [CYAN, PEACH], strict=True
                ):
                    x, y, u, v = box
                    pts = np.array(
                        [point(m, q) for q in [(x, y), (u, y), (u, v), (x, v)]], np.int32
                    )
                    cv.polylines(original, [pts], True, INK, 7, cv.LINE_AA)
                    cv.polylines(original, [pts], True, col, 4, cv.LINE_AA)
                    x, y = pts[0]
                    cv.rectangle(original, (x - 1, y - 33), (x + 92, y), INK, -1)
                    label(original, title, x + 3, y - 8, 21, col, 83)
            z = min(454 / original.shape[1], 800 / original.shape[0])
            resized = cv.resize(original, None, fx=z, fy=z)
            y = 85 + (800 - len(resized)) // 2
            im[y : y + len(resized), : resized.shape[1]] = resized
            label(im, f"Video     {start + i / fps:06.2f} s", 24, 54, 30, WHITE, 420)
            label(im, "Measured rollers    /    " + layout, 489, 53, 29, WHITE, 672)
            label(im, f"{t:+.2f} s", 1220, 53, 30, WHITE, 203)
            for j, (k, r, zero, block) in enumerate(
                zip(indexes, runs, starts, blocks, strict=True)
            ):
                x = 466 + 484 * (j % 2)
                y = 96 + 338 * (j // 2)
                img, xy, scale, mat, _ = block
                q = img.copy()
                elapsed = max(0.0, t + (zero or 0.0))
                for p, marker, z in sorted(
                    [p for p in at(r, elapsed)[2] if p is not None], key=lambda a: mat[2] @ a[0]
                ):
                    sphere(
                        q,
                        *xy(p),
                        max(2, round(scale * data["base"]["diameter"] / 2)),
                        marker,
                        mat,
                        z,
                    )
                im[y : y + 321, x : x + 460] = WHITE
                im[y + 52 : y + 310, x : x + 460] = q
                label(im, data["designs"][k]["name"].upper(), x + 10, y + 38, 22, INK, 186)
                exits = sum(v is not None and v <= elapsed for v in r["exits"])
                lost = sum(v is not None and v <= elapsed for v in r["spill_s"])
                label(
                    im,
                    f"{exits} out   {lost} lost   {trial['load'] - lost - exits} left",
                    x + 212,
                    y + 38,
                    17,
                    ORANGE if lost else TEAL,
                    238,
                )
            title = (
                "Before observed gap"
                if t < 0
                else "No detected outlet pulse"
                if t < event["gap_s"]
                else "Outlet pulse returns"
                if event["next_pulse"]
                else "Observed interval ended"
            )
            label(
                im,
                title + f"    /    filmed gap   {event['gap_s']:.2f} s",
                478,
                804,
                26,
                ORANGE,
                935,
            )
            label(
                im,
                "Zero aligns each first modeled exit with the start of the camera gap. Different hardware revisions.",
                478,
                840,
                18,
                INK,
                937,
            )
            label(
                im,
                f"First block at {trial['speed']:.2f} m/s commanded. Other installed hardware excluded. No recorded motor commands.",
                478,
                873,
                18,
                MUTED,
                933,
            )
            enc.write(im.tobytes())
    probe(root / "event.mp4", 1440)
    return {
        "trial": selected,
        "first_exits_s": starts,
        "layout": layout,
        "observed_interval_s": event["gap_s"],
    }
