"""Film the signed stock, collision, repaired toolpath and posted CAM fixture."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import ImageDraw

from examples.film.encode import TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view


def scene_view(workspace, event, cache, stage, *, paths=None, collision=None, stock_only=False):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    glb = verified(workspace, event, "assembly.glb")
    bpy.ops.import_scene.gltf(filepath=str(glb.resolve()))
    center = Vector((40, 25, -4))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    bpy.context.view_layer.update()
    models = []
    for obj in (item for item in scene.objects if item.type == "MESH"):
        name = obj.name.split()[0]
        if stock_only and not name.startswith("stock"):
            continue
        matrix = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = shift @ matrix
        if name.startswith("fixture_shipping_stop"):
            obj.data = obj.data.copy()
            obj.data.materials.clear()
            obj.data.materials.append(finish("cam-stop"))
        models.append(obj)
    project = view(scene, center, -111, 54, 118)
    frame = still(scene, cache / f"{stage}.png", models)
    pen = ImageDraw.Draw(frame)
    for move in paths or []:
        if move["mode"] == "rapid" and move["index"] != collision:
            continue
        start, end = (project(move[key]) for key in ("from_mm", "to_mm"))
        color = RED if move["index"] == collision else "#176271"
        pen.line((start, end), fill=color, width=4 if collision else 2)
        if move["index"] == collision:
            x, y = end
            pen.ellipse((x - 6, y - 6, x + 6, y + 6), fill=color, outline="#ffffff")
            pen.text((x + 10, y - 20), f"Move {collision}", font=font(22, True), fill=color)
    return frame


def movie(workspace, output):
    trace = json.loads((workspace / "cam-evidence.json").read_text())
    bad = trace["blocked"]
    good = trace["passed"]
    report = good["report"]
    failure = next(
        row for row in bad["report"]["issues"] if row["code"] == "TOOL_FIXTURE_COLLISION"
    )
    bad_path = json.loads(verified(workspace, bad, "cam-path.json").read_text())["moves"]
    path = json.loads(verified(workspace, good, "cam-path.json").read_text())["moves"]
    if report["simulated_moves"] != len(path) or report["status"] != "passed":
        raise ValueError("The film requires a completed exact stock simulation")
    if not trace.get("independent_readback"):
        raise ValueError("The film requires the independent STEP cross-check")
    cache = output.parent / "cam-stills"
    cache.mkdir(exist_ok=True)
    FINISH["cam-stop"] = ("c4623d", 0.35, 0.4)
    finished = scene_view(workspace, good, cache, "finished")
    stages = (
        (
            0,
            "STOCK",
            "Start with a solid blank",
            ("80 × 50 × 10 mm", "6 mm flat-end cutter"),
            TEAL,
            scene_view(workspace, trace["good_setup"], cache, "blank", stock_only=True),
        ),
        (
            4,
            "COLLISION",
            "The cutter hits a stop",
            ("Recess plunge blocked", "The simulation withholds posting"),
            RED,
            scene_view(
                workspace,
                bad,
                cache,
                "blocked",
                paths=[bad_path[failure["move"] - 1]],
                collision=failure["move"],
            ),
        ),
        (
            9,
            "TOOLPATH",
            "Remove the stop",
            (f"{len(path)} simulated moves", "Machine limits and jaws clear"),
            TEAL,
            scene_view(workspace, good, cache, "path", paths=path),
        ),
        (
            14,
            "READBACK",
            "Verify the simulated part",
            (
                f"{report['removed_nominal_mm3']:,.1f} mm³ removed",
                "Gmsh matches the target STEP volume",
            ),
            TEAL,
            finished,
        ),
        (
            19,
            "REVIEW",
            "Sign the LinuxCNC post",
            ("One exact program hash", "Reviewer scoped to project and mill"),
            TEAL,
            finished,
        ),
    )
    background, seconds, fps = studio(1280, 720), 23, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            t = frame / fps
            _, label, title, lines, color, image = next(
                item for item in reversed(stages) if t >= item[0]
            )
            page = paint(
                background,
                "Optical fixture CAM",
                "Exact STEP target · Simulated stock · Reviewed post",
                label,
                title,
                lines,
                color,
                image,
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
