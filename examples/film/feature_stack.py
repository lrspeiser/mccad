"""Film the checked feature-stack fixture using the exported preview meshes."""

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
    center = Vector((0, 21, 6))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    meshes = [item for item in scene.objects if item.type == "MESH"]
    if {item.name.split()[0].split(".")[0] for item in meshes} != {"right", "left"}:
        raise ValueError("unexpected mirrored fixture occurrence set")
    for item in meshes:
        matrix = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ matrix
        item.data = item.data.copy()
        item.data.materials.clear()
        key = "fixture-right" if item.name.startswith("right") else "fixture-left"
        item.data.materials.append(finish(key))
    view(scene, center, -66, 51, 177)
    return still(scene, cache / f"{stage}.png", meshes)


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    if trace["blocked"]["status"] != "invalid" or not trace["beveled"]["can_commit"]:
        raise ValueError("the replay needs a rejected order and an accepted alternative")
    cache = output.parent / "feature-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "fixture-left": ("417890", 0.31, 0.32),
            "fixture-right": ("356995", 0.28, 0.31),
        }
    )
    stages = (
        (
            0,
            "Start from an empty project",
            ("Fixture plate and mirrored mate",),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            2,
            "Set up the stock",
            ("Extrude the rectangular blank", "Mirror the finished definition"),
            TEAL,
            solid(workspace, trace["blank"], cache, "blank"),
        ),
        (
            5,
            "Raise the top face",
            ("Add 2 mm of stock", "Drill references the raised face"),
            TEAL,
            solid(workspace, trace["raised"], cache, "raised"),
        ),
        (
            8,
            "Cut the screw seats",
            ("Four through holes per part", "11 mm counterbore diameter"),
            TEAL,
            solid(workspace, trace["drilled"], cache, "drilled"),
        ),
        (
            11,
            "Reject a reordered drill",
            ("Its reference face comes later", "Last valid solid stays open"),
            RED,
            solid(workspace, trace["rounded"], cache, "rounded"),
        ),
        (
            15,
            "Compare square corners",
            ("Deepen the seats to 4 mm", "Suppress the corner finish"),
            TEAL,
            solid(workspace, trace["square"], cache, "square"),
        ),
        (
            19,
            "Apply the beveled pair",
            ("Chamfer before drilling", "Two STEP solids · 10 mm gap"),
            TEAL,
            solid(workspace, trace["final"], cache, "final"),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 24, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            index, (_, title, lines, color, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            page = paint(
                bg,
                "Counterbore fixture",
                "Feature order · Checked solids · STEP",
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
