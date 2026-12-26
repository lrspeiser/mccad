"""Show the checked flat layout, folded CAD, interference, and repaired assembly."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view
from mccad.sequence import smooth


def flat_view(workspace, artifact):
    data = json.loads(verified(workspace, artifact, "flat-patterns.json").read_text())["parts"][0]
    verified(workspace, artifact, data["flat_file"])
    width, length = data["width_mm"], data["flat_length_mm"]
    scale = 650 / length
    left, top = 89, 146
    right, bottom = left + length * scale, top + width * scale
    image = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(image)
    draw.rectangle((left, top, right, bottom), outline=INK, width=3, fill="#d8e2e8")
    for bend in data["bends"]:
        x = left + bend["line_x_mm"] * scale
        color = TEAL if bend["angle_deg"] > 0 else "#804287"
        for y in range(top, int(bottom), 17):
            draw.line((x, y, x, min(y + 9, bottom)), fill=color, width=3)
        draw.text((x, top - 19), str(bend["bend"]), font=font(20, True), fill=color, anchor="mb")
    for hole in data["holes"]:
        x = left + hole["x_mm"] * scale
        y = bottom - hole["y_mm"] * scale
        r = hole["radius_mm"] * scale
        draw.ellipse((x - r, y - r, x + r, y + r), outline=INK, fill="#eff4f6", width=2)
    y = bottom + 24
    draw.line((left, y, right, y), fill=SLATE, width=2)
    for x in (left, right):
        draw.line((x, y - 7, x, y + 7), fill=SLATE, width=2)
    draw.text(
        (W / 2, y + 15),
        f"{length:.2f} × {width:.0f} mm",
        fill=INK,
        font=font(23, True),
        anchor="mt",
    )
    draw.text((left, bottom + 84), "Bend up", fill=TEAL, font=font(19))
    draw.text((left + 116, bottom + 84), "Bend down", fill="#804287", font=font(19))
    draw.text((left + 254, bottom + 84), "Cut edges and holes", fill=INK, font=font(19))
    return image


def model(workspace, artifact, variant):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    source = verified(workspace, artifact, "assembly.glb")
    bpy.ops.import_scene.gltf(filepath=str(source))
    center = Vector((50.5, 20, 14))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    FINISH["guard"] = ("afc4d1", 0.52, 0.33)
    FINISH["component"] = ("be3d31" if variant == "failed" else "207f72", 0.07, 0.38)
    bpy.context.view_layer.update()
    items = {}
    for item in scene.objects:
        if item.type != "MESH":
            continue
        part = item.name.split()[0]
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        item.data.materials.clear()
        item.data.materials.append(finish(part))
        items[part] = item
    if set(items) != {"guard", "component"}:
        raise ValueError(f"Unexpected guard occurrences: {list(items)}")
    view(scene, center, -62, 31, 125)
    return scene, items


def insertion(workspace, artifact, cache):
    scene, items = model(workspace, artifact, "accepted")
    component = items["component"]
    final = component.location.copy()
    frames = []
    for i in range(20):
        component.location = final + Vector((0, -36, 0)) * (SCALE * (1 - smooth(i / 19)))
        frames.append(still(scene, cache / f"fit-{i:02d}.png", list(items.values())))
    return frames


def movie(workspace, output):
    trace = json.loads((workspace / "sheet-fold-evidence.json").read_text())
    cache = workspace / "sheet-fold-stills"
    cache.mkdir(exist_ok=True)
    first, failed, final = (trace[k] for k in ("first", "failed", "exported"))
    scene, items = model(workspace, first, "initial")
    folded = still(scene, cache / "folded.png", [items["guard"]])
    scene, items = model(workspace, failed, "failed")
    clash = still(scene, cache / "clash.png", list(items.values()))
    frames = insertion(workspace, final, cache)
    overlap = failed["issues"][0]["volume_mm3"]
    gap = trace["clearance"]["distance_mm"]
    stages = (
        (
            0,
            "Start with a blank design",
            ("Protect an electronics module", "Use one piece of 1.5 mm sheet"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            4,
            "Lay out the flat sheet",
            ("Four bend lines and six holes", "Actual layout from the checked DXF"),
            TEAL,
            flat_view(workspace, first),
        ),
        (
            8,
            "Build the folded solid",
            ("Five straight flanges", "Each hole stays on its own face"),
            TEAL,
            folded,
        ),
        (
            12,
            "The guard hits the module",
            (f"{overlap:,.1f} mm³ common volume", "Outpace blocks the preview"),
            RED,
            clash,
        ),
        (
            17,
            "Raise both side flanges",
            ("14 mm to 19 mm on both sides", "Illustrated insertion"),
            TEAL,
            frames[0],
        ),
        (
            22,
            "Check the repaired fit",
            (f"{gap:.2f} mm exact clearance", "The two STEP solids reopen"),
            TEAL,
            frames[-1],
        ),
        (
            27,
            "Export both shapes",
            ("Folded and flat STEP", "DXF, bend table, and drawing"),
            TEAL,
            flat_view(workspace, final),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 32, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            number, (start, title, lines, color, visual) = next(
                (j, stage)
                for j, stage in reversed(tuple(enumerate(stages, start=1)))
                if t >= stage[0]
            )
            if start == 17:
                visual = frames[min(len(frames) - 1, round((t - start) * 6))]
            page = paint(
                bg,
                "Four-bend sheet guard",
                "Verified sheet layout and exact CAD fit",
                f"{number} / {len(stages)}",
                title,
                lines,
                color,
                visual,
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
