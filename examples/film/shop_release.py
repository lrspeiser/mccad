"""Film the exact CAD change, failed dimension and checked release documents."""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.material_fixture import render, wire
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def pdf_view(workspace, event, cache):
    pdf = verified(workspace, event, "drawing.pdf")
    raster = cache / "drawing"
    subprocess.run(
        [
            "pdftoppm",
            "-f",
            "2",
            "-l",
            "2",
            "-singlefile",
            "-png",
            "-r",
            "92",
            str(pdf),
            str(raster),
        ],
        check=True,
    )
    with Image.open(raster.with_suffix(".png")) as page:
        small = ImageOps.contain(page.convert("RGBA"), (665, 470))
    visual = Image.new("RGBA", (W, H))
    visual.alpha_composite(small, ((W - small.width) // 2, (H - small.height) // 2))
    return visual


def thickness(workspace, event):
    report = json.loads(verified(workspace, event, "drawing-report.json").read_text())
    return next(
        check
        for sheet in report["sheets"]
        if sheet["target"] == "base"
        for check in sheet["span_checks"]
        if check["axis"] == "z"
    )


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "release-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"mass-aluminum": ("5f98b5", 0.33, 0.45), "mass-base-review": ("d48355", 0.33, 0.45)}
    )
    old = thickness(workspace, trace["blocked"])
    new = thickness(workspace, trace["release"])
    stages = (
        (
            0,
            "Lay out the fixture",
            ("110 × 52 mm plate", "Two placed risers"),
            TEAL,
            wire(workspace, trace["first"]),
        ),
        (
            3,
            "Build the assembly",
            ("Checked native CAD", "Assembly and per-part STEP"),
            TEAL,
            render(workspace, trace["first"], cache, "built", material="aluminum"),
        ),
        (
            7,
            "Preflight blocks release",
            (
                f"Base measures {old['actual_mm']:.1f} mm",
                f"Drawing calls for {old['nominal_mm']:.1f} mm",
            ),
            RED,
            render(workspace, trace["blocked"], cache, "blocked", base_only=True),
        ),
        (
            12,
            "Correct the CAD",
            (f"Base rebuilt to {new['actual_mm']:.1f} mm", "Raise the riser placements"),
            TEAL,
            render(workspace, trace["edited"], cache, "corrected", material="aluminum"),
        ),
        (
            17,
            "Regenerate the drawing",
            ("Span check passes", "STEP, section DXFs and BOM agree"),
            TEAL,
            pdf_view(workspace, trace["release"], cache),
        ),
        (
            22,
            "Publish for shop review",
            ("Demo reviewer signature", "Frozen ZIP with inspection plan"),
            TEAL,
            render(workspace, trace["release"], cache, "published", material="aluminum"),
        ),
    )
    background, seconds, fps = studio(1280, 720), 27, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            index, (_, title, lines, color, image) = next(
                (j, stage) for j, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            frame = paint(
                background,
                "Optical fixture shop packet",
                "Exact CAD · Checked drawings · Signed shop review",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                color,
                image,
                t / seconds,
            )
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
