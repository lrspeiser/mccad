"""Film the exact STEP check, computed load result and held physical claim."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.material_fixture import render, wire
from examples.film.render import FINISH, SCALE, configure
from examples.film.replay import RED, H, W, paint, pipe, still, view
from examples.film.shop_release import pdf_view


def stress_view(workspace, solved, field, cache):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, solved, field)))
    center = Vector((55, 26, 3))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    objects = [obj for obj in scene.objects if obj.type == "MESH"]
    for item in objects:
        transform = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ transform
    view(scene, center, -115, 46, 139)
    return still(scene, cache / "displacement.png", objects)


def movie(workspace, output):
    trace = json.loads((workspace / "evidence-trace.json").read_text())
    cache = output.parent / "engineering-stills"
    cache.mkdir(exist_ok=True)
    FINISH["mass-aluminum"] = ("5f98b5", 0.33, 0.45)
    assembled = render(workspace, trace["model"], cache, "assembly", material="aluminum")
    readback = trace["inspection"]["record"]["assessment"]["dimension_check"]
    solution = trace["load_case"]["fine"]
    field = next(row for row in solution["views"] if row["kind"] == "displacement")
    if trace["blocked_review"]["eligible"] or not trace["preflight"]["eligible"]:
        raise ValueError("Replay must hold physical qualification and approve documentation review")
    low, high = trace["sample"]["record"]["assessment"]["measurement_interval"]
    stages = (
        (
            0,
            "CAD",
            "Lay out the fixture",
            ("110 × 52 mm base", "Two placed risers"),
            TEAL,
            wire(workspace, trace["model"]),
        ),
        (
            3,
            "INSPECTION",
            "Check the STEP thickness",
            (
                f"Readback  {readback['actual_mm']:.2f} mm",
                f"Tolerance  ±{readback['tolerance_mm']:.2f} mm",
            ),
            TEAL,
            pdf_view(workspace, trace["release"], cache),
        ),
        (
            7,
            "SIMULATION",
            "Solve the 10 N load case",
            (
                f"Peak displacement  {solution['displacement_max_mm']:.3f} mm",
                f"Deformation displayed {field['visual_displacement_scale']:g}×",
            ),
            TEAL,
            stress_view(workspace, trace["solver"], field["file"], cache),
        ),
        (
            12,
            "QUALIFICATION",
            "Bench claim stays open",
            (
                f"Synthetic gauge interval  {low:.2f}–{high:.2f} mm",
                "An observed reading is required",
            ),
            RED,
            assembled,
        ),
        (
            17,
            "REVIEW",
            "Sign the shop packet",
            ("STEP inspection and simulation", "Case inputs and records in the ZIP"),
            TEAL,
            assembled,
        ),
    )
    background, seconds, fps = studio(1280, 720), 22, 15
    with pipe(output, fps) as encoder:
        for index in range(seconds * fps):
            t = index / fps
            _, label, title, lines, color, image = next(
                item for item in reversed(stages) if t >= item[0]
            )
            page = paint(
                background,
                "Optical fixture evidence",
                "Signed CAD · Reproducible analysis · Shop review",
                label,
                title,
                lines,
                color,
                image,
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
