"""Replay a completed Mac CAD Chat session using its verified preview GLBs."""

import argparse
import hashlib
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from .encode import INK, SLATE, TEAL, font, studio
from .render import SCALE, configure
from .replay import H, W, paint, pipe, still, view


def render(root, run, work):
    folder = root / "v2" / run
    manifest = json.loads((folder / "manifest.json").read_text())
    glb = folder / "assembly.glb"
    if hashlib.sha256(glb.read_bytes()).hexdigest() != manifest["sha256"][glb.name]:
        raise ValueError("CAD preview does not match its manifest")
    outline = json.loads((folder / "source.json").read_text())["graph"]["features"]["outline"]
    width, depth = outline["size"]
    height = outline["height"]
    center = Vector((width / 2, depth / 2, height / 2))
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(glb.resolve()))
    bpy.context.view_layer.update()
    scale = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    meshes = [obj for obj in scene.objects if obj.type == "MESH"]
    if len(meshes) != manifest["solids"]:
        raise ValueError("incomplete preview mesh")
    for obj in meshes:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = scale @ world
    view(scene, center, -65, 42, 119)
    return still(scene, work / f"{run}.png", meshes)


def replay(root, output):
    desktop = root / "desktop"
    history = json.loads((desktop / "chat-history.json").read_text())
    present = json.loads((desktop / "present.json").read_text())
    options = history["options"]
    chosen = next(option for option in options if option["id"] == history["applied"])
    result = root / "v2" / present["run"]
    manifest = json.loads((result / "manifest.json").read_text())
    if history["revision"] != manifest["revision"] or history["needsExport"]:
        raise ValueError("Chat did not apply and export the selected revision")
    if (
        hashlib.sha256((result / "assembly.step").read_bytes()).hexdigest()
        != manifest["sha256"]["assembly.step"]
    ):
        raise ValueError("Export does not match the chat result")
    cache = output.parent / "chat-stills"
    cache.mkdir(exist_ok=True)
    models = [render(root, item["id"], cache) for item in options]
    final = render(root, present["run"], cache)

    brief = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(brief)
    draw.rounded_rectangle(
        (120, 174, 704, 345), radius=18, fill="#f7fbfd", outline="#b8cbd3", width=2
    )
    draw.text((149, 205), "DESIGN BRIEF", font=font(20, True), fill=TEAL)
    prompt = next(item["text"] for item in history["messages"] if item["role"] == "user")
    words = prompt.rsplit(" with ", 1)
    draw.multiline_text((149, 251), "\nwith ".join(words), fill=INK, font=font(23), spacing=13)

    comparison = Image.new("RGBA", (W, H))
    labels = ImageDraw.Draw(comparison)
    for i, (item, visual) in enumerate(zip(options, models, strict=True)):
        card = visual.copy()
        card.thumbnail((412, 367))
        x = i * 410
        comparison.paste(card, (x, 130), card)
        labels.text((x + 205, 426), item["label"], fill=INK, font=font(25, True), anchor="mm")
        labels.text(
            (x + 205, 460), f"{item['mass_g']:.1f} g", fill=SLATE, font=font(20), anchor="mm"
        )

    stamps = (
        (
            60,
            "Describe the part",
            ("Enter the dimensions and bore", "in the native Mac chat pane."),
            brief,
        ),
        (
            88,
            "Compare exact solids",
            ("Two signed previews from MCP.", "Click View to inspect either one."),
            comparison,
        ),
        (
            75,
            "Apply and export",
            (
                f"Selected {chosen['label']}",
                f"{manifest['solids']} checked STEP solid",
                "The conversation reopens with it.",
            ),
            final,
        ),
    )
    bg = studio(1280, 720)
    total = sum(item[0] for item in stamps)
    frame = 0
    with pipe(output, 15) as encoder:
        for number, (duration, title, lines, visual) in enumerate(stamps, 1):
            for _ in range(duration):
                page = paint(
                    bg,
                    "CAD chat in the Mac app",
                    "Recorded project and CAD files",
                    f"{number} / 3",
                    title,
                    lines,
                    TEAL,
                    visual,
                    frame / total,
                )
                encoder.stdin.write(page.tobytes())
                frame += 1
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("chat replay encoding failed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workspace", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    replay(args.workspace, args.output)
