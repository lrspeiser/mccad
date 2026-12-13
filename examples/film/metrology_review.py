"""Show the exact clearance witnesses and reference decisions on rebuilt CAD."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from examples.film.encode import TEAL, font, studio
from examples.film.project_transfer import solid
from examples.film.render import FINISH, configure
from examples.film.replay import RED, H, W, paint, pipe, view


def witness(image, points, project, label, color):
    image = image.copy()
    draw = ImageDraw.Draw(image)
    points = [project(p) for p in points]
    draw.line(points, fill=color, width=4)
    for x, y in points:
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color, outline="white", width=1)
    x = sum(p[0] for p in points) / len(points)
    y = sum(p[1] for p in points) / len(points)
    draw.line(((x, y), (x, y - 24)), fill=color, width=2)
    draw.text(
        (x, y - 28),
        label,
        font=font(21, True),
        fill=color,
        anchor="ms",
        stroke_width=1,
        stroke_fill="#f4f9fa",
    )
    return image


def movie(workspace, output):
    trace = json.loads((workspace / "metrology-evidence.json").read_text())
    before, after = trace["before"], trace["after"]
    old, new = before["measurements"][0], after["measurements"][0]
    assert before["checks_passed"] is False and after["checks_passed"]
    assert trace["analytic_reference"]["status"] == "resolved"
    assert trace["changed_face"]["status"] == "ambiguous"
    cache = output.parent / "metrology-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"transfer-front": ("3f789a", 0.3, 0.32), "transfer-rear": ("317c74", 0.33, 0.31)}
    )
    initial = solid(workspace, before["bundle"], cache, "initial")
    fixed = solid(workspace, after["bundle"], cache, "fixed")
    project = view(configure(W, 1, "CPU"), (67.5, 18, 4), -72, 57, 170)
    hole_mark = before["measurements"][1]["first"]["origin_mm"]
    stages = (
        (
            0,
            "Design brief",
            "Blank fixture",
            ("Two sensor mounting plates", "Keep a 12 mm service gap"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Accepted CAD",
            "Select the bore",
            ("6 mm measured diameter", "Edge tied to the exact revision"),
            TEAL,
            witness(initial, [hole_mark], project, "Ø6 mm", TEAL),
        ),
        (
            7,
            "Exact distance",
            "Clearance fails",
            ("9 mm between solids", "12 mm minimum clearance"),
            RED,
            witness(initial, old["witness_mm"], project, "9 mm", RED),
        ),
        (
            11,
            "Checked edit",
            "Narrow the plates",
            ("Change width from 66 to 60 mm", "Open the service gap"),
            TEAL,
            fixed,
        ),
        (
            15,
            "Reference review",
            "Resolve the bore",
            (
                "The bore identity carries forward",
                f"{trace['changed_face']['candidate_count']} candidates for the changed face",
                "Review required for that face",
            ),
            TEAL,
            witness(fixed, [hole_mark], project, "Ø6 mm", TEAL),
        ),
        (
            20,
            "Exact distance",
            "Clearance passes",
            ("15 mm between solids", "6 mm hole diameter preserved"),
            TEAL,
            witness(fixed, new["witness_mm"], project, "15 mm", TEAL),
        ),
        (
            24,
            "Verified export",
            "STEP and native CAD",
            ("Two solids reopen independently", "Save the measurements with CAD"),
            TEAL,
            fixed,
        ),
    )
    bg, seconds, fps = studio(1280, 720), 28, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            time = frame / fps
            stage = max((item for item in stages if item[0] <= time), key=lambda item: item[0])
            start, caption, title, lines, color, visual = stage
            end = next((item[0] for item in stages if item[0] > start), seconds)
            rendered = paint(
                bg,
                "Sensor fixture measurement",
                "Witness points are measured on the verified STEP geometry",
                caption.upper(),
                title,
                lines,
                color,
                visual,
                (time - start) / (end - start),
            )
            encoder.stdin.write(rendered.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Video encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
