"""Film a native project handoff using checked GLBs from both workspaces."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import H, W, paint, pipe, still, view


def solid(workspace, event, cache, stage, *, center_mm=(67.5, 18, 4), ortho_mm=170):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector(center_mm)
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    meshes = [item for item in scene.objects if item.type == "MESH"]
    if {item.name.split()[0].split(".")[0] for item in meshes} != {"front", "rear"}:
        raise ValueError("unexpected sensor fixture occurrence set")
    for item in meshes:
        matrix = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ matrix
        item.data = item.data.copy()
        item.data.materials.clear()
        material = "transfer-front" if item.name.startswith("front") else "transfer-rear"
        item.data.materials.append(finish(material))
    view(scene, center, -72, 57, ortho_mm)
    return still(scene, cache / f"{stage}.png", meshes)


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    author = workspace / "source"
    recipient = workspace / "recipient"
    text = trace["intent"]["metadata"]
    if trace["import"]["imported_head"] != trace["exported"]["revision"]:
        raise ValueError("The recipient must reopen the exact archived revision")
    cache = output.parent / "portable-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {"transfer-front": ("3f789a", 0.3, 0.32), "transfer-rear": ("317c74", 0.33, 0.31)}
    )
    stages = (
        (
            0,
            "Start a sensor fixture",
            ("Two aluminum plates", "12 mm minimum service gap"),
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Build the first revision",
            ("48 mm wide", "Two mounting holes per plate"),
            solid(author, trace["initial"], cache, "initial"),
        ),
        (
            7,
            "Save an editable project",
            ("Increase width to 54 mm", "Archive both revisions and intent"),
            solid(author, trace["exported"], cache, "author"),
        ),
        (
            12,
            "Reopen the project",
            (
                "Restore both revision IDs",
                "Rebuild the same geometry",
                "Keep the clearance requirement",
            ),
            solid(recipient, trace["reopened"], cache, "restored"),
        ),
        (
            17,
            "Continue editing the copy",
            ("Change both plates to 60 mm", "Verify 15 mm service gap", "Export the new STEP"),
            solid(recipient, trace["final"], cache, "recipient"),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 22, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            index, (_, title, lines, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            page = paint(
                bg,
                text["title"],
                "Design intent · Editable history · Checked STEP",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                TEAL,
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
