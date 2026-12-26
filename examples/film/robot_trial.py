"""Film the published robot GLB and the revised platform using the CAD sequence."""

import argparse
import json
import math
import subprocess
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio
from examples.film.render import configure
from examples.film.replay import view
from mccad.sequence import placement_hash, sample

SIZE = (1280, 720)
FPS = 15
STEPS = 48


def setup(root):
    plan = json.loads((root / "plan.json").read_text())
    seq = json.loads((root / "sequence.json").read_text())
    if seq["placements_sha256"] != placement_hash(plan):
        raise ValueError("timeline and CAD poses do not match")
    design = json.loads((root / "design.json").read_text())
    scene = configure(804, 3, "CPU")
    scene.render.resolution_y = 605
    scene.camera.data.clip_end = 500
    bpy.ops.import_scene.gltf(filepath=str((root / "robot.glb").resolve()))
    bpy.context.view_layer.update()
    center = (design["width_mm"] / 2, design["depth_mm"] / 2, 167)
    transform = Matrix.Translation(Vector(center) * -0.01) @ Matrix.Scale(10, 4)
    items = []
    for obj in list(scene.objects):
        if obj.type != "MESH":
            continue
        name = obj.name.split(" ", 1)[0]
        track = seq["tracks"].get(name)
        if track is None and "-x2-" in name:
            track = seq["module_tracks"][name.split("-x2-")[0]]
        if track is None:
            raise ValueError(f"missing CAD insertion track for {name}")
        matrix = transform @ obj.matrix_world
        obj.parent = None
        obj.matrix_world = matrix
        items.append((obj, matrix, track))
    expected = json.loads((root / "viewer-check.json").read_text())["occurrences"]
    if len(items) != expected:
        raise ValueError("render scene omitted exported geometry")
    return scene, seq, items, center


def render(root, out, final_only=False):
    out.mkdir(parents=True, exist_ok=True)
    scene, seq, items, center = setup(root)
    for i in range(STEPS) if not final_only else (STEPS - 1,):
        path = out / f"{i:03d}.png"
        if path.exists():
            continue
        t = i * seq["duration_s"] / (STEPS - 1)
        for obj, original, track in items:
            state = sample(track, t)
            obj.hide_render = state is None
            if state is not None:
                obj.matrix_world = Matrix.Translation(Vector(state[0]) * 0.01) @ original
        view(scene, center, -66 + 17 * math.sin(t / 34 * math.pi), 28 + 9 * t / 34, 1240)
        scene.render.filepath = str(path.resolve())
        bpy.ops.render.render(write_still=True)


def text(draw, point, value, size, color=INK, bold=False):
    draw.text(point, value, font=font(size, bold), fill=color, anchor="lm")


def image(path):
    return Image.open(path).convert("RGBA")


def compose(first, second, a, b, output):
    p = json.loads((first / "payload-check.json").read_text())
    q = json.loads((second / "payload-check.json").read_text())
    summary = json.loads((first / "decision.json").read_text())["screen"]
    viewer = json.loads((first / "viewer-check.json").read_text())
    mount_stage = (
        "WCP X2 modules" if viewer["includes_vendor_modules"] else "WCP X2 mounting patterns"
    )
    blank = studio(*SIZE)
    first_frames = [image(a / f"{n:03}.png") for n in range(STEPS)]
    new = image(b / f"{STEPS - 1:03}.png")
    stages = (
        (0.0, "Build the chassis", ("Four rails", "Machined corner plates", mount_stage)),
        (
            6.9,
            "Add the installed systems",
            ("Removable belly pan", "Battery, controls and bumpers", "Wiring plan delivered"),
        ),
        (
            14.1,
            "Seat the cargo platform",
            ("Four turned posts", "Cut and slotted deck", "4 kg reference payload"),
        ),
    )
    with subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "1280x720",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=subprocess.PIPE,
    ) as proc:
        for i in range(24 * FPS):
            t = i / FPS
            canvas = blank.copy()
            d = ImageDraw.Draw(canvas)
            text(d, (57, 43), "Outpace   /   Robot design and revision", 24, SLATE)
            if t < 18:
                frame = first_frames[min(STEPS - 1, round(t / 17.3 * (STEPS - 1)))]
                canvas.paste(frame, (12, 67), frame)
                _, label, captions = next(stage for stage in reversed(stages) if t >= stage[0])
                text(d, (816, 225), label, 30, bold=True)
                for row, caption in enumerate(captions):
                    text(d, (816, 283 + row * 39), caption, 22, SLATE)
                text(
                    d,
                    (57, 650),
                    f"{summary['evaluated']} layouts screened   /   Actual STEP-derived parts",
                    21,
                    TEAL,
                )
            else:
                for picture, x in ((first_frames[-1], 15), (new, 655)):
                    panel = picture.copy()
                    panel.thumbnail((610, 464))
                    canvas.paste(panel, (x, 134), panel)
                text(d, (56, 106), "Ask the agent for a stiffer platform", 35, bold=True)
                for proof, x, name in ((p, 70, "First design"), (q, 710, "Revised deck")):
                    thickness = json.loads(
                        (first if proof is p else second).joinpath("design.json").read_text()
                    )["payload"]["thickness_mm"]
                    text(d, (x, 579), f"{name}   /   {thickness:.2f} mm plate", 26, bold=True)
                    text(d, (x, 619), f"{proof['deck_sag_mm']:.3f} mm modeled sag", 23, TEAL)
                text(d, (56, 667), "Same project. Open both revisions in the viewer.", 20, SLATE)
            d.rectangle((56, 695, 1224, 699), fill="#bccbd2")
            d.rectangle((56, 695, 56 + round(1168 * (i + 1) / (24 * FPS)), 699), fill=TEAL)
            proc.stdin.write(canvas.tobytes())
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("could not encode robot film")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for name in ("first", "second", "frames", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    a, b = args.frames / "first", args.frames / "revision"
    render(args.first, a)
    render(args.second, b, final_only=True)
    compose(args.first, args.second, a, b, args.output)
