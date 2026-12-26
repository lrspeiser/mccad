"""Technical film of actual solid intermediates, a controlled mismatch and STEP readback."""

import argparse
import json
import math
import subprocess
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio
from examples.film.render import FINISH, SCALE, configure, finish, mesh_from_stl
from mccad.sequence import smooth

RED = "#bb3c2e"
W, H = 820, 530


def view(scene, center, az, el, width):
    a, e = math.radians(az), math.radians(el)
    eye = Vector((math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)))
    q = (-eye).to_track_quat("-Z", "Y")
    scene.camera.location = eye * 9
    scene.camera.rotation_euler = q.to_euler()
    scene.camera.data.ortho_scale = width * SCALE

    def project(p):
        x, y, _ = q.inverted() @ (Vector(p) - Vector(center))
        return (W / 2 + x * W / width, H / 2 - y * W / width)

    return project


def obj(scene, path, name, style, center, pose=None):
    mesh = mesh_from_stl(path.read_bytes(), name)
    mesh.materials.append(finish(style))
    item = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(item)
    item.location = (Vector(pose["origin"] if pose else [0, 0, 0]) - Vector(center)) * SCALE
    if pose:
        item.rotation_mode = "QUATERNION"
        item.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion()
    return item


def still(scene, path, items):
    for it in scene.objects:
        if it.type == "MESH":
            it.hide_render = it not in items
    scene.render.filepath = str(path.resolve())
    bpy.ops.render.render(write_still=True)
    return Image.open(path).convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)


def draw_edges(shape, project):
    image = Image.new("RGBA", (2 * W, 2 * H))
    draw = ImageDraw.Draw(image)
    for edge in shape:
        draw.line([(round(x * 2), round(y * 2)) for x, y in map(project, edge)], fill=TEAL, width=4)
    return image.resize((W, H), Image.Resampling.LANCZOS)


def render(root, device):
    scene = configure(W * 2, 12, device)
    scene.render.resolution_y = H * 2
    FINISH.update({"fault": ("e3281e", 0.03, 0.45), "fit": ("009187", 0.07, 0.35)})
    center = (48, 32, 17)
    project = view(scene, center, -64, 32, 153)
    edge = json.loads((root / "edges.json").read_text())
    plan = json.loads((root / "plan.json").read_text())

    def group(keys, center):
        out = []
        for k in keys:
            style = "case_base"
            if k.startswith("unit_"):
                style = plan["model"]["occurrences"][k.replace("unit_", "unit_1_")]["part"]
            elif k in ("fixed", "stale"):
                style = "plate"
            elif k in ("shank", "clash"):
                style = "fit" if k == "shank" else "fault"
            out.append(obj(scene, root / f"{k}.stl", k, style, center))
        return out

    for k in ("blank", "tray", "open_port", "join_3", "join_7", "foot_3_body"):
        still(scene, root / f"{k}.png", group([k], center))
        if k in edge:
            draw_edges(edge[k], project).save(root / f"{k}-wire.png")
    board = group(["unit_base", "unit_pcb", "unit_r1", "unit_r2", "unit_j1"], center)
    view(scene, center, -71, 51, 160)
    for i in range(31):
        for item in board[1:]:
            item.location.z = (-17 + 55 * (1 - smooth(i / 30))) * SCALE
        still(scene, root / f"board-{i}.png", board)
    complete = board + group(
        ["unit_lid", *(f"unit_{kind}_screw_{i}" for kind in ("board", "lid") for i in range(4))],
        center,
    )
    view(scene, (53, 3, 12), -90, 4, 41)
    still(scene, root / "port.png", complete)
    view(scene, center, -65, 31, 153)
    still(scene, root / "unit.png", complete)
    view(scene, (0, 0, 0), -90, 89.99, 21)
    for key, bolt in [("stale", "clash"), ("fixed", "shank")]:
        parts = group([key, bolt], (0, 0, 0))
        parts[1].location.z = 0.002
        still(scene, root / f"{key}.png", parts)
    center = (54, 156, 17)
    view(scene, center, -9, 38, 376)
    items = [
        obj(
            scene,
            root / ("part-" + occ["part"] + ".stl"),
            name,
            occ["part"],
            center,
            plan["placements"][name],
        )
        for name, occ in plan["model"]["occurrences"].items()
    ]
    still(scene, root / "all.png", items)


def paint(bg, title, sub, section, tag, lines, color, visual, progress):
    page = bg.copy()
    page.paste(visual, (18, 90), visual)
    d = ImageDraw.Draw(page)

    def text(x, y, s, size, fill=INK, bold=False):
        d.text((x, y), s, font=font(size, bold), fill=fill, anchor="lm")

    text(45, 48, "Outpace", 30, INK, True)
    text(190, 50, title, 23, SLATE)
    d.line((45, 87, 1235, 87), fill="#b8cbd3", width=2)
    text(852, 162, section, 17, color, True)
    text(851, 232, tag, 32, INK, True)
    for i, line in enumerate(lines):
        text(853, 304 + 38 * i, line, 21, SLATE)
    d.line((45, 620, 1235, 620), fill="#b8cbd3", width=2)
    text(45, 661, sub, 23, INK, True)
    d.rectangle((45, 695, 1235, 698), fill="#b3c7d1")
    d.rectangle((45, 695, 45 + 1190 * progress, 698), fill=color)
    return page


def pipe(output, fps):
    return subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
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
            str(fps),
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=subprocess.PIPE,
    )


def movie(root, output):
    data = json.loads((root / "evidence.json").read_text())
    fault = data["diagnostic"]
    approved = data["corrected"]
    a, b = data["history"]["designs"]
    row = fault["joints"][0]
    timeline = [
        (
            1.7,
            "blank-wire",
            "EDGE VIEW",
            "Tray blank",
            ["96 × 64 × 34 mm", "These are edges of a solid.", "Outpace starts with a box."],
            "The lines come from the CAD boundary representation.",
        ),
        (
            1.3,
            "blank",
            "SOLID",
            "Shape the shell",
            ["The same box, shaded.", "Next, cut an inner pocket."],
            "The geometry is generated by code.",
        ),
        (
            1.6,
            "tray",
            "CUT",
            "Hollow the tray",
            ["A 93 × 61 mm pocket leaves", "1.5 mm walls and floor."],
            "case_blank  −  case_pocket",
        ),
        (
            1.5,
            "open_port",
            "CUT",
            "Open the port",
            ["The front notch is 13 mm wide.", "The connector is 12 mm wide."],
            "case_tray  −  case_notch",
        ),
        (
            1.1,
            "join_3",
            "FUSE",
            "Board supports",
            ["Four short, drilled posts", "support the circuit board."],
            "Each post is a cylinder with a through bore.",
        ),
        (
            1.1,
            "join_7",
            "FUSE",
            "Lid supports",
            ["Four taller posts reach", "the underside of the lid."],
            "The lid and board use separate hole patterns.",
        ),
        (
            1.7,
            "foot_3_body",
            "FUSE",
            "Mounting feet",
            ["Four tabs with 4.5 mm holes", "connect each tray to the plate."],
            "The hole centres drive the plate design.",
        ),
        (
            2.2,
            "board-30",
            "FIT CHECK",
            "Board insertion",
            [
                "The populated board clears",
                "the tray on a vertical path.",
                f"{approved['verified_vertical_drops']} of 2 insertion checks passed.",
            ],
            "PCB and connector positions come from the reimported STEP.",
        ),
        (
            2.3,
            "port",
            "FIT CHECK",
            "Connector gap",
            [
                f"{approved['connector_to_base_mm']:.2f} mm to the housing",
                f"{approved['connector_to_lid_mm']:.2f} mm to the lid",
                "Nominal geometry only.",
            ],
            "The orange part is a simplified connector envelope.",
        ),
        (
            3.4,
            "unit",
            "ORIGINAL DESIGN CHANGE",
            "Cooling margin",
            [
                f"92 × 52 mm     {a['predicted_c']:.2f} °C",
                f"96 × 64 mm     {b['predicted_c']:.2f} °C",
                "The 48 °C target required",
                "a larger enclosure.",
                "Its mounting holes moved.",
            ],
            "The original solve regenerated the plate automatically.",
        ),
        (
            3.6,
            "stale",
            "DELIBERATE FAULT TEST",
            "Old plate fails",
            [
                "One joint in cross section.",
                "White is the old hole.",
                "Red is bolt inside metal.",
                f"Axis miss     {row['miss_mm']:.2f} mm",
                f"{len(fault['joints'])} bolts interfered.",
            ],
            "This test pairs the new enclosure with the earlier plate.",
        ),
        (
            3.4,
            "fixed",
            "CORRECTED PLATE",
            "Bolt fits",
            [
                "The hole follows the foot.",
                "Teal is the bolt.",
                f"Radial gap     {approved['bolt_to_plate_radial_mm']:.2f} mm",
                "No metal overlap at any",
                "of the eight mounting bolts.",
            ],
            "Hole centre moved from (69, 25) to (75, 23) mm.",
        ),
        (
            3.1,
            "all",
            "STEP READBACK",
            "Complete model",
            [
                f"{sum(data['operations'].values())} CAD operations",
                f"{len(data['parts'])} distinct part definitions",
                f"{approved['step_solids']} solid instances",
                "0 solid interferences",
                "0 blocked access probes",
            ],
            "This checks the modeled fit. Physical testing remains open.",
        ),
    ]
    fps = 24
    total = sum(round(row[0] * fps) for row in timeline)
    bg = studio(1280, 720)

    def load(name):
        return (
            Image.open(root / f"{name}.png")
            .convert("RGBA")
            .resize((W, H), Image.Resampling.LANCZOS)
        )

    prev = Image.new("RGBA", (W, H))
    k = 0
    with pipe(output, fps) as process:
        for index, (duration, key, section, label, lines, caption) in enumerate(timeline):
            target = load(key)
            n = round(duration * fps)
            for i in range(n):
                pic = load(f"board-{min(i, 30)}") if key == "board-30" else target
                if i < 8:
                    pic = Image.blend(prev, pic, smooth(i / 8))
                frame = paint(
                    bg,
                    "Laboratory instrument    /    CAD replay",
                    caption,
                    f"{index + 1:02}    {section}",
                    label,
                    lines,
                    RED if key == "stale" else TEAL,
                    pic,
                    (k + 1) / total,
                )
                process.stdin.write(frame.tobytes())
                k += 1
            prev = target
        process.stdin.close()
        if process.wait():
            raise RuntimeError("video encode failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--device", default="CPU")
    p.add_argument("--encode-only", action="store_true")
    args = p.parse_args()
    if not args.encode_only:
        render(args.root, args.device)
    movie(args.root, args.output)
