"""Film the routed revision, exact board geometry and corrected connector opening."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view

CENTER = Vector((25, 18, 4))


def layout(workspace, event):
    board = json.loads(verified(workspace, event, "eda-design.json").read_text())
    image = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(image)

    def xy(raw):
        return (112 + raw[0] * 11.7, 63 + raw[1] * 11.7)

    for item in board["outline"]:
        if item["kind"] == "gr_rect":
            a, b = map(xy, item["points"])
            draw.rounded_rectangle((a, b), radius=2, fill="#1c563f", outline="#62af91", width=3)
    for trace in board["segments"]:
        draw.line((xy(trace["start"]), xy(trace["end"])), fill="#dfbc5d", width=4)
    for component in board["components"].values():
        for pad in component["pads"]:
            if pad["net"]:
                x, y = xy(pad["at_mm"])
                draw.rectangle((x - 8, y - 8, x + 8, y + 8), fill="#ffda70")
        if component["ref"] != "H1":
            draw.text(
                xy(component["at_mm"]),
                component["ref"],
                fill="white",
                font=font(18, True),
                anchor="lm",
            )
    for drill in board["drills"]:
        x, y = xy(drill["at_mm"])
        r = drill["size_mm"][0] * 11.7 / 2
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#d4e2df", outline="#72a696", width=2)
    return image


def render(workspace, event, cache, label, *, fault=False):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, "assembly.glb")))
    shift = Matrix.Translation(-CENTER * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    items = [node for node in scene.objects if node.type == "MESH"]
    for item in items:
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        role = item.name.split()[0].split(".")[0]
        style = "fault" if fault and role in {"wall", "pcb_J1"} else role
        item.data.materials.clear()
        item.data.materials.append(finish("ecad-" + style))
    view(scene, CENTER, -38, 46, 85)
    return still(scene, cache / f"{label}.png", items)


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "eda-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            f"ecad-{name}": (color, 0.27, 0.4)
            for name, color in {
                "pcb_board": "288765",
                "pcb_J1": "dcaa56",
                "pcb_R1": "c4b066",
                "tray": "597e9c",
                "wall": "597e9c",
                "peg": "86a6b0",
                "fault": "d84a36",
            }.items()
        }
    )
    issue = next(
        row for row in trace["mismatch"]["ecad"]["issues"] if row["code"] == "solid_interference"
    )
    stages = (
        (
            0,
            "Start from the PCB",
            ("Real KiCad outline and traces", "Mounting drill carried into STEP"),
            TEAL,
            layout(workspace, trace["imported"]),
        ),
        (
            4,
            "Check the original fit",
            ("50 × 35 mm board", "Connector and mount clear"),
            TEAL,
            render(workspace, trace["baseline"], cache, "baseline"),
        ),
        (
            8,
            "Move J1 by 10 mm",
            ("Two trace ends move with it", "Pin nets stay bound"),
            TEAL,
            layout(workspace, trace["moved"]),
        ),
        (
            12,
            "The wall blocks J1",
            (f"{issue['overlap_mm3']:.0f} mm³ body interference", "Plug access also blocked"),
            RED,
            render(workspace, trace["mismatch"], cache, "fault", fault=True),
        ),
        (
            17,
            "Move the opening",
            ("Rebuild the wall in native CAD", "Body, access and mount rechecked"),
            TEAL,
            render(workspace, trace["final"], cache, "fixed"),
        ),
        (
            22,
            "Export the revised board",
            ("KiCad DRC reports zero errors", "Board and assembly STEP, Gerber, drill"),
            TEAL,
            render(workspace, trace["final"], cache, "delivery"),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 27, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            index, (_, title, lines, color, visual) = next(
                (j, stage) for j, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            frame = paint(
                bg,
                "Sensor interface board",
                "KiCad copper · STEP geometry · Declared connector envelopes",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                color,
                visual,
                t / seconds,
            )
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
