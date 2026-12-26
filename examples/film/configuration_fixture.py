"""Render model-backed CAD variants from the configuration fixture replay."""

import argparse
import json
from pathlib import Path

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.project_transfer import solid
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def movie(workspace, output):
    trace = json.loads((workspace / "configuration-evidence.json").read_text())
    if trace["accepted"] != trace["reopened"]["revision"]:
        raise ValueError("The archived revision differs from the accepted variant")
    cache = output.parent / "configuration-stills"
    cache.mkdir(parents=True, exist_ok=True)
    FINISH.update(
        {"transfer-front": ("39789d", 0.30, 0.32), "transfer-rear": ("ba703e", 0.30, 0.31)}
    )
    author = workspace / "author"
    variant = trace["variants"]
    measured = trace["step_measurements"]
    stages = (
        (
            0,
            "Start with a blank project",
            ("Build two mounting plates", "Keep 12 mm of service clearance"),
            Image.new("RGBA", (W, H)),
            TEAL,
        ),
        (
            4,
            "Link both plate widths",
            ("Each plate has its own profile", "One parameter drives both widths"),
            solid(author, trace["initial"], cache, "initial"),
            TEAL,
        ),
        (
            8,
            "Preview 2-inch stock",
            ("50.8 mm wide plates", f"{measured['stock']['gap_mm']:.1f} mm STEP clearance"),
            solid(author, variant["stock"], cache, "stock"),
            TEAL,
        ),
        (
            12,
            "Catch the collision",
            ("Both plates grow to 80 mm", "Outpace blocks acceptance"),
            solid(author, variant["wide"], cache, "wide"),
            RED,
        ),
        (
            16,
            "Apply the 60 mm variant",
            (f"{measured['service']['gap_mm']:g} mm STEP clearance", "Export two valid solids"),
            solid(author, variant["service"], cache, "service"),
            TEAL,
        ),
        (
            21,
            "Reopen the editable design",
            ("Saved configuration settings", "The same revision rebuilds"),
            solid(workspace / "restored", trace["reopened"], cache, "restored"),
            TEAL,
        ),
    )
    background, seconds, fps = studio(1280, 720), 26, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            time = frame / fps
            index, (_, title, lines, visual, accent) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if time >= stage[0]
            )
            page = paint(
                background,
                "Named CAD configurations",
                "Sensor fixture · exact STEP readback",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                accent,
                visual,
                time / seconds,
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
