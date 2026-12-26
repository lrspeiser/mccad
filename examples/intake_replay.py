"""Plot a signed-study evidence export. Diagrams use the same axes, contacts and pipe path as the MCP results."""

import argparse
import json
import math
import subprocess
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw

from examples.reefscape_replay import GOLD, GREEN, INK, LIGHT, RED, SLATE, TEAL, WHITE, font

CASES = ["971", "971", "short", "971-2046", "2046-971"]
TITLES = [
    "Can the wheel reach the coral?",
    "How much does the upper roller need to move?",
    "Try a shorter swing",
    "Move the 2046 intake onto 971",
    "Move the 971 intake onto 2046",
]
CAPTIONS = [
    (
        "Four degrees can change a pickup.",
        "The orange ring is the full star envelope. The coral rests on the floor. Encoder zero is unknown.",
    ),
    (
        "Watch how far the upper roller swings back after it grabs the piece.",
        "The pipe is held at the modeled gap. Overlap measures required relief. Spring force and slip are unknown.",
    ),
    (
        "The revised stow avoids the five original contact pairs in this sweep.",
        "Check real stops, start size and tubing tension. The source has two overlapping motor occurrences.",
    ),
    (
        "The elevated intake misses. A deeper stop restores reach in the model.",
        "The pivot plates hit standoffs from −5°. Red pipe outlines indicate contacts requiring review.",
    ),
    (
        "This span exceeds the length of a coral. The trial also encounters the axle.",
        "Both swaps need transfer work. The field replay scores the preload only when unverified pickups are disabled.",
    ),
]


def plot(series, stage, t):
    def ease(value):
        return (1 - math.cos(math.pi * min(1, max(0, value)))) / 2

    img = Image.new("RGB", (1440, 900), WHITE)
    d = ImageDraw.Draw(img)

    def label(x, y, text, size=24, color=INK, b=True):
        while font(size, b).getlength(text) > 1390 - x and size > 15:
            size -= 1
        d.text((x, y), text, font=font(size, b), fill=color)

    def line(a, b, color=SLATE, w=3):
        d.line([a, b], fill=color, width=w)

    def node(p, r, fill, outline=None, width=3):
        d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=fill, outline=outline, width=width)

    name = CASES[stage]
    data = series[name]
    s = data["summary"]
    h = data["handoff"]
    c = data["config"]
    hinge = c["hinge"]
    a = s["axis_xz_mm"]
    r = h["rollers"]
    upper = r["upper"]
    bottom = r["lower"]
    od = c["od_mm"]
    label(54, 40, "Outpace    /    INTAKE STUDY     +     REEFSCAPE", 19, TEAL)
    label(1170, 40, f"TEST     {stage + 1:02d}    /    05", 19, SLATE)
    label(54, 99, TITLES[stage], 45)
    d.rounded_rectangle((940, 206, 1385, 700), radius=22, fill="#e4eef3")
    d.rectangle((0, 741, 1440, 900), fill=INK)
    label(55, 776, CAPTIONS[stage][0], 31, WHITE)
    label(55, 835, CAPTIONS[stage][1], 23, LIGHT, False)
    d.rectangle((0, 738, round((stage + t) * 288), 743), fill=GREEN)
    scale = 1.45 if stage < 3 else 0.79
    x0 = 273 if stage < 3 else 215

    def xy(p):
        return (round(50 + (p[0] - x0) * scale), round(652 - p[1] * scale))

    def dim(x, z, k, color):
        line(xy([x, z]), xy([x, k]), color, 4)
        for end in [z, k]:
            line(xy([x - 6, end]), xy([x + 6, end]), color)

    def facts(group, number, sub, items, color=TEAL):
        label(972, 248, group, 19, SLATE)
        label(972, 310, number, 53, color)
        label(972, 384, sub, 22, INK, False)
        line((972, 446), (1348, 446), LIGHT, 3)
        for i, txt in enumerate(items):
            label(972, 480 + i * 57, txt, 22, SLATE if i == 2 else INK, i != 2)

    for z in [0, 100, 200, 300]:
        y = xy([0, z])[1]
        line((55, y), (897, y), LIGHT if z else SLATE, 2)
        label(48, y - 23, str(z), 16, SLATE)
    label(
        55,
        672,
        "SIDE VIEW    /    mm       •       ROLLER ENVELOPES AND PRESCRIBED PIECE POSITION",
        16,
        SLATE,
    )
    pipe = [upper[0], od / 2]
    border = INK
    if stage in (0, 2):
        lo, hi = (-16, -20) if stage == 0 else (-20, -23)
        angle = round(lo + (hi - lo) * ease(t * 1.45 - 0.16))
        pose = next(p for p in h["sensitivity"] if p["angle_deg"] == angle)
        upper = pose["upper"]
        bottom = pose["lower"]
        pipe = [upper[0], od / 2]
        e = pose["upper_engagement_mm"]
        dim(upper[0] + 84, od, od - e, RED if e < 0 else TEAL)
        facts(
            "971    /    STOP TEST",
            f"{abs(e):.1f} mm",
            "above the piece" if e < 0 else "of geometric engagement",
            [
                f"Pickup angle   {angle}°",
                f"Floor margin   {pose['floor_mm']:.1f} mm",
                "Stow   +102°" if not stage else "Stow   +86°",
            ],
            RED if e < 0 else TEAL,
        )
    elif stage == 1:
        pin = h["rocker"]["axis_xz_mm"]
        deg = math.radians(s["stop_deg"])
        x, z = pin[0] - a[0], pin[1] - a[1]
        tip = [
            a[0] + x * math.cos(deg) - z * math.sin(deg),
            a[1] + z * math.cos(deg) + x * math.sin(deg),
        ]
        state = h["rocker"]["samples"][round(4 * ease(t * 1.5 - 0.15))]
        upper = state["upper"]
        pipe = r["nip"]
        line(xy(tip), xy(upper), GOLD, 13)
        node(xy(tip), 10, INK)
        label(*xy([tip[0] - 97, tip[1] + 37]), "Bushing", 21, SLATE)
        facts(
            "971    /    AFTER CONTACT",
            f"{state['required_flex_mm']:.1f} mm",
            "combined profile overlap",
            [
                f"Opening   +{state['angle_deg']:g}°",
                f"Core gap at rest   {s['core_gap_mm']:.1f} mm",
                "Full wheel radius assumed",
            ],
        )
    else:
        if stage == 3 and t > 0.30:
            s = series["lower"]["summary"]
            h = series["lower"]["handoff"]
            r = h["rollers"]
            upper = r["upper"]
            bottom = r["lower"]
        path = h["path_xz_mm"]
        rx = c["receiver_xz_mm"]
        guide = [
            hinge["exit_xz_mm"][0] + data["candidate"]["shift_mm"],
            hinge["exit_xz_mm"][1] + data["candidate"]["lift_mm"],
        ]
        d.line([xy(p) for p in path], fill=SLATE, width=3)
        line(xy(guide), xy(rx), RED, 7)
        for p, txt, offset in [(guide, "Guide", 0), (rx, "Inlet", -37)]:
            node(xy(p), 9, INK)
            label(*xy([p[0] + offset, p[1] + 70]), txt, 20, INK)
        j = round((len(path) - 1) * ease((t - 0.33) * 1.75 if stage == 3 else t * 1.3))
        pipe = path[j]
        if pipe[0] + od / 2 > x0 + 1070:
            pipe = None
        hits = [e for e in h["trials"][0]["contacts"] if e["kind"] != "flex" and j in e["frames"]]
        if hits:
            border = RED
        e = s["upper_engagement_mm"]
        facts(
            "TRANSFER    /    CROSSWISE",
            f"{s['span_mm']:.0f} mm",
            "from guide to inlet",
            [
                f"Stop   {s['stop_deg']:g}°",
                f"Engagement   {e:+.1f} mm",
                f"Contacts to review   {len(hits)}",
            ],
            RED,
        )
        label(56, 226, "CONTACT PROBE     /     FORCED PATH", 19, SLATE)
        if hits:
            label(56, 265, hits[0]["name"][:43], 20, RED)
    line(xy(a), xy(bottom), TEAL, 11)
    node(xy(a), 12, INK)
    label(*xy([a[0] - 34, a[1] + 43]), "Hinge", 19, SLATE)
    for p, key in [(bottom, "lower"), (upper, "upper")]:
        node(xy(p), hinge[key + "_radius_mm"] * scale, "#ffe1b2", GOLD, 4)
        node(xy(p), hinge[key + "_core_radius_mm"] * scale, TEAL)
        node(xy(p), 4, WHITE)
    if pipe:
        node(xy(pipe), scale * od / 2, None, border, max(4, round(scale * (od - c["id_mm"]) / 2)))
    return img


def render(source, out):
    with ZipFile(source) as arc:
        series = {
            k: {
                n: json.loads(arc.read(f"{k}/{n}.json"))
                for n in ("config", "summary", "handoff", "candidate")
            }
            for k in set(CASES + ["lower"])
        }
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1440x900",
        "-r",
        "20",
        "-i",
        "-",
        "-vcodec",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as p:
        for stage in range(len(TITLES)):
            for j in range(100):
                p.stdin.write(plot(series, stage, j / 99).tobytes())
        p.stdin.close()
        if p.wait():
            raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    opts = parser.parse_args()
    render(opts.source, opts.output)
