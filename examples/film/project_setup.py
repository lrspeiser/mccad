"""Show the blank project, the requirement update and two verified CAD revisions."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.metrology_review import witness
from examples.film.project_transfer import solid
from examples.film.render import FINISH, configure
from examples.film.replay import RED, H, W, paint, pipe, view


def plate_sketch(features):
    image = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(image)
    x, y = 200, 135
    scale = 6
    width, depth = features["outline"]["size"]
    draw.rectangle((x, y, x + width * scale, y + depth * scale), outline=TEAL, width=4)
    for feature in features.values():
        if feature["op"] != "cylinder":
            continue
        cx, cy, _ = feature["origin"]
        radius = feature["radius"] * scale
        sx, sy = x + cx * scale, y + (depth - cy) * scale
        draw.ellipse((sx - radius, sy - radius, sx + radius, sy + radius), outline=TEAL, width=4)
    return image


def movie(workspace, output):
    evidence = json.loads((workspace / "project-setup-evidence.json").read_text())
    empty = evidence["requirements_preview"]
    if empty["geometry"] != "empty" or empty["solids"] != 0:
        raise ValueError("The opening frame requires a proven blank project")
    cache = output.parent / "setup-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"transfer-front": ("417d9d", 0.3, 0.32), "transfer-rear": ("348773", 0.33, 0.31)}
    )
    blank = Image.new("RGBA", (W, H))
    first = evidence["initial"]
    final = evidence["final"]
    options = {"center_mm": (70.5, 18, 4), "ortho_mm": 177}
    minimum = evidence["requirement"]["target"]["value"]
    initial_gap = first["clearance_mm"]
    final_gap = final["clearance_mm"]
    first_model = json.loads(verified(workspace, first, "plan.json").read_text())["model"]
    final_model = json.loads(verified(workspace, final, "plan.json").read_text())["model"]
    initial_width = first_model["features"]["outline"]["size"][0]
    repaired_width = final_model["features"]["outline"]["size"][0]
    repaired = solid(workspace, final, cache, "fixed", **options)
    project = view(configure(W, 1, "CPU"), options["center_mm"], -72, 57, options["ortho_mm"])

    def gap_marker(image, model, clearance, color):
        plate = model["features"]["outline"]
        return witness(
            image,
            [
                (plate["size"][0], 0, plate["height"]),
                (model["occurrences"]["rear"]["origin"][0], 0, plate["height"]),
            ],
            project,
            f"{clearance:g} mm",
            color,
        )

    initial = solid(workspace, first, cache, "first", **options)
    old_gap = evidence["created"]["metadata"]["requirements"]["service_gap"]["target"]["value"]
    stages = (
        (
            0,
            "PROJECT",
            "Create a blank project",
            ("Two sensor mounting plates", "0 CAD solids"),
            TEAL,
            blank,
        ),
        (
            3,
            "REQUIREMENTS",
            "Raise the gap minimum",
            (f"From {old_gap:g} to {minimum:g} mm", "Still 0 CAD solids"),
            TEAL,
            blank,
        ),
        (
            6,
            "SKETCH",
            "Lay out one plate",
            (f"{initial_width:g} mm wide", "Two mounting holes"),
            TEAL,
            plate_sketch(first_model["features"]),
        ),
        (
            9,
            "STEP CHECK",
            "Build the first solids",
            (
                f"STEP readback  {initial_gap:g} mm",
                "Service gap below minimum",
            ),
            RED,
            gap_marker(initial, first_model, initial_gap, RED),
        ),
        (
            13,
            "REPAIR",
            "Fix the clearance",
            (
                f"Edit the plate width to {repaired_width:g} mm",
                f"STEP readback  {final_gap:g} mm",
                "Service gap passes",
            ),
            TEAL,
            gap_marker(repaired, final_model, final_gap, TEAL),
        ),
        (
            17,
            "EXPORT",
            "Export the accepted design",
            (
                "2 valid STEP solids",
                f"{len(evidence['history'])} editable revisions in the native file",
            ),
            TEAL,
            repaired,
        ),
    )
    background, seconds, fps = studio(1280, 720), 21, 15
    with pipe(output, fps) as encoder:
        for index in range(seconds * fps):
            t = index / fps
            _, label, title, lines, color, model = next(
                item for item in reversed(stages) if t >= item[0]
            )
            page = paint(
                background,
                "Sensor fixture from scratch",
                "Native revisions · Exact STEP readback",
                label,
                title,
                lines,
                color,
                model,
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
