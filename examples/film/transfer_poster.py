"""Two independent load layouts and the generated sheets, using the review film views."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio
from examples.film.transfer import BASE, diagram, read


def summary(root, results, out):
    sheet = studio(1600, 947)
    draw = ImageDraw.Draw(sheet)

    def label(x, y, text, size, color=INK, bold=False):
        draw.text((x, y), text, font=font(size, bold), fill=color, anchor="lm")

    label(50, 56, "Outpace", 36, TEAL, True)
    label(236, 56, "From mounting points and forces to a cut plate", 36, INK, True)
    for x, title in [(50, "Brief"), (574, "Material distribution"), (1088, "STEP assembly")]:
        label(x, 128, title, 26, SLATE, True)
    for i, key in enumerate(["precision", "lab"]):
        row = 160 + i * 346
        data = read(results, key)
        draw.line((50, row, 1550, row), fill="#b5cbd1", width=2)
        name = "Robot bracket" if i == 0 else "Lab fixture"
        case = data["manifest"]
        label(50, row + 36, name, 24, TEAL, True)
        label(574, row + 36, "After 32 iterations", 21, SLATE)
        label(1088, row + 36, f"{case['mass_g']:.2f} g    /    {case['solids']} solids", 22, SLATE)
        shots = [
            diagram(data, "start"),
            diagram(data, "density", -1),
            Image.open(root / f"{key}.png").convert("RGBA"),
        ]
        for j, frame in enumerate(shots):
            frame.thumbnail((465, 280), Image.Resampling.LANCZOS)
            sheet.paste(frame, (48 + j * 521 + (465 - frame.width) // 2, row + 53), frame)
    draw.line((50, 859, 1550, 859), fill="#b5cbd1", width=2)
    label(
        50,
        903,
        "Navy circles mark supports. Red arrows show separate loads. Gold marks reserved space.",
        24,
        SLATE,
    )
    sheet.save(out, quality=94, subsampling=0)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--results", type=Path, default=BASE)
    args = p.parse_args()
    summary(args.root, args.results, args.output)
