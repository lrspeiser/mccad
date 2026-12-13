"""Film the exact fixture solids and the PDF produced from the pinned revision."""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.feature_stack import solid
from examples.film.first_part import verified
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "drawing-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "fixture-left": ("417890", 0.31, 0.32),
            "fixture-right": ("356995", 0.28, 0.31),
        }
    )
    stock = solid(workspace, trace["stock"], cache, "stock")
    machined = solid(workspace, trace["machined"], cache, "machined")
    pdf = verified(workspace, trace["drawing"], "drawing.pdf")
    subprocess.run(["pdftoppm", "-r", "104", "-png", str(pdf), str(cache / "sheet")], check=True)
    report = json.loads(verified(workspace, trace["drawing"], "drawing-report.json").read_text())
    failed = trace["conflict"]["sheets"][1]["span_checks"][0]
    passed = report["sheets"][1]["span_checks"][0]
    part = report["sheets"][1]
    circles = len(part["openings"])
    dxf = part["section"]["dxf_readback"]

    def drawing(i):
        with Image.open(cache / f"sheet-{i}.png") as raw:
            raw.thumbnail((W - 28, H - 16), Image.Resampling.LANCZOS)
            framed = Image.new("RGBA", (W, H))
            framed.paste(raw.convert("RGBA"), ((W - raw.width) // 2, (H - raw.height) // 2))
            return framed

    stages = (
        (
            0,
            "Start with the fixture brief",
            ("Two mirrored sensor plates",),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (2, "Build the two blanks", ("Rectangular bodies · 10 mm stock",), TEAL, stock),
        (
            5,
            "Flag the thickness",
            (
                f"CAD span {failed['actual_mm']:g} mm",
                f"Drawing calls for {failed['nominal_mm']:g} mm",
            ),
            RED,
            stock,
        ),
        (
            8.5,
            "Revise the part",
            (
                f"Rebuild to {passed['actual_mm']:g} mm",
                f"Finish with {circles} counterbores per plate",
            ),
            TEAL,
            machined,
        ),
        (
            12.5,
            "Generate the views",
            ("Assembly and part sheets", "Visible and hidden edges from STEP"),
            TEAL,
            drawing(2),
        ),
        (
            17,
            "Cut through the seats",
            (
                "Section through both counterbores",
                f"{dxf['entities']} DXF entities verified",
            ),
            TEAL,
            drawing(3),
        ),
        (
            21,
            "Hand off the files",
            (
                f"{report['pages']} PDF pages",
                "Assembly STEP and two part STEP files",
                "Printed dimensions tied to source CAD",
            ),
            TEAL,
            drawing(4),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 26, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            i, (_, title, lines, color, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            page = paint(
                bg,
                "Counterbore fixture",
                "Revision-pinned drawing · STEP · Section DXF",
                f"{i + 1} / {len(stages)}",
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
