"""Replay the joint cases with the exact signed CAD geometry."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view


def render(workspace, event, cache, label, *, omit=(), fault=None):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector((40, 24, 0))
    recenter = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    shown = []
    for item in (node for node in scene.objects if node.type == "MESH"):
        name = item.name.split()[0].split(".")[0]
        if name in omit:
            continue
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = recenter @ placement
        item.data = item.data.copy()
        item.data.materials.clear()
        role = name.split("_")[0]
        item.data.materials.append(finish("joint-fault" if name == fault else f"joint-{role}"))
        shown.append(item)
    view(scene, center, -65, 48, 109)
    return still(scene, cache / f"{label}.png", shown)


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "joint-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "joint-upper": ("416e8a", 0.33, 0.35),
            "joint-lower": ("7e929f", 0.29, 0.4),
            "joint-bolt": ("c58943", 0.2, 0.38),
            "joint-nut": ("a2a9b0", 0.25, 0.4),
            "joint-fault": ("d44a37", 0.22, 0.36),
        }
    )
    first = trace["before"]
    initial = first["joint_check"]
    upgrade = trace["upgrade"]["joint_check"]
    repaired = trace["after"]["joint_check"]
    intact = next(
        item
        for item in initial["case_summary"]
        if item["scenario"] == "intact" and item["load"] == "eccentric_shear"
    )
    failed = initial["worst"]
    report = json.loads(verified(workspace, first, "joint-check.json").read_text())
    case = next(row for row in report["cases"] if row["scenario"] == failed["scenario"])
    lost = next(row for row in report["fit"]["sites"] if row["id"] in case["missing"])
    removed = [lost["bolt"], lost["threads"]["nut"]]
    reworked = repaired["worst"]
    stages = (
        (
            0,
            "Start with the rail joint",
            ("Two plates carry an off-centre load",),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            2,
            "Build and check the grip",
            ("Four M4-size bolts", "8 mm grip measured from STEP"),
            TEAL,
            render(workspace, first, cache, "m4"),
        ),
        (
            6,
            "Intact group clears",
            (
                f"Peak shear {intact['peak_shear_n']:.0f} N",
                f"Assumed slip limit {failed['capacity']:.0f} N",
            ),
            TEAL,
            render(workspace, first, cache, "intact"),
        ),
        (
            10,
            "One bolt lost",
            (f"Neighbor sees {failed['demand']:.0f} N", "Slip demand exceeds limit"),
            RED,
            render(workspace, first, cache, "loss", omit=removed, fault=failed["bolt"]),
        ),
        (
            14,
            "Try the larger bolt",
            (
                f"M5 slip limit {upgrade['worst']['capacity']:.0f} N",
                f"The same layout still sees {failed['demand']:.0f} N",
            ),
            RED,
            render(workspace, trace["upgrade"], cache, "m5", omit=removed, fault=failed["bolt"]),
        ),
        (
            18,
            "Widen the bolt pattern",
            (
                "Rebuild holes, bolts and nuts",
                f"Loss-case demand falls to {reworked['demand']:.0f} N",
            ),
            TEAL,
            render(workspace, trace["after"], cache, "wider", omit=removed),
        ),
        (
            22,
            "Review the revised joint",
            ("12 declared screening cases pass", "10 exact STEP solids"),
            TEAL,
            render(workspace, trace["after"], cache, "revised"),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 26, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            index, (_, title, lines, color, visual) = next(
                (j, stage) for j, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            image = paint(
                bg,
                "Inspection rail joint",
                "Static screening · Illustrative capacities · Exact STEP",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            encoder.stdin.write(image.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
