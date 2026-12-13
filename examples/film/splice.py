"""From drilled blanks to a simulated missing rivet, with measured tolerances labeled."""

import argparse
import io
import json
import math
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

from examples.film.access import EX, FPS, still, write
from examples.film.encode import INK, TEAL, font
from examples.film.replay import RED, H, W
from mccad.sequence import smooth

BASE = EX / "splice" / "results"


def contour(name, removed):
    with ZipFile(BASE / f"{name}.zip") as z:
        case = json.loads(z.read("splice.json"))
        p = case["design"]
        spec = case["requirement"]
        with np.load(io.BytesIO(z.read("fields.npz"))) as fields:
            layer = Image.new("RGBA", (W * 2, H * 2))
            d = ImageDraw.Draw(layer)
            # Same force case and scale for the two sheets, shown separately.
            rgb = np.array(
                [[18, 51, 84], [8, 137, 155], [42, 186, 167], [240, 198, 89], [206, 64, 33]]
            )
            ramp = [
                tuple(round(float(np.interp(i, [0, 25, 50, 75, 100], s))) for s in rgb.T)
                for i in range(101)
            ]
            for key, left in [("upper", 68), ("lower", 864)]:
                factor = 705 / p["length_mm"]

                def at(x, y, base=left, scale=factor):
                    return round(base + scale * x), round(685 - scale * y)

                pts = [at(*xy) for xy in fields[key + "_xy"]]
                values = fields[f"{key}_0_{removed}_vm_mpa"]
                for face, val in zip(fields[key + "_triangles"], values, strict=True):
                    d.polygon([pts[k] for k in face], fill=ramp[min(round(val * 100 / 30), 100)])
                for i, (x, y) in enumerate(p["holes_mm"]):
                    u, v = at(x - (0 if key == "upper" else spec["span_mm"] - p["length_mm"]), y)
                    if i == removed:
                        d.ellipse((u - 27, v - 27, u + 27, v + 27), outline="#ff6537", width=7)
                    else:
                        d.ellipse((u - 12, v - 12, u + 12, v + 12), fill="#ffda86")
                d.text(
                    (left, 164),
                    key.upper()
                    + "   /   "
                    + str(spec["upper_mm"] if key == "upper" else p["lower_mm"])
                    + " mm",
                    font=font(39, True),
                    anchor="lm",
                    fill=INK,
                )
            for j, c in enumerate(ramp):
                d.rectangle((310 + j * 10, 816, 320 + j * 10, 847), fill=c)
            d.text((287, 832), "0", font=font(37, True), anchor="rm", fill=INK)
            d.text((1335, 832), "30 MPa", font=font(37, True), anchor="lm", fill=INK)
            d.text(
                (818, 924),
                "Plate stress   /   von Mises   /   fine mesh",
                font=font(40),
                anchor="mm",
                fill=INK,
            )
            return layer.resize((W, H), Image.Resampling.LANCZOS)


def gauge(data, shift):
    # Plot measured center offsets in micrometres. Magnified and independent of hole size.
    layer = Image.new("RGBA", (W * 2, H * 2))
    d = ImageDraw.Draw(layer)
    x0 = 392
    y = 515

    def text(x, y, s, sz, c=INK):
        d.text((x, y), s, font=font(sz, True), fill=c, anchor="mm")

    limit = (
        next(r for r in data["shifted"]["results"] if r["name"] == "registration_0")["max_mm"]
        * 1000
    )
    radius = limit * 12
    d.ellipse(
        (x0 - radius, y - radius, x0 + radius, y + radius), outline=TEAL, fill="#ddf4ee", width=5
    )
    d.line((103, y, 1500, y), fill="#708595", width=3)
    for i in range(-20, 91, 10):
        x = x0 + 12 * i
        d.line((x, y - 12, x, y + 12), fill=INK, width=3)
        text(x, y + 175, str(i), 33)
    text(x0, 295, "Allowed center offset", 40, TEAL)
    text(802, 825, "Horizontal error   /   micrometres   /   simulated", 40)
    x = x0 + 12 * shift
    c = RED if shift > limit else TEAL
    d.line((x0, y, x, y), fill=c, width=7)
    d.ellipse((x - 20, y - 20, x + 20, y + 20), fill=c)
    text(x, 370, f"{shift:.0f} µm", 42, c)
    return layer.resize((W, H), Image.Resampling.LANCZOS)


def movie(root, out):
    results = json.loads((BASE / "comparison.json").read_text())
    measured = json.loads((BASE / "inspection-simulated.json").read_text())
    accepted = results["robot"]
    rejected = results["redundant"]
    with ZipFile(BASE / "robot.zip") as z:
        rows = json.loads(z.read("elastic.json"))["fine"]["cases"]
        intact, failed = [
            next(c for c in rows if c["load_index"] == 0 and c["removed"] == r) for r in [-1, 0]
        ]
    frames = {r: contour("robot", r) for r in (-1, 0)}

    def frame(i):
        t = i / FPS
        title = "Joint design     /     Two aluminum panels"
        color = TEAL
        if t < 7.5:
            pic = still(root, "robot", i)
            sec = "01    /    FROM EXPORTED PARTS"
            if t < 3.8:
                head = "Join two sheets"
                lines = [
                    "220 × 86 mm overall",
                    "2 mm upper plate",
                    "3.175 mm lower plate",
                    "",
                    "One-sided tool access",
                ]
                foot = (
                    "Choose the overlap, hole pattern and rivets. Allow for one missing fastener."
                )
            else:
                head = "Four blind rivets"
                lines = [
                    "POP AD64ABS",
                    "4.928 mm holes",
                    "5.175 mm nominal grip",
                    "",
                    "Gold shows the space",
                    "needed before setting.",
                ]
                foot = "The installed tail shape needs a physical check. Insertion paths are illustrative."
        elif t < 11.5:
            pic = still(root, "robot", min(i, 162))
            sec = "02    /    CHANGE THE LOAD PATH"
            head = "Remove one"
            lines = [
                "Two load cases",
                "Four missing-rivet cases",
                "plus the intact joint",
                "",
                "Repeat on two meshes.",
            ]
            foot = "Release one connection and leave its hole in both sheets. The real rivet is permanent."
        elif t < 18:
            missing = t >= 14.4
            pic = frames[0 if missing else -1]
            sec = "03    /    LOAD SHARING"
            head = "One missing" if missing else "All four intact"
            case = failed if missing else intact
            lines = [
                f"Peak force     {case['peak_pin_n']:.1f} N",
                "",
                *(
                    f"Rivet {j}      "
                    + (
                        f"{math.hypot(*case['upper_pin_reactions_n'][f'pin_{j}']):.1f} N"
                        if f"pin_{j}" in case["upper_pin_reactions_n"]
                        else "Released"
                    )
                    for j in range(4)
                ),
            ]
            foot = (
                "The same 450 N horizontal and −120 N vertical load now concentrates on rivet 2."
                if missing
                else "Both plates are shown face up. The joint transmits force through the marked holes."
            )
        elif t < 24.3:
            bad = t < 21.1
            row = rejected if bad else accepted
            pic = still(root, "redundant" if bad else "robot", 0 if bad else 134)
            color = RED if bad else TEAL
            sec = "04    /    REJECT AND REBUILD"
            head = f"{row['design']['overlap_mm']} mm overlap"
            lines = [
                "Required ratio     3.300",
                f"Model ratio           {row['ratio']:.3f}",
                "",
                "Catalog shear     1,401 N",
                f"Peak demand     {row['checks']['peak_pin_n']:.1f} N",
                "",
                "Rejected" if bad else "Selected for review",
            ]
            foot = (
                "The first layout passed a quick estimate. Elastic analysis brought it below target."
                if bad
                else "Wider spacing reduces peak force. This small modeled margin needs physical testing."
            )
        elif t < 28.3:
            shift = measured["shifted"]["shift_x_mm"] * 1000 * smooth((t - 24.3) / 1.5)
            pic = gauge(measured, shift)
            sec = "05    /    SIMULATED INSPECTION"
            head = "Misaligned hole"
            lines = [
                "Limit     0.010 mm",
                "Test       0.080 mm",
                "",
                "The shifted center fails",
                "the registration check.",
            ]
            foot = "Simulated readings only. The ring shows the allowed center offset at the first hole."
            color = RED
        else:
            title = "Joint design     /     A duct panel"
            pic = still(root, "duct", 0)
            sec = "06    /    NEW REQUIREMENTS"
            head = "A tighter space"
            lines = [
                "8 mm behind the sheet",
                "3 × POP AD43ABS",
                "Triangle pattern",
                "",
                "With only 7 mm, no",
                "candidate passed.",
            ]
            foot = "The duct joint uses the same solver. Each package includes STEP, DXF, loads, a drill list and vendor links."
        return title, foot, sec, head, lines, color, pic

    write(out, 32, frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    movie(args.root, args.out)
