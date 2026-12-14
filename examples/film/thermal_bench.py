"""Show the authored heat spreader and the actual temperature fields."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import INK, TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import SCALE, configure, finish
from examples.film.replay import RED, H, W, draw_edges, paint, pipe, still, view

CENTER = Vector((30, 0, 0))


def outline(workspace, model):
    feature = json.loads(verified(workspace, model, "source.json").read_text())["graph"][
        "features"
    ]["blank"]
    x, y, z = feature["origin"]
    length, width = feature["size"]
    rectangle = [
        (x, y, z),
        (x + length, y, z),
        (x + length, y + width, z),
        (x, y + width, z),
        (x, y, z),
    ]
    scene = configure(W, 12, "CPU")
    return draw_edges([rectangle], view(scene, CENTER, -76, 35, 82))


def render(workspace, artifact, cache, stage, field=None):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    source = verified(workspace, artifact, field["file"] if field else "assembly.glb")
    bpy.ops.import_scene.gltf(filepath=str(source))
    shift = Matrix.Translation(-CENTER * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    items = [item for item in scene.objects if item.type == "MESH"]
    if not items:
        raise ValueError("Missing spreader mesh")
    for item in items:
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        if not field:
            item.data.materials.clear()
            item.data.materials.append(finish("plate"))
    view(scene, CENTER, -76, 35, 82)
    image = still(scene, cache / f"{stage}.png", items)
    if field:
        draw = ImageDraw.Draw(image)
        x, y, width = W // 2 - 130, H - 75, 260
        for i, rgba in enumerate(field["colors"]):
            left = x + i * width / len(field["colors"])
            right = x + (i + 1) * width / len(field["colors"])
            draw.rectangle(
                (left, y, right, y + 14),
                fill=tuple(round(255 * value ** (1 / 2.2)) for value in rgba[:3]) + (255,),
            )
        draw.text((x, y + 23), f"{field['min_c']:.2f} °C", font=font(16), fill=INK, anchor="lt")
        draw.text(
            (x + width, y + 23), f"{field['max_c']:.2f} °C", font=font(16), fill=INK, anchor="rt"
        )
    return image


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = workspace / "thermal-stills"
    cache.mkdir(exist_ok=True)
    first, revised = trace["initial_model"], trace["revised_model"]
    hot, cool, internal = (trace[f"{tag}_result"] for tag in ("initial", "revised", "internal"))
    stages = (
        (
            0,
            "Start with an empty project",
            ("Keep the spreader below 40 °C",),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Lay out the spreader",
            ("60 × 20 mm outline", "The authored CAD wireframe"),
            TEAL,
            outline(workspace, first),
        ),
        (
            7,
            "Extrude the first solid",
            ("8 mm thick", "1 W input · 20 °C ambient"),
            TEAL,
            render(workspace, first, cache, "solid"),
        ),
        (
            11,
            "The first model runs hot",
            (
                f"{hot['summary']['max_temperature_c']:.2f} °C against a 40 °C limit",
                "The solver flags the solid",
            ),
            RED,
            render(workspace, trace["initial"], cache, "hot", hot["view"]),
        ),
        (
            16,
            "Edit the extrusion",
            ("Increase thickness to 16 mm", "Keep the same heat input and cooling"),
            TEAL,
            render(workspace, revised, cache, "edit"),
        ),
        (
            20,
            "The revised model passes",
            (
                f"{cool['summary']['max_temperature_c']:.2f} °C against a 40 °C limit",
                "Export STEP, meshes and temperature fields",
            ),
            TEAL,
            render(workspace, trace["revised"], cache, "cool", cool["view"]),
        ),
        (
            25,
            "Check a second heat case",
            (
                "2 W generated throughout the solid",
                "Peak within 0.02 °C of theory",
            ),
            TEAL,
            render(workspace, trace["internal"], cache, "internal", internal["view"]),
        ),
    )
    background, seconds, fps = studio(1280, 720), 31, 15
    with pipe(output, fps) as encoder:
        for frame_index in range(seconds * fps):
            t = frame_index / fps
            number, (_, title, lines, color, image) = next(
                (i, stage)
                for i, stage in reversed(tuple(enumerate(stages, start=1)))
                if t >= stage[0]
            )
            frame = paint(
                background,
                "Heat spreader",
                "Steady thermal analysis · Actual CAD and temperature fields",
                f"{number} / {len(stages)}",
                title,
                lines,
                color,
                image,
                t / seconds,
            )
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
