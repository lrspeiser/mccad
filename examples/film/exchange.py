"""Milestone videos rendered from Outpace's STEP and BREP meshes."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from .encode import INK, SLATE, TEAL, font, studio
from .render import SCALE, configure, finish
from .replay import view


def still(scene, path):
    scene.render.filepath = str(path.resolve())
    bpy.ops.render.render(write_still=True)


def motors(root, cache, report):
    scene = configure(760, 6, "CPU")
    scene.render.resolution_y = 670
    scene.camera.data.clip_end = 500
    data = json.loads((cache / "tree.json").read_text())
    rows = [p for p in data["instances"] if p["id"] in ("1.6.31.1:0", "1.7.96.13:0")]
    objects = []
    for i, (row, color) in enumerate(zip(rows, ["20a2aa", "e37d40"], strict=True)):
        key = row["ref"]
        material = "motor " + str(i)
        from .render import FINISH

        FINISH[material] = (color, 0.45, 0.26)
        with np.load(cache / (key + ".npz")) as data:
            v, f = data["v"], data["f"]
        mesh = bpy.data.meshes.new(key)
        mesh.from_pydata(((v - v.mean(axis=0)) * SCALE).tolist(), [], f.tolist())
        mesh.materials.append(finish(material))
        obj = bpy.data.objects.new(key, mesh)
        scene.collection.objects.link(obj)
        objects.append(obj)
    view(scene, (0, 0, 0), -62, 30, 228)
    for frame in range(18):
        t = frame / 17
        for i, (ob, row) in enumerate(zip(objects, rows, strict=True)):
            ob.location = Vector((-0.55 + 1.10 * i, 0, 1.1 * (1 - t)))
            source = Matrix(row["matrix"]).to_quaternion()
            ob.rotation_mode = "QUATERNION"
            ob.rotation_quaternion = source
            ob.hide_render = t < 0.06 * (i + 1)
        still(scene, root / f"motors-{frame:02d}.png")
    print(report["solids"], len(report["new_invalid_ids"]))


def assembly(root):
    scene = configure(760, 6, "CPU")
    scene.render.resolution_y = 670
    scene.camera.data.clip_end = 500
    tracks = json.loads((root / "tracks.json").read_text())
    zero = Vector((0, 0, 24))
    pools = {}
    for label, path in [("before", root / "original.glb"), ("after", root / "assembly.glb")]:
        existing = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(path.resolve()))
        rows = tracks[label]
        captured = {}
        converted = set()
        for ob in set(bpy.data.objects) - existing:
            if ob.type != "MESH":
                continue
            identifier = ob.name.split(" ", 1)[0]
            if identifier not in rows:
                raise ValueError(f"mesh missing from scan {ob.name}")
            world = Matrix(rows[identifier]["matrix"])
            world.translation = (world.translation - zero) * SCALE
            ob.parent = None
            if ob.data.name not in converted:
                converted.add(ob.data.name)
                for vert in ob.data.vertices:
                    # Convert the imported mesh back to the CAD local axes.
                    original = vert.co.copy()
                    vert.co = Vector((original.x, original.z, -original.y)) * SCALE
            ob.matrix_world = world
            captured[identifier] = (ob, world.copy())
        pools[label] = captured
    steps = json.loads((root / "edit-log.json").read_text())["effects"]
    suppressed, replaced = [set(steps[i]["removed"]) for i in (0, 2)]
    moved, swapped, added = [set(steps[i]["affected"]) for i in (1, 2, 3)]
    for k, (ob, _) in pools["after"].items():
        if k in swapped:
            from .render import FINISH

            FINISH["wide"] = ("34c5b5", 0.35, 0.26)
            ob.data = ob.data.copy()
            ob.data.materials.clear()
            ob.data.materials.append(finish("wide"))
    for i in range(48):
        phase, f = divmod(i, 8)
        t = min(1, f / 6)
        t = t * t * (3 - 2 * t)
        view(scene, (0, 0, 0), -65 + 13 * i / 47, 42, 308)
        for k, (ob, original) in pools["before"].items():
            ob.hide_render = (phase > 0 and k in suppressed) or (phase >= 3 and k in replaced)
            world = original.copy()
            if phase == 0:
                level = world.translation.z
                world.translation.z += 1.0 * (1 - t) * (0.7 + max(0, level))
                ob.hide_render = i < 1
            if phase == 1 and k in suppressed:
                ob.hide_render = t >= 1
                world.translation.z += t * 0.95
            if phase >= 2 and k in moved:
                target = pools["after"][k][1].translation
                world.translation = original.translation.lerp(target, t if phase == 2 else 1)
            ob.matrix_world = world
        for k, (ob, original) in pools["after"].items():
            introduction = 3 if k in swapped else 4 if k in added else 20
            ob.hide_render = phase < introduction
            world = original.copy()
            if phase == introduction:
                world.translation.z += (1 - t) * 0.9
            ob.matrix_world = world
        still(scene, root / f"edit-{i:02d}.png")


def compose(root, output, stem, pages, *, wrap=None, heading="Outpace    /    0.13"):
    bg = studio(1280, 720)
    with subprocess.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "1280x720",
            "-r",
            "12",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=subprocess.PIPE,
    ) as process:
        n_frames = sum(page[3] for page in pages)
        i = 0
        for page, (title, lines, frames, duration) in enumerate(pages):
            for j in range(duration):
                canvas = bg.copy()
                path = root / f"{stem}-{frames[min(j, len(frames) - 1)]:02d}.png"
                if wrap and page == len(pages) - 1:
                    path = wrap
                with Image.open(path) as image:
                    model = image.convert("RGBA")
                    model.thumbnail((732, 610), Image.Resampling.LANCZOS)
                    canvas.paste(
                        model, ((750 - model.width) // 2, (665 - model.height) // 2 + 34), model
                    )
                draw = ImageDraw.Draw(canvas)
                draw.text((40, 34), heading, fill=TEAL, font=font(22, True))
                draw.text(
                    (746, 192),
                    f"{page + 1:02d}    /    {stem.upper()}",
                    fill=TEAL,
                    font=font(18, True),
                )
                draw.text((746, 264), title, fill=INK, font=font(32, True))
                for k, line in enumerate(lines):
                    draw.text((746, 344 + k * 33), line, fill=SLATE, font=font(21))
                draw.line((40, 656, 1240, 656), fill="#a7bdc5", width=3)
                draw.line((40, 656, 40 + 1200 * i / (n_frames - 1), 656), fill=TEAL, width=4)
                draw.text(
                    (40, 673),
                    "Scene geometry from Outpace    /    Staged motion",
                    fill=SLATE,
                    font=font(17),
                )
                process.stdin.write(canvas.tobytes())
                i += 1
        process.stdin.close()
        if process.wait():
            raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--robot", type=Path)
    a = parser.parse_args()
    if a.cache:
        report = json.loads(a.report.read_text())
        motors(a.root, a.cache, report)
        facts = [
            (
                "Two motor definitions",
                ["Six rotated Kraken X44 placements", "were flagged in the old STEP report."],
                list(range(18)),
                40,
            ),
            (
                "Measure before export",
                ["The same placements also triggered", "the checker in their original poses."],
                [17],
                39,
            ),
            (
                "Match by occurrence",
                ["Verify solids, placement, bounds", "and volume inside the reopened tree."],
                [17],
                41,
            ),
            (
                "Reopen the full robot",
                [
                    f"{report['solids']:,} solids",
                    f"{len(report['new_invalid_ids'])} new local validity failures",
                    f"{len(report['new_placed_invalid'])} new validity flags in world poses",
                ],
                [17],
                46,
            ),
        ]
        compose(a.root, a.output, "motors", facts, wrap=a.robot)
    else:
        assembly(a.root)
        receipt = a.root / "roundtrip.json"
        recorded = json.loads(receipt.read_text()) if receipt.is_file() else None
        facts = [
            (
                "Import the test stand",
                ["The fixture includes two carriages", "with shared part definitions."],
                "Construction",
            ),
            (
                "Remove the guard",
                ["Suppress the shipping guard by", "its ID in the imported assembly."],
                "Suppress",
            ),
            (
                "Move the carriage",
                ["One group moves 22 mm, including", "its adapter and both locating pins."],
                "Move",
            ),
            (
                "Replace the adapter",
                ["Install the wider BREP part at", "the original adapter’s placement."],
                "Replace",
            ),
            (
                "Add a probe stop",
                ["Install a separate STEP source", "at its requested position."],
                "Insert",
            ),
            (
                "Reopen the STEP",
                [
                    "All ten solids passed validation.",
                    "The nested groups and world poses",
                    "were checked after reimport.",
                ],
                "Readback",
            ),
        ]
        if recorded:
            source = json.loads((a.root / "source-info.json").read_text())
            if not (
                hashlib.sha256((a.root / "fixture.step").read_bytes()).hexdigest()
                == source["sha256"]
                and hashlib.sha256((a.root / "assembly.step").read_bytes()).hexdigest()
                == recorded["sha256"]
                and source["source_units"] == ["in"]
                and "AP242" in recorded["file_schema"]
            ):
                raise ValueError("exchange evidence and rendered fixtures differ")
            facts[0] = (
                "Upload the inch-based STEP",
                [
                    "Check the source checksum",
                    "Normalize the geometry to mm",
                    "Preserve both carriage groups",
                ],
                "Construction",
            )
            facts[-1] = (
                "Reopen the AP242 export",
                [
                    f"{recorded['solids']} solids in the exported STEP",
                    f"{len(recorded['new_invalid_ids'])} new validity failures",
                    "Names, poses and dimensions checked",
                ],
                "Readback",
            )
        compose(
            a.root,
            a.output,
            "edit",
            [
                (title, copy, list(range(i * 8, (i + 1) * 8)), 30)
                for i, (title, copy, _) in enumerate(facts)
            ],
            heading="Outpace    /    CAD file exchange" if recorded else "Outpace    /    0.13",
        )
