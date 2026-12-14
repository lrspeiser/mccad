"""Replay the synchronized sensor assembly with its actual rejected and accepted CAD."""

import argparse
import json
from pathlib import Path

from PIL import Image

from examples.film.eda_fit import layout
from examples.film.encode import TEAL, studio
from examples.film.harness_route import render
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    final = trace["selected"]
    receipt = final["electromechanical"]
    dc = receipt["simulation"]
    if not dc["ngspice"] or trace["accepted"]["revision"] != final["revision"]:
        raise ValueError("Select the solver-verified and accepted electromechanical replay")
    cache = output.parent / "electromechanical-stills"
    cache.mkdir(parents=True, exist_ok=True)
    colors = {
        "pcb_board": "288765",
        "pcb_J1": "dcaa56",
        "pcb_R1": "c4b066",
        "tray": "64819b",
        "wall": "537198",
        "peg": "86a6b0",
        "bracket": "737b85",
        "harness_plug": "dcaa56",
        "harness_cable": "19868c",
        "fault": "df5f47",
    }
    FINISH.update({f"harness-{key}": (value, 0.27, 0.4) for key, value in colors.items()})
    overlap = next(
        row for row in receipt["old_wall_fit"]["issues"] if row["code"] == "solid_interference"
    )
    clear = next(
        route
        for route in final["harness"]["candidates"]
        if route["id"] == final["harness"]["selected"]
    )
    repaired = render(workspace, final, cache, "approved")
    stages = (
        (
            0,
            "Start from a sensor brief",
            ("Board, enclosure and cable", "Keep the external socket fixed"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Build the first assembly",
            ("Route the original connector", "Verify the board and mount fit"),
            TEAL,
            render(workspace, trace["initial"], cache, "original"),
        ),
        (
            7,
            "Move J1 by 10 mm",
            ("Reanchor two copper traces", "Keep the same pin nets"),
            TEAL,
            layout(workspace, final),
        ),
        (
            11,
            "Catch the wall collision",
            (f"{overlap['overlap_mm3']:g} mm³ of interference", "Plug withdrawal is blocked"),
            RED,
            render(
                workspace,
                final,
                cache,
                "wall-conflict",
                file="old-wall-assembly.glb",
                highlight=("wall", "pcb_J1"),
            ),
        ),
        (
            15,
            "Reject the direct cable",
            ("Opening and bracket now follow J1", "The short route hits the bracket"),
            RED,
            render(
                workspace,
                trace["trapped"],
                cache,
                "trapped",
                highlight=("bracket", "harness_cable"),
            ),
        ),
        (
            20,
            "Accept the routed repair",
            (
                f"{clear['nearest_clearance_mm']:.1f} mm closest clearance",
                f"{clear['length_mm']:.1f} mm cable centerline",
            ),
            TEAL,
            repaired,
        ),
        (
            25,
            "Regenerate the files",
            (
                "KiCad DRC passes",
                f"ngspice checks {dc['wire_drop_v'] * 1000:.1f} mV wire loss",
                "Export Gerber, drill, STEP and cuts",
            ),
            TEAL,
            repaired,
        ),
    )
    background, seconds, fps = studio(1280, 720), 31, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            time = frame / fps
            index, (_, title, lines, accent, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if time >= stage[0]
            )
            page = paint(
                background,
                "Synchronized sensor assembly",
                "KiCad layout · Exact CAD · Routed DC model",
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
