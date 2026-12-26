"""Replay the first pickup and outcome from examples.reefscape. Uses Pillow and ffmpeg."""

import argparse
import bisect
import json
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

INK, TEAL, SLATE = "#10263b", "#007a74", "#486173"
GREEN, WHITE, LIGHT = "#14a995", "#f3f8fa", "#cddde7"
GOLD, RED = "#ef962d", "#b83723"


@lru_cache(None)
def font(size, bold):
    for family in (
        "/System/Library/Fonts/Supplemental/Arial" + (" Bold" if bold else ""),
        "DejaVuSans" + ("-Bold" if bold else ""),
    ):
        try:
            return ImageFont.truetype(family + ".ttf", size)
        except OSError:
            pass
    raise RuntimeError("Install Arial or DejaVu Sans to render the replay")


def replay(data, out):
    study = json.loads((data / "study.json").read_text())
    hybrid = study["recommended_for_review"]
    if not hybrid or {r["id"] for r in study["parents"]} != {"parent-fiddler", "parent-bearracuda"}:
        raise ValueError("Replay requires the 2025 example study")
    records = {}
    for mode in ["field", "alternate"]:
        for robot in ["parent-bearracuda", hybrid]:
            run = json.loads((data / (robot + "-" + mode + ".json")).read_text())
            records[robot, mode] = run, [f["t_s"] for f in run["frames"]]
    base = records["parent-bearracuda", "field"][0]
    adjusted = records["parent-bearracuda", "alternate"][0]
    stop = base["events"][1]["xy"][0]
    shift = round(1000 * (adjusted["events"][1]["xy"][0] - stop))
    piece_x = base["inputs"]["routine"]["pieces"][0][0]
    tolerance = base["inputs"]["routine"]["pickup_tolerance_m"]
    fps = 24
    frames = 18 * fps
    proc = subprocess.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            "1440x900",
            "-framerate",
            str(fps),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "17",
            "-movflags",
            "+faststart",
            str(out),
        ],
        stdin=subprocess.PIPE,
    )

    def text(x, y, s, size=24, color=INK, bold=True):
        d.text((x, y), s, fill=color, font=font(size, bold), anchor="lt")

    def panel(left, robot, mode, t):
        run, times = records[robot, mode]
        frame = run["frames"][bisect.bisect_right(times, t) - 1]
        spec = run["inputs"]
        event = run["events"][1]
        x, y = frame["xy"]
        px, py = spec["routine"]["pieces"][0]

        def screen(a, b):
            return left + 384 + (a - 7.05) * 217, 438 - (b - 5.23) * 217

        d.rounded_rectangle([left, 180, left + 642, 710], radius=17, fill="#e2ecf1")
        text(
            left + 28,
            210,
            "2046  /  Bearracuda" if robot.startswith("parent") else "971  /  Bearracuda intake",
            30,
        )
        for i in range(11):
            a = left + 56 + 53 * i
            d.line([(a, 273), (a, 560)], "#cddde7")
        # Fixed-heading footprint with actual recorded center and roller placement.
        hi = y + spec["half_width_m"]
        lo = y - spec["half_width_m"]
        d.rounded_rectangle(
            [screen(x - spec["rear_m"], hi), screen(x + spec["front_m"], lo)], radius=10, fill=INK
        )
        for k in [-1, 1]:
            for m in [-1, 1]:
                a, b = screen(x + k * 0.26, y + m * 0.27)
                d.rounded_rectangle([a - 17, b - 7, a + 17, b + 7], radius=4, fill="#557795")
        a, b = screen(x, y)
        d.ellipse([a - 6, b - 6, a + 6, b + 6], WHITE)
        roller = x + spec["pickup_x_m"]
        a, b = screen(roller, y)
        d.rounded_rectangle([a - 6, b - 56, a + 6, b + 56], radius=6, fill=GREEN)
        a, b = screen(px, py)
        r = tolerance * 217
        d.ellipse([a - r, b - r, a + r, b + r], outline=GOLD, width=3)
        if 0 in frame["on_floor"]:
            d.ellipse([a - 13, b - 13, a + 13, b + 13], fill=GOLD)
        else:
            a, b = screen(x - 0.14, y)
            d.ellipse([a - 13, b - 13, a + 13, b + 13], fill=GOLD)
        d.rectangle([left + 3, 564, left + 639, 692], "#e2ecf1")
        error = round(1000 * (piece_x - event["xy"][0] - spec["pickup_x_m"]))
        arrived = t >= event["t_s"] - spec["routine"]["pickup_s"]
        done = t >= event["t_s"]
        s = f"{abs(error)} mm short" if error else "On target"
        text(left + 28, 585, s if arrived else "Approaching the stop", 29)
        taken = event["status"] == "collected"
        text(
            left + 28,
            642,
            ("Collected" if taken else "Missed") if done else f"Stop at x = {event['xy'][0]:.3f} m",
            26,
            TEAL if not done or taken else RED,
        )

    try:
        for i in range(frames):
            img = Image.new("RGB", (1440, 900), WHITE)
            d = ImageDraw.Draw(img)
            t = i / fps
            text(55, 43, "Outpace     /     ROUTE COMPARISON", 21, TEAL)
            text(1210, 43, "STUDY   /   74", 20, SLATE)
            if t < 12:
                second = t >= 6
                mode = "alternate" if second else "field"
                text(
                    53,
                    92,
                    "Match the stops to each roller"
                    if second
                    else "Start with the same pickup stops",
                    47,
                )
                for j, robot in enumerate(["parent-bearracuda", hybrid]):
                    panel(55 + j * 688, robot, mode, min(4.36, 2.99 + (t % 6) * 0.38))
                sub = (
                    f"Bearracuda moves {shift} mm farther forward"
                    if second
                    else f"The orange circle marks the {tolerance * 1000:.0f} mm pickup tolerance"
                )
                note = (
                    "Both robots now reach the first floor piece. The drive and intake hardware are unchanged."
                    if second
                    else "The teal bar marks the roller in each CAD pose. The white dot tracks the chassis center."
                )
            else:
                text(53, 92, "Would you still change the hardware?", 47)
                for x, s in [
                    (75, "ROBOT  /  INTAKE"),
                    (730, "FIXED STOPS"),
                    (1040, "ADJUSTED STOPS"),
                ]:
                    text(x, 225, s, 22, SLATE)
                labels = [
                    "971  /  original",
                    "2046  /  original",
                    "971  /  2046 intake",
                    "2046  /  971 intake",
                ]
                for j, row in enumerate(study["parents"] + study["finalists"]):
                    y = 310 + j * 101
                    d.line([(60, y - 31), (1375, y - 31)], LIGHT, 2)
                    text(75, y, labels[j], 32)
                    for x, field in [(735, "field"), (1045, "alternate_pickup_route")]:
                        n = row[field]["scored"]
                        text(x, y, f"{n} of 3", 33, TEAL if n == 3 else SLATE)
                sub = "Test the stops first. Then check 971 with its intake deployed."
                note = "Simulated L1 drops with ideal handoff. The supplied 971 pose is raised. This test cannot rank real robots."
            d.rectangle([0, 746, 1440, 900], INK)
            d.rectangle([0, 746, 1440 * (i + 1) / frames, 751], GREEN)
            text(54, 788, sub, 31, WHITE)
            text(54, 845, note, 24, LIGHT, False)
            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code:
        raise RuntimeError("ffmpeg could not encode the replay")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("data", type=Path, help="Folder containing study.json and the field traces")
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    replay(args.data, args.output)
