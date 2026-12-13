"""Show the actual cable shape and why two routing options were rejected."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view

CENTER = Vector((51, 16, 4))


def render(workspace, event, cache, label, *, file="assembly.glb", highlight=()):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(verified(workspace, event, file)))
    shift = Matrix.Translation(-CENTER * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    items = [node for node in scene.objects if node.type == "MESH"]
    for item in items:
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        name = item.name.split()[0].split(".")[0]
        style = "fault" if name in highlight else name
        item.data.materials.clear()
        item.data.materials.append(finish("harness-" + style))
    view(scene, CENTER, -105, 54, 130)
    return still(scene, cache / f"{label}.png", items)


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "harness-stills"
    cache.mkdir(exist_ok=True)
    roles = {
        "pcb_board": "288765",
        "pcb_J1": "dcaa56",
        "pcb_R1": "c4b066",
        "tray": "64819b",
        "wall": "537198",
        "peg": "86a6b0",
        "guard": "737b85",
        "harness_plug": "dcaa56",
        "harness_cable": "19868c",
        "fault": "df5f47",
    }
    FINISH.update({f"harness-{name}": (color, 0.27, 0.4) for name, color in roles.items()})
    direct, tight, clear = trace["route"]["harness"]["candidates"]
    dc = trace["simulation"]["simulation"]
    stages = (
        (
            0,
            "Start with the checked board",
            ("Connector and opening line up", "Add the guard and test the cable"),
            TEAL,
            render(workspace, trace["fit"], cache, "fit"),
        ),
        (
            4,
            "The direct cable hits",
            (
                f"{direct['issues'][0]['overlap_mm3']:.1f} mm³ overlap with guard",
                "The connector stays in place",
            ),
            RED,
            render(
                workspace, trace["blocked"], cache, "direct", highlight=("harness_cable", "guard")
            ),
        ),
        (
            9,
            "Try a tight detour",
            ("The cable clears the guard", "R2 bends fail the R4 requirement"),
            RED,
            render(
                workspace,
                trace["route"],
                cache,
                "tight",
                file=tight["viewer_file"],
                highlight=("harness_cable",),
            ),
        ),
        (
            14,
            "Give the bends room",
            (
                f"R4 bends · {clear['nearest_clearance_mm']:.1f} mm closest gap",
                f"{clear['length_mm']:.1f} mm routed centerline",
            ),
            TEAL,
            render(workspace, trace["route"], cache, "clear"),
        ),
        (
            19,
            "Check the cut list",
            ("Two wires mapped pin to pin", "Signed cable and assembly STEP"),
            TEAL,
            render(workspace, trace["route"], cache, "cuts"),
        ),
        (
            23,
            "Check the DC drop",
            (
                f"{dc['source_voltage_v']:.0f} V source · {dc['load_ohm']:.0f} Ω load",
                f"{dc['wire_drop_v'] * 1000:.1f} mV · ngspice verified",
            ),
            TEAL,
            render(workspace, trace["route"], cache, "verified"),
        ),
    )
    bg, seconds, fps = studio(1280, 720), 28, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            index, (_, title, lines, color, visual) = next(
                (j, stage) for j, stage in reversed(tuple(enumerate(stages))) if t >= stage[0]
            )
            frame = paint(
                bg,
                "Sensor harness",
                "Pinned KiCad board · Exact swept cable · Passive DC model",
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
