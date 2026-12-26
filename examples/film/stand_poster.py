"""A single comparison sheet compiled from the same views as the stand film."""

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio


def poster(root, results):
    data = json.loads((results / "comparison.json").read_text())
    sheet = studio(1600, 860)
    draw = ImageDraw.Draw(sheet)

    def label(x, y, text, size, bold=False, color=INK):
        draw.text((x, y), text, fill=color, font=font(size, bold), anchor="lm")

    label(60, 63, "Outpace", 34, True, TEAL)
    label(222, 63, "A riser for an open laptop and a Studio Display", 34, True)
    label(
        60,
        120,
        "Three verified STEP assemblies     /     660 × 200 × 170 mm     /     6.3 kg centered load     /     19 mm boards",
        24,
        False,
        SLATE,
    )
    draw.line((60, 159, 1540, 159), fill="#b0c3cc", width=2)
    for i, (key, title, desc) in enumerate(
        [
            ("panel", "Solid ends", "Hard maple"),
            ("round", "Round windows", "White ash"),
            ("winner", "Bridge ends", "Black walnut"),
        ]
    ):
        x = 60 + 508 * i
        row = data["exports"][key]
        label(x, 208, chr(65 + i) + "   /   " + title, 27, True)
        label(x, 251, desc, 23, False, SLATE)
        photo = (
            Image.open(root / f"{key}.png")
            .convert("RGBA")
            .resize((465, 301), Image.Resampling.LANCZOS)
        )
        sheet.paste(photo, (x - 3, 276), photo)
        label(x, 624, f"{row['mass_g'] / 1000:.2f} kg", 36, True, TEAL if i == 2 else INK)
        label(x, 676, f"{row['fit']['sag_mm']:.3f} mm estimated deck sag", 22, False, SLATE)
        label(x, 718, f"{row['fit']['loaded_gap_mm']:.2f} mm remaining gap", 22, False, SLATE)
    draw.line((60, 767, 1540, 767), fill="#b0c3cc", width=2)
    label(60, 809, "Selected     C   /   Walnut bridge", 23, True, TEAL)
    label(
        542,
        809,
        "Ranking favors the lowest acceptable lift, then the lowest mass.",
        23,
        False,
        SLATE,
    )
    sheet.save(results / "options.jpg", quality=93, subsampling=0)


if __name__ == "__main__":
    poster(Path(sys.argv[1]), Path(sys.argv[2]))
