"""Compose motion and engineering evidence from the archived cases and render sequences."""

import argparse
import json
import math
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw

from examples.film.encode import INK, TEAL, font, studio
from examples.film.replay import RED, H, W, paint, pipe
from mccad.sequence import smooth

FPS = 18
EX = Path(__file__).parents[1]


def still(root, name, i):
    return (
        Image.open(root / f"{name}-{i:03}.png")
        .convert("RGBA")
        .resize((W, H), Image.Resampling.LANCZOS)
    )


def cross(folder, trial, angle):
    offset = trial["offset_mm"]
    with ZipFile(folder / f"laptop-{offset}.zip") as archive:
        g = json.loads(archive.read("plan.json"))
    image = Image.new("RGBA", (W * 2, H * 2))
    d = ImageDraw.Draw(image)

    def point(y, z):
        return (round(2 * (470 + 3.38 * y)), round(2 * (271 - 3.38 * (z - 170))))

    def label(y, z, text, color=INK):
        d.text(point(y, z), text, font=font(40, True), fill=color, anchor="mm")

    def polygon(points, color):
        d.polygon([point(*p) for p in points], fill=color)

    top = g["placements"]["deck"]["origin"][2]
    blank = g["model"]["features"]["blank"]["size"]
    polygon([(0, top), (blank[1], top), (blank[1], top + blank[2]), (0, top + blank[2])], "#925d3c")
    label(48, 161, "DECK", "#ffffff")
    polygon([(16, 170), (184, 170), (184, 176), (16, 176)], "#899daf")
    a = math.radians(angle)

    def rotate(p):
        y, z = p
        return (
            -offset + y * math.cos(a) + z * math.sin(a),
            16.8 - y * math.sin(a) + z * math.cos(a),
        )

    for name, color in [("lid", TEAL), ("screen", "#0d314c")]:
        f = g["model"]["features"][name]
        _, y, z = f["origin"]
        _, v, w = f["size"]
        polygon([rotate(p) for p in ((y, z), (y + v, z), (y + v, z + w), (y, z + w))], color)
    label(-92, 218, "LID")
    contact = point(0, 170)
    color = RED if trial["status"] == "blocked" else TEAL
    d.ellipse(
        [contact[0] - 100, contact[1] - 100, contact[0] + 100, contact[1] + 100],
        outline=color,
        width=6,
    )
    label(-72, 118, f"{offset} mm offset", color)
    label(-72, 106, f"{angle:.0f}° opening")
    return image.resize((W, H), Image.Resampling.LANCZOS)


def write(out, length, make):
    bg = studio(1280, 720)
    ff = pipe(out, FPS)
    count = round(length * FPS)
    try:
        for i in range(count):
            args = make(i)
            page = paint(bg, *args, i / (count - 1))
            ff.stdin.write(page.convert("RGB").tobytes())
    finally:
        ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError("film encoding error")


def motion(root, out):
    folder = EX / "access" / "results"
    comparison = json.loads((folder / "comparison.json").read_text())
    lab = comparison["lab"]
    failed = lab["failed"][0]["blocked"]["sample_rack"]
    trials = comparison["laptop"]["trials"]
    with ZipFile(folder / "lab.zip") as z:
        seq = json.loads(z.read("sequence.json"))

    def frame(i):
        t = i / FPS
        color = TEAL
        title = "Motion study     /     A service cover"
        if t < 17:
            image = still(root, "cover", i)
            if t < 8.3:
                stage = next((s for s in seq["stages"] if t <= s["end_s"]), seq["stages"][-1])
                n = sum(track["end_s"] <= t for track in seq["tracks"].values())
                sec = "01    /    FROM THE STEP PACKAGE"
                head = stage["title"]
                lines = [
                    f"{n} of 8 parts seated",
                    "120 × 70 mm opening",
                    "3.175 mm aluminum",
                    f"{lab['mass_g']:.1f} g assembled",
                ]
                foot = "Assemble the frame, cover and M4 pivot. Insertion paths are illustrative."
            elif t < 13.45:
                color = RED
                sec = "02    /    REJECTED TURN"
                head = "Rack collision"
                lines = [
                    f"Closed gap     {failed['closed_mm']:.0f} mm",
                    f"Open gap        {failed['open_mm']:.0f} mm",
                    "",
                    f"At {failed['at_deg']:.0f}° the overlap is",
                    f"{failed['actual_overlap_mm3']:.2f} mm³.",
                ]
                foot = "The orange volume is reserved for a rack. Checking only the endpoints would miss the collision."
            else:
                sec = "03    /    REVERSE THE TURN"
                head = "Clockwise clears"
                lines = [
                    "Same cut parts and pivot.",
                    "3 mm rack clearance required.",
                    f"{lab['access_gap_mm']:.0f} mm clear of the opening.",
                    "",
                    "3 STEP poses verified.",
                ]
                foot = "The solver reversed travel to −90°. A real assembly still needs a stop and a bearing test."
        else:
            title = "Motion study     /     Studio Display and 16-inch laptop"
            k = i - 17 * FPS
            if k < 3.5 * FPS:
                image = still(root, "laptop", k)
                sec = "04    /    A SECOND ASSEMBLY"
                head = "The desk layout"
                lines = [
                    "170 mm walnut riser",
                    "Simplified device envelopes",
                    "",
                    "Opening target     115°",
                    "Clearance target    5 mm",
                ]
                foot = "Use the same stand geometry. Sweep the lid against the deck and display."
            elif k < 10 * FPS:
                bad = k < 7 * FPS
                trial = trials[0] if bad else trials[-1]
                angle = 90 + 25 * smooth((k / FPS - 3.5) / 2) if bad else 115
                image = cross(folder, trial, angle)
                sec = "05    /    CENTER SECTION"
                if bad:
                    color = RED
                    head = "Deck collision"
                    lines = [
                        "The upright lid fits.",
                        "At 115° it cuts into the deck.",
                        "",
                        "The original hinge was",
                        "50 mm ahead of the stand.",
                    ]
                    foot = "The side section shows the lid passing through the front edge of the stand."
                else:
                    head = "Move it forward"
                    lines = [
                        "50–70 mm     Collision",
                        "75 mm             3.23 mm gap",
                        "80 mm             7.76 mm gap",
                        "",
                        "Gaps at 115° opening",
                    ]
                    foot = "The first passing position on the 5 mm grid moves the laptop 30 mm toward the user."
            else:
                image = still(root, "laptop", min(125, k - 10 * FPS + 63))
                sec = "06    /    THROUGHOUT TRAVEL"
                head = "80 mm offset"
                lines = [
                    f"{trials[-1]['query_count']} distance checks",
                    f"≥ {math.floor(trials[-1]['lower_bound_mm'] * 100) / 100:.2f} mm bounded gap",
                    "0° to 115° opening",
                    "",
                    "Verify the actual hinge.",
                    "Device sizes are estimates.",
                ]
                foot = "The laptop base is shown for context. The motion test covers the lid and screen against the stand and display."
        return title, foot, sec, head, lines, color, image

    write(out, 31.5, frame)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    motion(args.root, args.output)
