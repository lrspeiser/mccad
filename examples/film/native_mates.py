"""Film solved native mate poses from their signed assembly GLBs."""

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


def solid(workspace, event, cache, stage):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector((27, 24, 6))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    meshes = [item for item in scene.objects if item.type == "MESH"]

    def key(item):
        return item.name.split()[0].split(".")[0]

    if {key(item) for item in meshes} != {"base", "arm", "head", "stop"}:
        raise ValueError("unexpected sensor guard occurrence set")
    for item in meshes:
        matrix = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ matrix
        item.data = item.data.copy()
        item.data.materials.clear()
        name = "stop-fault" if key(item) == "stop" and stage == "clash" else "guard-" + key(item)
        item.data.materials.append(finish(name))
    view(scene, center, -73, 52, 100)
    return still(scene, cache / f"{stage}.png", meshes)


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "mate-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "guard-base": ("697d91", 0.38, 0.3),
            "guard-arm": ("247a9e", 0.31, 0.28),
            "guard-head": ("2b957a", 0.22, 0.34),
            "guard-stop": ("cd8b47", 0.27, 0.36),
            "stop-fault": ("de4638", 0.2, 0.32),
        }
    )
    closed = solid(workspace, trace["closed"], cache, "closed")
    clash = solid(workspace, trace["clash"], cache, "clash")
    corrected = solid(workspace, trace["repaired_midway"], cache, "corrected")
    finished = solid(workspace, trace["final"], cache, "finished")
    volume = trace["clash"]["issues"][0]["volume_mm3"]
    gap = trace["final"]["fit"]["pairs"][0]["distance_mm"]
    stages = (
        (
            0,
            "Start with named datums",
            ("Seat the hinge, slider and stop",),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Solve the closed pose",
            ("Four solids in nested groups", "Hinge and slider can move"),
            TEAL,
            closed,
        ),
        (
            7,
            "Flag contradictory inputs",
            ("A fixed reference misses by 1 mm", "120° exceeds the joint limit"),
            RED,
            closed,
        ),
        (
            10,
            "The arm hits at 45°",
            (f"{volume:.1f} mm³ of exact overlap", "Commit blocked"),
            RED,
            clash,
        ),
        (
            14,
            "Relocate the stop",
            ("Check the same 45° pose again", "The rebuilt pose clears"),
            TEAL,
            corrected,
        ),
        (
            18,
            "Accept the open pose",
            (
                "90° hinge · 7 mm slider",
                f"{gap:g} mm arm-to-stop clearance",
                "Four checked STEP solids",
            ),
            TEAL,
            finished,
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
                "Sensor guard",
                "Native mates · Exact geometry · STEP",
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
