"""Replay a changed assembly and its measured purchase quantities."""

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
from mccad.joints import SCREWS


def model(workspace, event, output, *, only_plates=False):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    center = Vector((37, 24, 0))
    offset = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    shown = []
    for item in (node for node in scene.objects if node.type == "MESH"):
        key = item.name.split()[0].split(".")[0]
        if only_plates and key not in {"base", "cover"}:
            continue
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = offset @ placement
        item.data = item.data.copy()
        item.data.materials.clear()
        role = key if key in {"base", "cover"} else "new" if key.endswith("_5") else "hardware"
        item.data.materials.append(finish("bom-" + role))
        shown.append(item)
    view(scene, center, -68, 52, 102)
    return still(scene, output, shown)


def worksheet(report):
    page = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(page)
    d.rounded_rectangle((39, 55, 789, 476), 13, fill="#fbfcfd", outline="#bccbd2", width=2)
    d.text((68, 108), "Vendor worksheet", fill=INK, font=font(28, True), anchor="lm")
    d.text(
        (68, 153),
        f"{report['summary']['batch']} fixtures · {report['summary']['occurrences_per_unit']} occurrences each",
        fill=SLATE,
        font=font(17),
        anchor="lm",
    )
    for x, title in ((68, "SUPPLIER / SKU"), (425, "NEEDED"), (575, "ON HAND"), (752, "ORDER")):
        d.text((x, 214), title, fill=TEAL, font=font(13, True), anchor="rm" if x != 68 else "lm")
    for index, row in enumerate(report["orders"]):
        y = 249 + index * 43
        d.line((68, y - 20, 752, y - 20), fill="#d1dde2", width=1)
        d.text(
            (68, y), row["vendor"] + " / " + row["sku"], font=font(15, True), fill=INK, anchor="lm"
        )
        font_info = font(16)
        d.text((425, y), str(row["pieces_needed"]), font=font_info, fill=INK, anchor="rm")
        d.text((575, y), str(row["on_hand_pieces"]), font=font_info, fill=INK, anchor="rm")
        d.text(
            (752, y),
            f"{row['order_packs']} × {row['offer']['pack_qty']}",
            font=font_info,
            fill=INK,
            anchor="rm",
        )
    d.text(
        (68, 438),
        "Observed prices · Supplier availability and lead times require confirmation",
        fill=SLATE,
        font=font(13),
        anchor="lm",
    )
    return page


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "bom-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "bom-base": ("718e9e", 0.34, 0.36),
            "bom-cover": ("457d9c", 0.29, 0.33),
            "bom-hardware": ("ac8d58", 0.24, 0.29),
            "bom-new": ("06867b", 0.27, 0.32),
        }
    )
    first, last = [
        json.loads(verified(workspace, trace[name], "bom.json").read_text())
        for name in ("before", "after")
    ]
    s0, s1 = (
        next(row for row in doc["orders"] if row["sku"] == SCREWS[12].sku) for doc in (first, last)
    )
    stock = model(workspace, trace["before"], cache / "blank.png", only_plates=True)
    four = model(workspace, trace["before"], cache / "four.png")
    five = model(workspace, trace["after"], cache / "five.png")
    stages = (
        (0, "Start with a fixture", ("Plan a batch of six",), TEAL, Image.new("RGBA", (W, H))),
        (2, "Make two matching plates", ("Native blanks share a stock sheet",), TEAL, stock),
        (
            5,
            "Count the four mounts",
            (f"{s0['pieces_needed']} screws total", "One 25-piece pack"),
            TEAL,
            four,
        ),
        (
            9,
            "Add a fifth mount",
            (f"{s1['pieces_needed']} screws total", "Both plate stock bindings need review"),
            RED,
            five,
        ),
        (
            14,
            "Recheck the revised plates",
            ("Plate geometry accepted again", "Screw and washer IDs carry forward"),
            TEAL,
            five,
        ),
        (
            18.5,
            "Export the worksheet",
            (
                f"{s1['on_hand_pieces']} screws on hand",
                f"{s1['net_pieces']} to source",
                f"{s1['order_packs']} packs · {s1['extra_pieces']} extra pieces",
            ),
            TEAL,
            worksheet(last),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 24, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            i, (_, title, lines, color, visual) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            image = paint(
                bg,
                "Sensor fixture",
                "Actual CAD counts · Locked supplier references · Review worksheet",
                f"{i + 1} / {len(stages)}",
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            encoder.stdin.write(image.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
