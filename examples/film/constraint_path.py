"""Film the exact profiles and exported variants of the arc-guide fixture."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, draw_edges, paint, pipe, still, view


def solid(workspace, event, cache, stage):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector((55, 15, 4))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    meshes = [item for item in scene.objects if item.type == "MESH"]
    if {item.name.split()[0].split(".")[0] for item in meshes} != {"guide", "stop"}:
        raise ValueError("unexpected guide fixture occurrence set")
    for item in meshes:
        matrix = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ matrix
        item.data = item.data.copy()
        item.data.materials.clear()
        key = (
            "plate"
            if item.name.startswith("guide")
            else ("guide-fault" if stage == "clash" else "guide-stop")
        )
        item.data.materials.append(finish(key))
    view(scene, center, -71, 51, 129)
    return still(scene, cache / f"{stage}.png", meshes)


def movie(workspace, output):
    cache = output.parent / "constraint-stills"
    cache.mkdir(exist_ok=True)
    trace = json.loads((workspace / "trace.json").read_text())
    initial, clash, shorter, exported = (
        trace[k] for k in ("initial", "clash", "shorter", "exported")
    )
    verified(workspace, initial, "part-guide.step")
    if trace["edges"]["source_sha256"] != initial["sha256"]["part-guide.step"]:
        raise ValueError("wire and STEP evidence disagree")
    wires = draw_edges(
        trace["edges"]["wires"], lambda p: (W / 2 + (p[0] - 37.5) * 8, H / 2 - (p[1] - 15) * 8)
    )
    FINISH.update({"guide-stop": ("4ba2a2", 0.29, 0.34), "guide-fault": ("dc4334", 0.18, 0.3)})
    overlap = clash["issues"][0]["volume_mm3"]
    stages = (
        (
            0,
            "Start a fixture",
            ("Arc-ended guide", "One mounting bore", "Separate stop"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Constrain the sketch",
            (
                "One missing dimension flagged",
                "Resolve conflicting reach values",
                "Set reach to 60 mm",
            ),
            TEAL,
            wires,
        ),
        (
            7,
            "Build the first assembly",
            ("Lines and a circular arc", "Extrude 8 mm and cut the bore", "Guide and stop clear"),
            TEAL,
            solid(workspace, initial, cache, "initial"),
        ),
        (
            11,
            "Longer guide hits stop",
            ("Edit reach to 74 mm", f"{overlap:.1f} mm³ of exact overlap", "Commit blocked"),
            RED,
            solid(workspace, clash, cache, "clash"),
        ),
        (
            15,
            "Review a shorter option",
            ("63 mm reach", "Stop stays in place", "Fit check passes"),
            TEAL,
            solid(workspace, shorter, cache, "shorter"),
        ),
        (
            19,
            "Keep the longer guide",
            ("74 mm reach", "Move the stop to X = 94 mm", "5 mm gap · STEP verified"),
            TEAL,
            solid(workspace, exported, cache, "final"),
        ),
    )
    bg = studio(1280, 720)
    seconds, fps = 24, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            index, (_, title, lines, color, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            page = paint(
                bg,
                "Arc guide fixture",
                "Named constraints · Exact solids · Reviewed STEP",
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
