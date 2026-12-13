"""Film the exact fixture revisions and mark their computed centers of gravity."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import ImageDraw

from examples.film.encode import TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, draw_edges, paint, pipe, still, view

CENTER = Vector((55, 26, 5))


def wire(workspace, event):
    source = json.loads(verified(workspace, event, "source.json").read_text())
    x, y, z = source["graph"]["features"]["base_blank"]["size"]
    profile = [(0, 0, z), (x, 0, z), (x, y, z), (0, y, z), (0, 0, z)]
    project = view(configure(W, 12, "CPU"), CENTER, -115, 46, 139)
    return draw_edges([profile], project)


def render(workspace, event, cache, tag, *, base_only=False, material=None, accent=TEAL):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    shift = Matrix.Translation(-CENTER * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    meshes = []
    for item in (obj for obj in scene.objects if obj.type == "MESH"):
        if base_only and not item.name.startswith("base"):
            continue
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        item.data.materials.clear()
        role = "mass-aluminum" if item.name.startswith("base") else "mass-" + material
        item.data.materials.append(finish(role))
        meshes.append(item)
    project = view(scene, CENTER, -115, 46, 139)
    image = still(scene, cache / f"{tag}.png", meshes)
    if "mass_review" in event:
        x, y = project(event["mass_review"]["center_mm"])
        style = ImageDraw.Draw(image)
        style.line((x, y, x, y - 105), fill=accent, width=3)
        style.ellipse((x - 7, y - 7, x + 7, y + 7), fill=accent, outline="white", width=2)
        style.text((x, y - 118), "Center of gravity", fill=accent, font=font(20, True), anchor="ms")
    return image


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "material-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "mass-aluminum": ("5f98b5", 0.33, 0.45),
            "mass-steel": ("706d6b", 0.44, 0.38),
        }
    )
    a, b = (trace[name]["mass_review"] for name in ("steel", "accepted"))
    stages = (
        (
            0,
            "Lay out the fixture",
            ("110 × 52 mm base", "115 g mass budget"),
            TEAL,
            wire(workspace, trace["initial"]),
        ),
        (
            3,
            "Build the base",
            ("6 mm plate from native CAD", "Exact solid reopened from STEP"),
            TEAL,
            render(workspace, trace["initial"], cache, "base", base_only=True),
        ),
        (
            7,
            "Steel exceeds the limit",
            ("Two 304 stainless risers", f"{a['mass_g']:.1f} g / {a['max_mass_g']:.0f} g"),
            RED,
            render(workspace, trace["steel"], cache, "heavy", material="steel", accent=RED),
        ),
        (
            12,
            "Try aluminum risers",
            ("Lock 6061-T6 properties", "6.35 mm stock reference"),
            TEAL,
            render(workspace, trace["aluminum"], cache, "try", material="aluminum"),
        ),
        (
            17,
            "Recheck mass and fit",
            (f"{b['mass_g']:.1f} g / {b['max_mass_g']:.0f} g", "Center shifts 5.0 mm toward base"),
            TEAL,
            render(workspace, trace["accepted"], cache, "final", material="aluminum"),
        ),
        (
            22,
            "Send the checked files",
            ("3 placed STEP solids", "Matched CAD and BOM masses"),
            TEAL,
            render(workspace, trace["bom"], cache, "delivery", material="aluminum"),
        ),
    )
    seconds, fps, background = 26, 15, studio(1280, 720)
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            index, (_, title, lines, color, image) = next(
                (j, stage) for j, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            frame = paint(
                background,
                "Optical inspection fixture",
                "Native CAD · Nominal material properties · Exact STEP",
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
