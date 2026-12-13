"""Film exact corner solids and the recorded tolerance-stack calculations."""

import argparse
import json
from pathlib import Path

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.metrology_review import witness
from examples.film.project_transfer import solid
from examples.film.render import FINISH, configure
from examples.film.replay import RED, H, W, paint, pipe, view


def movie(workspace, output):
    evidence = json.loads((workspace / "tolerance-evidence.json").read_text())
    before, after = evidence["before"], evidence["after"]
    old, new = before["stack_checks"][0], after["stack_checks"][0]
    old_low, new_low = before["corner_readback"]["min"], after["corner_readback"]["min"]
    assert old["nominal_check"]["passed"] and not old["worst_case"]["passed"]
    assert new["worst_case"]["passed"]
    cache = output.parent / "tolerance-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"transfer-front": ("3f789a", 0.3, 0.32), "transfer-rear": ("317c74", 0.33, 0.31)}
    )
    nominal = solid(workspace, before["bundle"], cache, "nominal")
    squeezed = solid(workspace, old_low["bundle"], cache, "past-low")
    revised = solid(workspace, after["bundle"], cache, "revised")
    corrected = solid(workspace, new_low["bundle"], cache, "new-low")
    project = view(configure(W, 1, "CPU"), (67.5, 18, 4), -72, 57, 170)

    def mark(image, width, pitch, value, color):
        return witness(image, [(width, 0, 8), (pitch, 0, 8)], project, f"{value:.2f} mm", color)

    stages = (
        (
            0,
            "Start from a brief",
            "Fixture clearance",
            ("12.00 mm minimum service gap", "Pitch and plate width can vary"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Nominal STEP",
            "Nominal fit passes",
            ("76.40 mm mounting pitch", "64.00 mm plate width"),
            TEAL,
            mark(nominal, 64, 76.4, old["nominal_mm"], TEAL),
        ),
        (
            7,
            "Dimension chain",
            "Spread in clearance",
            (
                f"{old['sensitivity'][0]['span_mm']:.2f} mm from plate width",
                f"{old['sensitivity'][1]['span_mm']:.2f} mm from pitch",
                "Short pitch and wide plate stack up",
            ),
            RED,
            squeezed,
        ),
        (
            11,
            "Exact corner STEP",
            "Worst case fails",
            (
                f"{old['worst_case']['min_mm']:.2f}–{old['worst_case']['max_mm']:.2f} mm range",
                f"{old['statistics']['within_limits_fraction']:.2%} modeled in spec",
                "Illustrative process inputs",
            ),
            RED,
            mark(
                squeezed, old_low["width_mm"], old_low["pitch_mm"], old_low["reopened_gap_mm"], RED
            ),
        ),
        (
            16,
            "Checked revision",
            "Increase pitch",
            ("Shift the rear mount 0.50 mm", "Use the same tolerance inputs"),
            TEAL,
            mark(revised, 64, 76.9, new["nominal_mm"], TEAL),
        ),
        (
            21,
            "Exact corner STEP",
            "Worst case passes",
            (
                f"{new['worst_case']['min_mm']:.2f}–{new['worst_case']['max_mm']:.2f} mm range",
                f"{new['worst_case']['margin_mm']:.2f} mm above the minimum",
                "Both STEP corners confirm the range",
            ),
            TEAL,
            mark(
                corrected,
                new_low["width_mm"],
                new_low["pitch_mm"],
                new_low["reopened_gap_mm"],
                TEAL,
            ),
        ),
        (
            25,
            "Deliver the revision",
            "CAD and tolerance proof",
            ("Editable project and STEP", "Keep the checked corner geometry"),
            TEAL,
            revised,
        ),
    )
    bg, seconds, fps = studio(1280, 720), 29, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            elapsed = frame / fps
            start, caption, title, lines, color, visual = max(
                (item for item in stages if item[0] <= elapsed), key=lambda item: item[0]
            )
            end = next((item[0] for item in stages if item[0] > start), seconds)
            page = paint(
                bg,
                "Sensor fixture tolerance stack",
                "Reopened STEP geometry checks both calculated extremes",
                caption.upper(),
                title,
                lines,
                color,
                visual,
                (elapsed - start) / (end - start),
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Video encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
