"""Assembly milestone using rendered STEP shapes and the actual MuJoCo replay trace."""

import argparse
import json
import subprocess
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from PIL import Image, ImageDraw

from .encode import INK, SLATE, TEAL, font, studio
from .render import FINISH, SCALE, configure, finish
from .replay import view


def stages(root):
    scene = configure(800, 7, "CPU")
    scene.render.resolution_y = 586
    scene.camera.data.clip_end = 500
    FINISH.update(
        {
            "plate": ("267d8b", 0.6, 0.24),
            "retained": ("bbc6cb", 0.15, 0.25),
            "mechanical": ("c3cad0", 0.64, 0.26),
            "belt": ("243647", 0.18, 0.57),
            "guard": ("80a4b1", 0.34, 0.32),
            "guide": ("ecaa4f", 0.24, 0.3),
        }
    )
    objects = []
    center = np.array([-44, -49, 145])
    for part in sorted(root.glob("*.npz")):
        name = part.stem
        with np.load(part) as mesh_file:
            points = (mesh_file["vertices"] - center) * SCALE
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata(points.tolist(), [], mesh_file["faces"].tolist())
        obj = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(obj)
        if name == "original-ramp":
            phase, color = 0, "retained"
        elif any(token in name for token in ["plate", "flange", "hanger"]):
            phase, color = 1, "plate"
        elif name == "return-guard":
            phase, color = 3, "guard"
        elif name == "support-guide":
            phase, color = 3, "guide"
        elif name == "belt-envelope":
            phase, color = 3, "belt"
        elif name == "motor-envelope":
            phase, color = 2, "plate"
        else:
            phase, color = 2, "mechanical"
        mesh.materials.append(finish(color))
        objects.append((obj, phase))
    for frame in range(36):
        page = frame // 9
        t = min(1, (frame % 9) / 7)
        ease = t * t * (3 - 2 * t)
        for obj, phase in objects:
            obj.hide_render = page < phase or frame == 0
            obj.location = Vector((0, 0, 0.64 * (1 - ease) if page == phase else 0))
        view(scene, (0, 0, 0), -64 - 20 * frame / 35, 32, 570)
        path = root / f"{frame:03d}.png"
        if not path.exists():
            scene.render.filepath = str(path.resolve())
            bpy.ops.render.render(write_still=True)


def tray(draw, state, trace):
    x1, y1, width, height = 66, 253, 650, 210
    left, right = -0.38, 0.38

    def px(value):
        return x1 + width * (value - left) / (right - left)

    def py(value):
        return y1 + height * (0.118 - value) / 0.236

    draw.rounded_rectangle(
        (px(-0.297), py(0.085), px(0.096), py(-0.085)),
        radius=14,
        fill="#b5d4d4",
        outline=TEAL,
        width=4,
    )
    draw.line((px(0.096), py(0.085), px(0.096), py(-0.085)), fill=TEAL, width=5)
    gate = state["gate_lift_m"]
    if gate < 0.155:
        draw.line((px(0.0245), py(0.084), px(0.0245), py(-0.084)), fill="#af573b", width=9)
    for i, (x, y, z) in enumerate(state["centers_m"]):
        r = 0.075057
        draw.ellipse(
            (px(y - r), py(x + r), px(y + r), py(x - r)),
            fill=["#edab45", "#e4c15d"][i],
            outline="#926320",
            width=2,
        )
    draw.text(
        (72, 526),
        f"MuJoCo replay    {state['time_s']:0.2f} s    ·    seed {trace['trial']['seed']}",
        font=font(19),
        fill=SLATE,
    )


def compose(root, output, report, trace):
    bg = studio(1280, 720)
    captions = [
        (
            "Keep the original ramp",
            ["Retained Team 971 geometry sets", "the fit envelope for the cassette."],
        ),
        (
            "Seat the mounting plates",
            ["Shorten the plate ends to clear", "the existing ramp print."],
        ),
        (
            "Install the drive hardware",
            ["The bearings and collars are", "represented by supplier envelopes."],
        ),
        (
            "Add the belt and guide",
            [
                f"{report['solid_parts']} solids reopened in STEP.",
                "The guide supports the ball",
                "after active belt contact ends.",
            ],
        ),
        (
            "Replay tray discharge",
            [
                "The simulated gate opens and",
                "both balls begin their descent.",
                "This replay uses rigid spheres.",
            ],
        ),
        (
            "Check both time steps",
            [
                "The finer simulation checks timing",
                "and retention under the same inputs.",
                "Physical transfer remains unmeasured.",
            ],
        ),
    ]
    count = 252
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
            "12",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=subprocess.PIPE,
    ) as pipe:
        for frame in range(count):
            page = min(frame // 42, 5)
            layer = bg.copy()
            if page < 4:
                key = page * 9 + min(frame % 42, 8)
                with Image.open(root / f"{key:03d}.png") as asset:
                    asset = asset.convert("RGBA").resize((752, 551), Image.Resampling.LANCZOS)
                    layer.paste(asset, (0, 102), asset)
            draw = ImageDraw.Draw(layer)
            if page >= 4:
                time_fraction = min(1, (frame - 168) / 63)
                idx = round(time_fraction * (len(trace["frames"]) - 1))
                tray(draw, trace["frames"][idx], trace)
            draw.text((49, 36), "Outpace  /  MIXTAPE", font=font(22, True), fill=TEAL)
            draw.text((748, 43), "MECHANICAL QUALIFICATION", font=font(18, True), fill=SLATE)
            title, lines = captions[page]
            draw.text((748, 250), title, font=font(32, True), fill=INK)
            for j, line in enumerate(lines):
                draw.text((748, 338 + 36 * j), line, font=font(22), fill=SLATE)
            draw.rectangle((49, 655, 1233, 659), fill="#bacbd1")
            draw.rectangle((49, 655, 49 + 1184 * frame / (count - 1), 659), fill=TEAL)
            draw.text(
                (49, 679),
                "Actual STEP geometry and simulated ball positions",
                font=font(16),
                fill=SLATE,
            )
            pipe.stdin.write(layer.tobytes())
        pipe.stdin.close()
        if pipe.wait():
            raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("report", type=Path)
    cli.add_argument("trace", type=Path)
    args = cli.parse_args()
    stages(args.root)
    compose(
        args.root,
        args.output,
        json.loads(args.report.read_text()),
        json.loads(args.trace.read_text()),
    )
