"""Render the five checked mechanical assemblies and the failed fixture preview."""

import argparse
import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view


def model(path, count, cache, name, *, clash=False):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(path.resolve()))
    bpy.context.view_layer.update()
    meshes = [item for item in scene.objects if item.type == "MESH"]
    if len(meshes) != count:
        raise ValueError(f"Expected {count} placed meshes in {name}, found {len(meshes)}")
    corners = [mesh.matrix_world @ Vector(point) for mesh in meshes for point in mesh.bound_box]
    low = Vector([min(point[i] for point in corners) for i in range(3)])
    high = Vector([max(point[i] for point in corners) for i in range(3)])
    scale = 5.4 / (high - low).length
    normalize = Matrix.Scale(scale, 4) @ Matrix.Translation(-(low + high) / 2)
    palette = [finish("suite-blue"), finish("suite-teal"), finish("suite-bronze")]
    highlight = finish("suite-fault")
    for index, obj in enumerate(meshes):
        matrix = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = normalize @ matrix
        obj.data = obj.data.copy()
        obj.data.materials.clear()
        identity = obj.name.split()[0].split(".")[0]
        obj.data.materials.append(
            highlight if clash and identity in {"guide", "seat"} else palette[index % len(palette)]
        )
    view(scene, Vector((0, 0, 0)), -58, 48, 830)
    return still(scene, cache / f"{name}.png", meshes)


def movie(out, output):
    cases = {row["project"]: row for row in json.loads((out / "replay.json").read_text())}
    checks = json.loads((out / "readback.json").read_text())["cases"]
    typed = json.loads((out / "typed-replay.json").read_text())
    cache = output.parent / "mechanical-gate-stills"
    cache.mkdir(parents=True, exist_ok=True)
    FINISH.update(
        {
            "suite-blue": ("5589a9", 0.40, 0.30),
            "suite-teal": ("409080", 0.31, 0.32),
            "suite-bronze": ("c99155", 0.28, 0.33),
            "suite-fault": ("d95141", 0.28, 0.27),
        }
    )

    def image(project, stage="final"):
        name = f"{project}-{stage}"
        case = cases[project][stage]
        filename = "robot.glb" if project == "frc-cargo" else "assembly.glb"
        if filename not in case["sha256"]:
            viewer = out / project / "review.json"
            case = json.loads(viewer.read_text())["viewer"]
            if case["revision"] != cases[project][stage]["revision"]:
                raise ValueError("The viewer model must identify the displayed revision")
        path = verified(out / project / "author", case, filename)
        count = checks[project]["assembly"]["solids"]
        return model(path, count, cache, name, clash=stage == "clash")

    stages = (
        (
            0,
            "Start from empty projects",
            ("Enclosure, mounts, fixture and robot", "Build exact solids through MCP"),
            Image.new("RGBA", (W, H)),
            TEAL,
        ),
        (
            4,
            "Check the enclosure",
            ("Revise the board and port layout", "Reopen the exact assembly"),
            image("instrument-enclosure"),
            TEAL,
        ),
        (
            8,
            "Raise the display",
            ("Compare round and panel sides", "Rebuild each for a taller laptop"),
            image("round-display-mount"),
            TEAL,
        ),
        (
            12,
            "Catch the guide collision",
            ("The guide intersects the seat", "Outpace blocks acceptance"),
            image("probe-fixture", "clash"),
            RED,
        ),
        (
            16,
            "Repair the fixture",
            ("Resize the guide", "Regenerate the checked shop drawing"),
            image("probe-fixture"),
            TEAL,
        ),
        (
            21,
            "Resize the swerve base",
            (f"{len(typed['operations'])} edits in one preview", "Keep the full assembly coherent"),
            image("frc-cargo"),
            TEAL,
        ),
        (
            26,
            "Reopen the STEP exports",
            (
                f"{len(checks)} assemblies pass the CAD readback",
                f"{sum(len(row['part_definitions']) for row in checks.values())} part-definition files reopen",
                "Restore all five editable projects",
            ),
            image("panel-display-mount"),
            TEAL,
        ),
    )
    background, seconds, fps = studio(1280, 720), 31, 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            time = frame / fps
            index, (_, title, lines, visual, accent) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if time >= stage[0]
            )
            page = paint(
                background,
                "Mechanical CAD qualification",
                "Model-backed CAD and export checks",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                accent,
                visual,
                time / seconds,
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
