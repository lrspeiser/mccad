"""Film a branch merge using actual checked models from the separate workspaces."""

import argparse
import json
from pathlib import Path

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.project_transfer import solid
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    author = workspace / "author"
    supplier = workspace / "supplier"
    cache = output.parent / "merge-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"transfer-front": ("3f789a", 0.3, 0.32), "transfer-rear": ("317c74", 0.33, 0.31)}
    )
    original = solid(author, trace["original"], cache, "original")
    wider = solid(author, trace["author"], cache, "author")
    closer = solid(supplier, trace["supplier"], cache, "supplier")
    FINISH["transfer-rear"] = ("d64031", 0.18, 0.31)
    clash = solid(author, trace["clash"], cache, "clash")
    FINISH["transfer-rear"] = ("317c74", 0.33, 0.31)
    final = solid(author, trace["final"], cache, "accepted")
    overlap = trace["clash"]["issues"][0]["volume_mm3"]
    field = trace["conflict"]["conflicts"][0]
    stages = (
        (
            0,
            "Start a shared fixture",
            ("Two plates from one revision",),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            2,
            "Fork the checked design",
            ("Both start at 48 mm width", "Share editable ancestry"),
            TEAL,
            original,
        ),
        (
            5,
            "Widen the plates",
            ("Increase width to 54 mm", "Keep the rear location"),
            TEAL,
            wider,
        ),
        (
            8,
            "The other moves a part",
            ("Keep the 48 mm width", "Set the rear station to X = 52 mm"),
            TEAL,
            closer,
        ),
        (
            11,
            "Two edits to one width",
            (
                f"Target = {field['target']['value']:g} mm",
                f"Source = {field['source']['value']:g} mm",
                "Outpace asks which value to keep",
            ),
            RED,
            wider,
        ),
        (
            14,
            "Disjoint edits still clash",
            (f"{overlap:.1f} mm³ of solid overlap", "Exact build blocks acceptance"),
            RED,
            clash,
        ),
        (
            18,
            "Repair and merge",
            (
                "Move the rear station to X = 62 mm",
                "Keep both parent revisions",
                "Two STEP solids · 8 mm gap",
            ),
            TEAL,
            final,
        ),
    )
    bg, seconds, fps = studio(1280, 720), 23, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            index, (_, title, lines, color, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            page = paint(
                bg,
                "Independent CAD edits",
                "Three-way merge · Exact fit check · STEP",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
