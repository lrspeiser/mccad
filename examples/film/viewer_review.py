"""Replay the signed comparison of an interfering preview and its repair."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from examples.film.encode import INK, TEAL, font, studio
from examples.film.metrology_review import witness
from examples.film.project_transfer import solid
from examples.film.render import FINISH, configure
from examples.film.replay import RED, H, W, paint, pipe, view


def paired(left, right, issue):
    visual = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(visual)
    for index, (model, title, color) in enumerate(
        ((left, "Baseline preview", RED), (right, "Candidate preview", TEAL))
    ):
        x = 22 + index * 400
        reduced = model.resize((386, 250), Image.Resampling.LANCZOS)
        visual.paste(reduced, (x, 90), reduced)
        draw.text((x + 12, 43), title, font=font(24, True), fill=INK)
        if issue:
            note = "1 interference" if index == 0 else "Clear"
            draw.text((x + 12, 406), note, font=font(22, True), fill=color)
    draw.line((407, 74, 407, 470), fill="#a2b6c1", width=2)
    return visual


def movie(workspace, output):
    trace = json.loads((workspace / "viewer-evidence.json").read_text())
    cache = output.parent / "viewer-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"transfer-front": ("4d7f9c", 0.3, 0.34), "transfer-rear": ("347f75", 0.32, 0.34)}
    )
    framing = {"center_mm": (78.5, 18, 4), "ortho_mm": 201}
    initial = solid(workspace, trace["initial"], cache, "initial", **framing)
    repaired = solid(workspace, trace["repaired"], cache, "repaired", **framing)
    FINISH.update(
        {"transfer-front": ("dc684b", 0.24, 0.38), "transfer-rear": ("a64e38", 0.27, 0.37)}
    )
    blocked = solid(workspace, trace["blocked"], cache, "blocked", **framing)
    assert (
        trace["viewer"]["comparison"]["viewport"]["camera"]
        == trace["viewer"]["comparison"]["viewport"]["baseline_camera"]
    )
    overlap = trace["issue"]["detail"]["volume_mm3"]
    gap = trace["service_gap_mm"]
    project = view(configure(W, 1, "CPU"), framing["center_mm"], -72, 57, framing["ortho_mm"])
    repaired_gap = witness(repaired, [(60, 0, 8), (75, 0, 8)], project, f"{gap:.0f} mm", TEAL)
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
            "Open a pinned revision",
            "Start from the fixture",
            ("48 mm plate width", "Both mounting plates visible"),
            TEAL,
            initial,
        ),
        (
            7,
            "Compare two previews",
            "Same camera",
            ("82 mm left preview", "60 mm right preview", "Compare actual checked solids"),
            TEAL,
            paired(blocked, repaired, False),
        ),
        (
            12,
            "Structured issue",
            "Overlap blocks commit",
            (f"{overlap:,.0f} mm³ common volume", "Both affected occurrences linked"),
            RED,
            paired(blocked, repaired, True),
        ),
        (
            17,
            "Checked candidate",
            "Repair passes",
            (f"{gap:.0f} mm between plates", "12 mm minimum service gap"),
            TEAL,
            repaired_gap,
        ),
        (
            22,
            "Accepted revision",
            "Open the same design",
            (
                f"Revision {trace['accepted'][:8]}",
                "STEP and native project",
                "Both solids pass readback",
            ),
            TEAL,
            repaired,
        ),
    )
    bg, seconds, fps = studio(1280, 720), 27, 15
    with pipe(output, fps) as encoder:
        for index in range(seconds * fps):
            second = index / fps
            stage = max((item for item in stages if item[0] <= second), key=lambda item: item[0])
            start, caption, title, lines, color, visual = stage
            stop = next((item[0] for item in stages if item[0] > start), seconds)
            frame = paint(
                bg,
                "Sensor fixture comparison",
                "Pinned preview comparison and checked STEP geometry",
                caption.upper(),
                title,
                lines,
                color,
                visual,
                (second - start) / (stop - start),
            )
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Video encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
