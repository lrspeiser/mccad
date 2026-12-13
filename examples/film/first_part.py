"""Film the checked first-part workflow using the MCP-derived viewport meshes."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from examples.film.encode import TEAL, studio
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, draw_edges, paint, pipe, still, view


def verified(workspace, event, name):
    path = workspace / "v2" / event["run"] / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != event["sha256"][name]:
        raise ValueError(f"changed replay input: {path}")
    return path


def solid(workspace, event, cache, stage):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector((87, 20, 3))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    mesh_items = [item for item in scene.objects if item.type == "MESH"]
    if {item.name.split()[0] for item in mesh_items} != {"left", "right"}:
        raise ValueError("unexpected fixture occurrence set")
    for item in mesh_items:
        matrix = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ matrix
        item.data = item.data.copy()
        item.data.materials.clear()
        item.data.materials.append(
            finish("plate" if item.name.startswith("left") else "fixture-" + stage)
        )
    view(scene, center, -66, 42, 184)
    return still(scene, cache / f"{stage}.png", mesh_items)


def sketch(workspace, event):
    graph = json.loads(verified(workspace, event, "source.json").read_text())["graph"]
    outline, bore = (graph["features"][name] for name in ("outline", "bore"))
    x, y, z = outline["origin"]
    width, depth = outline["size"]
    cx, cy, _ = bore["origin"]
    radius = bore["radius"]
    rectangle = [
        (x, y, z),
        (x + width, y, z),
        (x + width, y + depth, z),
        (x, y + depth, z),
        (x, y, z),
    ]
    circle = [
        (cx + radius * math.cos(i * math.tau / 90), cy + radius * math.sin(i * math.tau / 90), z)
        for i in range(91)
    ]
    return draw_edges(
        (rectangle, circle),
        lambda p: (W / 2 + 8 * (p[0] - x - width / 2), H / 2 - 8 * (p[1] - y - depth / 2)),
    )


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "first-part-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "fixture-initial": ("249291", 0.35, 0.29),
            "fixture-clash": ("e24535", 0.1, 0.32),
            "fixture-final": ("249291", 0.35, 0.29),
        }
    )
    initial, clash, final = [trace[key] for key in ("initial", "clash", "final")]
    volume = clash["issues"][0]["volume_mm3"]
    stages = (
        (
            0,
            "From a blank project",
            ("50.8 × 30 mm outline", "6 mm diameter bore", "All sketch dimensions set"),
            TEAL,
            sketch(workspace, initial),
        ),
        (
            4,
            "Build the solids",
            ("Extrude 6 mm", "Cut the bore", "Place two identical parts"),
            TEAL,
            solid(workspace, initial, cache, "initial"),
        ),
        (
            8,
            "The wider part clashes",
            ("Change the width to 75 mm", f"{volume:,.0f} mm³ of exact overlap", "Commit blocked"),
            RED,
            solid(workspace, clash, cache, "clash"),
        ),
        (
            13,
            "Choose a repaired layout",
            (
                "Two placements pass",
                "Move the right part to X = 90 mm",
                "Accept the smaller footprint",
            ),
            TEAL,
            solid(workspace, final, cache, "final"),
        ),
    )
    bg = studio(1280, 720)
    fps = 15
    seconds = 19
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            i, (_, title, lines, color, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            footer = (
                "STEP, GLB and editable source" if i == len(stages) - 1 else "Exact CAD workflow"
            )
            page = paint(
                bg,
                "Optical locator fixture",
                footer,
                f"{i + 1} / 4",
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait() != 0:
            raise RuntimeError("film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
