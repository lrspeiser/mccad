"""Film the frozen screen and one signed study's first retest. No invented motion."""

import unicodedata

import cv2 as cv
import numpy as np

from .video_frames import probe, writer
from .video_render import text

BG = (37, 26, 16)
FG = (247, 245, 235)
SOFT = (192, 173, 147)
LINE = (80, 63, 46)
TEAL = (186, 220, 76)
BLUE = (245, 180, 119)
GOLD = (90, 196, 255)
W, H, FPS = 1280, 720, 20


def label(im, value, x, y, size=21, color=FG, width=1150, bold=False):
    clean = (
        unicodedata.normalize("NFKD", str(value).replace("×", "x"))
        .encode("ascii", "replace")
        .decode()
    )
    text(im, clean, x, y, size, color, width, bold)


def base(summary, chapter, title):
    im = np.full((H, W, 3), BG, dtype=np.uint8)
    label(im, "OUTPACE    /    SYSTEM STUDY    /    " + chapter, 52, 48, 19, TEAL, 660, True)
    label(im, summary["title"], 768, 48, 19, SOFT, 448)
    cv.line(im, (52, 72), (1228, 72), LINE, 1)
    label(im, title, 52, 142, 45, FG, 1160, True)
    cv.line(im, (52, 646), (1228, 646), LINE, 1)
    label(
        im,
        "Assumed rates and outages    /    Discrete queue model    /    No physical validation",
        52,
        686,
        19,
        SOFT,
    )
    return im


def rankings(s, t):
    im = base(
        s, "01   LAYOUT SEARCH", f"{s['generated']:,} layouts  /  {s['simulated']:,} simulated"
    )
    label(
        im,
        f"{s['eligible']:,} passed limits    |    {s['trial_count']:,} search and retest runs    |    {s['mode']}    |    {s['duration_s']:g} s",
        52,
        190,
        23,
        SOFT,
    )
    key = s["objective"]
    label(
        im,
        f"{key.replace('_', ' ').upper()}     /     {s['item'].upper()} PER SECOND",
        52,
        252,
        18,
        SOFT,
        650,
    )
    label(im, "SEARCH", 914, 252, 18, SOFT, 115)
    label(im, "RETEST", 1086, 252, 18, SOFT, 130)
    rows = s["finalists"][:6]
    peak = max(0.01, max(r["holdout"][key] for r in rows))
    for i, r in enumerate(rows):
        y = 299 + i * 49
        color = TEAL if i == 0 else BLUE
        label(im, f"{i + 1:02}", 52, y, 20, color)
        label(im, r["name"], 106, y, 20, FG, 514)
        amount = r["holdout"][key] / peak * min(1, max(0, 2.5 * t - i * 0.09))
        cv.rectangle(im, (654, y - 15), (870, y - 3), LINE, -1)
        if amount > 0:
            cv.rectangle(im, (654, y - 15), (654 + round(216 * amount), y - 3), color, -1)
        label(im, f"{r['screen'][key]:.2f}", 914, y, 23, FG, 127)
        label(im, f"{r['holdout'][key]:.2f}", 1086, y, 23, color, 127, True)
    note = {
        "ranking_changed": "A different design led the retest. Investigate before choosing.",
        "no_output": "No retested layout produced a positive objective.",
    }.get(s["status"], "The proposed design led or tied on the retest.")
    label(im, "01 = frozen proposal. " + note, 52, 615, 21, GOLD, 1160)
    return im


def replay(s, trial, t):
    trace = trial["trace"]
    i = min(len(trace) - 1, int(len(trace) * min(1, t * 1.12)))
    seconds, arrivals, stored, staged, exits, stops = trace[i]
    m = s["mission"]
    phase = s["mode"]
    if phase == "cycle":
        phase = (
            "Collect"
            if seconds <= m["collect_s"]
            else ("Travel" if seconds <= m["collect_s"] + m["travel_s"] else "Unload")
        )
    im = base(
        s,
        "02   FIRST RETEST",
        f"{phase.capitalize()}    /    {seconds:.2f} s of {s['duration_s']:g} s",
    )
    label(
        im,
        "First retest of the proposed design   /   Raw item counts before expected yield",
        52,
        189,
        23,
        SOFT,
    )
    for j, (title, value) in enumerate(
        zip(
            ["Admitted", "In storage", "Staged", "Departed"],
            [arrivals, stored, staged, exits],
            strict=True,
        )
    ):
        x = 52 + j * 299
        label(im, title, x, 252, 20, SOFT)
        label(im, value, x, 315, 51, TEAL if j == 3 else FG, 240, True)
    cv.line(im, (52, 542), (1228, 542), LINE, 1)
    peak = max(trace[-1][1], 1)
    for col, color in ((1, BLUE), (4, TEAL)):
        points = [(52, 542)] + [
            (52 + round(1176 * (k + 1) / len(trace)), 542 - round(185 * r[col] / peak))
            for k, r in enumerate(trace[: i + 1])
        ]
        cv.polylines(im, [np.array(points, dtype=np.int32)], False, color, 3, cv.LINE_AA)
        cv.circle(im, points[-1], 5, color, -1, cv.LINE_AA)
    label(im, "Cumulative admitted", 52, 603, 22, BLUE)
    label(im, "Cumulative departed", 370, 603, 22, TEAL)
    label(im, f"Lane stops    {stops}", 940, 603, 22, GOLD, 260)
    return im


def limits(s, t):
    d = s["diagnosis"]
    r = s["finalists"][0]
    im = base(s, "03   BOTTLENECK TEST", "Which change helps?")
    label(
        im,
        "One change per trial group   /   Mean gain in "
        + s["item"]
        + "/s   /   Resource limits relaxed",
        52,
        192,
        22,
        SOFT,
    )
    scale = max(0.01, max(abs(c["delta_per_s"]) for c in d["changes"]))
    for i, c in enumerate(d["changes"]):
        y = 261 + i * 58
        v = c["delta_per_s"]
        k = c["change"]
        label(im, "Remove stops" if k == "no_stops" else "+25% " + k, 52, y, 23)
        x = 735 + round(315 * v / scale * min(1, t * 2.6))
        cv.line(im, (735, y - 25), (735, y + 4), SOFT, 1)
        if x != 735:
            cv.rectangle(
                im, (min(735, x), y - 19), (max(735, x), y - 2), TEAL if v > 0 else GOLD, -1
            )
        label(im, f"{v:+.3f}", 1095, y, 23, FG, 120)
    label(im, d["next_test"], 52, 561, 22, TEAL, 1150, True)
    label(
        im,
        f"Retest mean {r['holdout']['mean']:.2f}   /   Finer step {r['half_step_mean']:.2f}   /   "
        + ("Step sensitivity flagged" if s["step_warning"] else "Physical checks still open"),
        52,
        607,
        22,
        GOLD,
    )
    return im


def render(summary, trial, path):
    with writer(path, W, H, FPS) as out:
        for chapter, n in [(rankings, 6), (replay, 9), (limits, 6)]:
            for k in range(FPS * n):
                t = k / (FPS * n - 1)
                frame = chapter(summary, trial, t) if chapter is replay else chapter(summary, t)
                out.write(frame.tobytes())
    return probe(path, W)
