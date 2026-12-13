"""Film the authored part and the finite element fields from its signed runs."""

import argparse
import itertools
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import ImageDraw

from examples.film.encode import TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import SCALE, configure, finish
from examples.film.replay import RED, H, W, draw_edges, paint, pipe, still, view

CENTER = Vector((60, 0, 0))


def sketch(workspace, event):
    box = json.loads(verified(workspace, event, "source.json").read_text())["graph"]["features"][
        "blank"
    ]
    corners = [
        tuple(x + s * n for x, s, n in zip(box["origin"], box["size"], corner, strict=True))
        for corner in itertools.product((0, 1), repeat=3)
    ]
    camera = view(configure(W, 12, "CPU"), CENTER, -100, 31, 150)
    return draw_edges(
        (
            (a, b)
            for a, b in itertools.combinations(corners, 2)
            if sum(x != y for x, y in zip(a, b)) == 1
        ),
        camera,
    )


def render(workspace, event, cache, stage, field=None, *, faces=False):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    path = verified(workspace, event, field or "assembly.glb")
    bpy.ops.import_scene.gltf(filepath=str(path))
    shift = Matrix.Translation(-CENTER * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    items = [item for item in scene.objects if item.type == "MESH"]
    for item in items:
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        if not field:
            item.data.materials.clear()
            item.data.materials.append(finish("plate"))
    project = view(scene, CENTER, -100, 31, 150)
    image = still(scene, cache / f"{stage}.png", items)
    if faces:
        plan = json.loads(verified(workspace, faces, "analysis-case.json").read_text())
        draw = ImageDraw.Draw(image)
        for name, color, label in (("clamp", TEAL, "Fixed face"), ("tip", RED, "80 N down")):
            region = plan["surfaces"][name]
            x, y = project(region["center_mm"])
            draw.line((x, y - 53, x, y), fill=color, width=3)
            draw.polygon(((x - 5, y - 10), (x + 5, y - 10), (x, y)), fill=color)
            draw.text((x, y - 66), label, fill=color, font=font(20, True), anchor="ms")
    return image


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "structural-stills"
    cache.mkdir(exist_ok=True)
    first, revised = trace["initial_model"], trace["revised_model"]
    first_result, revised_result = trace["initial_payload"], trace["revised_payload"]

    def field(tag, kind):
        case = trace[f"{tag}_payload"]
        return next(row["file"] for row in case["fine"]["views"] if row["kind"] == kind)

    a, b = (case["fine"]["displacement_max_mm"] for case in (first_result, revised_result))
    stages = (
        (
            0,
            "Define the blank",
            ("120 × 30 × 6 mm", "Wireframe from the CAD dimensions"),
            TEAL,
            sketch(workspace, first),
        ),
        (
            4,
            "Load the solid",
            ("Clamp one end face", "Apply 80 N to the opposite face"),
            TEAL,
            render(workspace, first, cache, "initial", faces=trace["initial_plan"]),
        ),
        (
            8,
            "Displacement fails",
            (f"Peak {a:.2f} mm · limit 0.30 mm", "Deformation shown 14×"),
            RED,
            render(workspace, trace["initial"], cache, "failed", field("initial", "displacement")),
        ),
        (
            12,
            "Thicken the arm",
            ("Change 6 mm to 12 mm", "Commit a new editable revision"),
            TEAL,
            render(workspace, revised, cache, "revised"),
        ),
        (
            16,
            "Rerun the same load",
            (f"Peak {b:.3f} mm · limit 0.30 mm", "Deformation shown 14×"),
            TEAL,
            render(workspace, trace["revised"], cache, "passed", field("revised", "displacement")),
        ),
        (
            21,
            "Review the stress field",
            ("Independent coarse and fine meshes", "Reopened STEP and VTK fields"),
            TEAL,
            render(workspace, trace["revised"], cache, "stress", field("revised", "stress")),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 26, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            index, (_, title, lines, color, image) = next(
                (j, stage) for j, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            frame = paint(
                bg,
                "Cantilever arm",
                "Static linear elasticity · Signed CAD and solver fields",
                f"{index + 1} / {len(stages)}",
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
