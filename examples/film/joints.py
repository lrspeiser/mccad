"""Combine exact meshes, FEM face data and the fastener-group sensitivity study."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

from examples.film.access import EX, FPS, still, write
from examples.film.encode import INK, TEAL, font
from examples.film.replay import RED, H, W

BASE = EX / "strength" / "results"


def field(key):
    with ZipFile(BASE / f"{key}.zip") as z:
        case = json.loads(z.read("load.json"))["requirement"]
        with np.load(io.BytesIO(z.read("field.npz"))) as f:
            xy, tri, tau = f["xy"], f["triangles"], f["max_shear_mpa_0"]
    layer = Image.new("RGBA", (W * 2, H * 2))
    d = ImageDraw.Draw(layer)
    colors = np.array([[22, 58, 88], [8, 137, 155], [56, 188, 165], [243, 203, 108], [201, 71, 40]])
    ramp = [
        tuple(round(float(np.interp(i, [0, 33, 66, 99, 132], ch))) for ch in colors.T)
        for i in range(133)
    ]

    def point(x, y):
        return round(152 + 8.1 * x), round(864 - 8.1 * y)

    pts = [point(*p) for p in xy]
    for corners, value in zip(tri, tau, strict=True):
        d.polygon([pts[j] for j in corners], fill=ramp[min(round(value * 132 / 15), 132)])
    ys = []
    for anchor in case["anchors"]:
        x, y = point(anchor["x_mm"], anchor["y_mm"])
        ys.append(y)
        d.ellipse((x - 22, y - 22, x + 22, y + 22), fill="white", outline=TEAL, width=5)
        d.line((x - 28, y, 152, y), fill=INK, width=3)
    lo, hi = min(ys), max(ys)
    d.line((160, lo, 160, hi), fill=INK, width=3)
    d.text(
        (145, (lo + hi) / 2),
        f"{(hi - lo) / 8.1:.0f} mm",
        font=font(35, True),
        anchor="rm",
        fill=INK,
    )
    x, y = point(case["loads"][0]["x_mm"], case["loads"][0]["y_mm"])
    d.line((x, y, x, y + 224), fill=RED, width=9)
    d.polygon([(x - 27, y + 197), (x + 27, y + 197), (x, y + 242)], fill=RED)
    d.text((x + 14, y + 290), "100 N", font=font(43, True), anchor="mm", fill=RED)
    for j, c in enumerate(ramp):
        d.rectangle((355 + 6 * j, 940, 361 + 6 * j, 968), fill=c)
    d.text((333, 954), "0", font=font(34, True), anchor="rm", fill=INK)
    d.text((1173, 954), "15 MPa", font=font(34, True), anchor="lm", fill=INK)
    d.text(
        (800, 1012),
        "Plate shear stress   /   maximum per element",
        font=font(34),
        anchor="mm",
        fill=INK,
    )
    return layer.resize((W, H), Image.Resampling.LANCZOS)


def movie(root, out):
    result = json.loads((BASE / "comparison.json").read_text())
    fields = {k: field(k) for k in ("narrow", "original", "bearing")}
    title = "Static load study     /     A robot bracket and its fasteners"

    def frame(i):
        t = i / FPS
        color = TEAL
        if t < 6:
            pic = still(root, "original", i)
            sec = "01    /    FROM THE STEP PACKAGE"
            head = "A 100 N load"
            lines = [
                "3.175 mm aluminum",
                "Two mounting screws",
                "One load screw",
                "Three M4 washers",
                "",
                "The arm is 136 mm long.",
            ]
            foot = "Apply a downward force at the right hole. The left pair must also resist a turning moment."
        elif t < 17:
            key = "original" if t < 9.8 else "narrow" if t < 13.4 else "bearing"
            r = result[key]
            pic = fields[key]
            sec = "02    /    COMPARE THE ANCHORS"
            color = RED if key == "narrow" else TEAL
            head = {"original": "72 mm apart", "narrow": "32 mm apart", "bearing": "Thicker plate"}[
                key
            ]
            lines = [
                f"Point model      {r['peak_group_n']:.0f} N",
                f"Rigid holes       {r['peak_rigid_hole_n']:.0f} N",
                "",
                f"Plate bearing     {r['peak_bearing_mpa']:.1f} MPa",
                f"Shank shear       {r['gross_shank_shear_mpa']:.1f} MPa",
                f"M4 × {r['parameters']['screw_mm']} mm screws",
            ]
            foot = {
                "original": "The two models estimate the peak anchor force. Color shows shear within the plate.",
                "narrow": "Moving the anchors closer more than doubles the point model’s peak force.",
                "bearing": "A 12 MPa bearing target selects 6.35 mm stock at 72 mm spacing. Screw shear stays the same.",
            }[key]
        else:
            sec = "03    /    LOSE ONE ANCHOR"
            pic = still(root, "loss-4", min(107, i - 17 * FPS))
            head = "Add redundancy"
            lines = [
                "Example limit     300 N",
                "",
                "2 anchors    Free to turn",
                "3 anchors    381 N peak",
                f"4 anchors    {result['loss-4']['peak_screen_n']:.0f} N peak",
                "",
                "4-anchor result includes FEA",
            ]
            foot = "Four anchors and one load screw. Test actual thread strength, clamp retention and fatigue separately."
        return title, foot, sec, head, lines, color, pic

    write(out, 24.5, frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.root, args.output)
