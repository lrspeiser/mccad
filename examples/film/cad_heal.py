"""Film the signed imported skin and the independently reopened repair."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import ImageDraw

from examples.film.encode import INK, TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import SCALE, configure
from examples.film.replay import RED, H, W, paint, pipe, still, view


def assembly(workspace, event, cache, filename):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    path = verified(workspace, event, filename)
    bpy.ops.import_scene.gltf(filepath=str(path.resolve()))
    center = Vector((48, 0, -3))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    objects = [obj for obj in scene.objects if obj.type == "MESH"]
    expected = {row["id"] for row in event["items"]}
    if {item.name.split(" ", 1)[0] for item in objects} != expected:
        raise ValueError("Rendered STEP occurrences differ from the signed manifest")
    for obj in objects:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = shift @ world
    view(scene, center, -75, 37, 204)
    return still(scene, cache / f"{filename}.png", objects)


def seam(image, gap):
    panel = image.copy()
    draw = ImageDraw.Draw(panel)
    draw.rounded_rectangle((48, 27, 336, 181), 12, fill="#f3f8fa", outline="#adbec9", width=2)
    draw.text((65, 53), "SEAM DETAIL · MAGNIFIED", fill=INK, font=font(17, True))
    draw.line(((74, 95), (201, 95)), fill="#477fa0", width=7)
    draw.line(((201, 124), (201, 164)), fill="#477fa0", width=7)
    draw.line(((213, 95), (213, 124)), fill=RED, width=2)
    draw.text((226, 91), f"{gap * 1000:g} µm", fill=RED, font=font(20, True))
    return panel


def movie(root, output):
    evidence = json.loads((root / "cad-heal-evidence.json").read_text())
    workspace = root / "workspace"
    cache = output.parent / "repair-stills"
    cache.mkdir(exist_ok=True)
    source = assembly(workspace, evidence["before"], cache, "original.glb")
    repaired = assembly(workspace, evidence["after"], cache, "assembly.glb")
    blocked = evidence["blocked"]["results"][0]
    repaired_def = evidence["repair"]["results"][0]
    if blocked["status"] != "blocked" or repaired_def["status"] != "candidate":
        raise ValueError("Film requires a rejected and a verified repair")
    before = evidence["gmsh_readback"]["source"]["solids"]
    after = evidence["gmsh_readback"]["repaired"]["solids"]
    background, seconds, fps = studio(1280, 720), 20, 15
    stages = (
        (
            0,
            "IMPORT",
            "Open the fixture STEP",
            (f"{before} closed solid", "2 surface-only collars"),
            TEAL,
            source,
        ),
        (
            4,
            "INSPECT",
            "Find the open seam",
            (f"{blocked['free_edges']} free edges at 0.001 mm", "No repaired STEP issued"),
            RED,
            seam(source, evidence["gap_mm"]),
        ),
        (
            9,
            "REPAIR",
            "Sew the two collars",
            (
                "0.01 mm repair tolerance",
                "One shared definition",
                "Names, poses and finishes retained",
            ),
            TEAL,
            repaired,
        ),
        (
            15,
            "REOPEN",
            "Verify the AP242 export",
            (f"Gmsh reopened {after} closed solids", "Original STEP and repair report saved"),
            TEAL,
            repaired,
        ),
    )
    with pipe(output, fps) as process:
        for frame in range(seconds * fps):
            t = frame / fps
            _, label, title, lines, color, visual = next(
                item for item in reversed(stages) if t >= item[0]
            )
            page = paint(
                background,
                "Inspection fixture STEP repair",
                "Signed CAD geometry · Gmsh readback",
                label,
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            process.stdin.write(page.tobytes())
        process.stdin.close()
        if process.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
