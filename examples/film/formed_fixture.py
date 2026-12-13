"""Show the authored parts, the center-seat clash and the released flat pattern."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import INK, TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view


def render(workspace, event, cache, title, *, blocked=False):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector((41, 26, 12))
    transform = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    meshes = [mesh for mesh in scene.objects if mesh.type == "MESH"]
    seen = set()
    for mesh in meshes:
        name = mesh.name.split(" ", 1)[0]
        seen.add(name)
        matrix = mesh.matrix_world.copy()
        mesh.parent = None
        mesh.matrix_world = transform @ matrix
        mesh.data = mesh.data.copy()
        mesh.data.materials.clear()
        role = "clash" if blocked and name in {"seat", "guide"} else name
        mesh.data.materials.append(finish(f"formed-{role}"))
    if seen != {"base", "seat", "tube", "guide", "tab"}:
        raise ValueError(f"Wrong GLB occurrences: {seen}")
    camera = view(scene, center, -115, 43, 118)
    picture = still(scene, cache / f"{title}.png", meshes)
    if blocked:
        x, y = camera((27, 22, 14))
        draw = ImageDraw.Draw(picture)
        draw.ellipse((x - 26, y - 26, x + 26, y + 26), outline=RED, width=4)
        draw.text((x + 32, y - 18), "Pilot and seat", fill=RED, font=font(20, True))
    return picture


def flat_panel(workspace, event):
    report = json.loads(verified(workspace, event, "flat-patterns.json").read_text())["parts"][0]
    verified(workspace, event, report["flat_file"])
    image = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(image)
    ox, oy, scale = 100, 85, 15
    right = ox + scale * report["flat_length_mm"]
    top = oy + scale * report["width_mm"]
    bend = ox + scale * report["bend_line_x_mm"]
    draw.rectangle((ox, oy, right, top), outline=TEAL, width=4)
    draw.line((bend, oy, bend, top), fill=RED, width=3)
    draw.text((bend, top + 24), "BEND UP", fill=RED, font=font(21, True), anchor="mt")
    draw.text(
        ((ox + right) / 2, oy - 32),
        f"{report['flat_length_mm']:.3f} mm",
        fill=INK,
        font=font(24, True),
        anchor="mt",
    )
    return image


def movie(workspace, output):
    trace = json.loads((workspace / "formed-evidence.json").read_text())
    cache = output.parent / "formed-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "formed-base": ("737f89", 0.32, 0.38),
            "formed-seat": ("3884a7", 0.32, 0.35),
            "formed-guide": ("35857e", 0.32, 0.33),
            "formed-tube": ("c79445", 0.30, 0.32),
            "formed-tab": ("688298", 0.30, 0.35),
            "formed-clash": ("db6748", 0.27, 0.33),
        }
    )
    if trace["blank"]["geometry"] != "empty" or not trace["clearance"]["passed"]:
        raise ValueError("The film requires a blank project and a verified final fit")
    first = render(workspace, trace["built"], cache, "raised")
    blocked = render(workspace, trace["blocked"], cache, "blocked", blocked=True)
    repaired = render(workspace, trace["exported"], cache, "seated")
    gap = trace["clearance"]["distance_mm"]
    overlap = trace["blocked"]["issues"][0]["volume_mm3"]
    flat = trace["flat_patterns"]["parts"][0]
    stages = (
        (
            0,
            "PROJECT",
            "Start from empty",
            ("Design a probe-seat fixture", "0 solids in the first revision"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "MODEL",
            "Build five exact solids",
            ("Turned seat and lofted guide", "Swept tube, drafted base, bent tab"),
            TEAL,
            first,
        ),
        (
            7,
            "FIT",
            "Catch the seat clash",
            (f"{overlap:.1f} mm³ of common material", "Preview cannot be committed"),
            RED,
            blocked,
        ),
        (
            12,
            "REPAIR",
            "Resize the lofted pilot",
            ("Change two section radii", f"Minimum gap  {gap:.3f} mm"),
            TEAL,
            repaired,
        ),
        (
            17,
            "FLAT PATTERN",
            "Unfold the bent tab",
            (
                f"{flat['flat_length_mm']:.3f} × {flat['width_mm']:g} mm flat",
                "Cut outline and bend line in DXF",
            ),
            TEAL,
            flat_panel(workspace, trace["exported"]),
        ),
        (
            22,
            "EXPORT",
            "Reopen the final STEP",
            ("Five solids with checked volumes", "Editable history and part STEP"),
            TEAL,
            repaired,
        ),
    )
    background, seconds, fps = studio(1280, 720), 26, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            _, label, title, lines, color, picture = next(
                item for item in reversed(stages) if t >= item[0]
            )
            page = paint(
                background,
                "Probe-seat fixture",
                "Exact CAD features · STEP fit check · Checked DXF",
                label,
                title,
                lines,
                color,
                picture,
                t / seconds,
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
