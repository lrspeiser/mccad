"""Film three signed display-stand geometries and the revised laptop clearance."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, paint, pipe, still, view
from mccad.sequence import smooth

STYLES = {
    "bridge": ("Bridge", "5a371e"),
    "round": ("Round", "795438"),
    "panel": ("Panel", "986745"),
}


def checked_model(workspace, row):
    link = row["exact"]["asset"]
    manifest_file = workspace / "v2" / link["run"] / "manifest.json"
    manifest_bytes = manifest_file.read_bytes()
    if sha256(manifest_bytes).hexdigest() != link["manifest_sha256"]:
        raise ValueError("Stand model manifest changed")
    return verified(workspace, json.loads(manifest_bytes), "assembly.glb")


def model_scene(workspace, row):
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    bpy.ops.import_scene.gltf(filepath=str(checked_model(workspace, row)))
    p = row["parameters"]
    center = Vector((p["width_mm"] / 2, p["depth_mm"] / 2, p["lift_mm"] / 2))
    shift = Matrix.Translation(-center * SCALE) @ Matrix.Scale(10, 4)
    label, color = STYLES[row["architecture"]]
    FINISH[label] = (color, 0.1, 0.42)
    bpy.context.view_layer.update()
    items = {}
    for item in scene.objects:
        if item.type != "MESH":
            continue
        placement = item.matrix_world.copy()
        item.parent = None
        item.matrix_world = shift @ placement
        item.data.materials.clear()
        item.data.materials.append(finish(label))
        items[item.name.split()[0]] = item
    if set(items) != {"deck", "left", "right"}:
        raise ValueError(f"Unexpected mesh occurrences: {list(items)}")
    view(scene, center, -66, 27, 870)
    return scene, items


def choices(workspace, run, cache):
    by_style = {row["architecture"]: row for row in run["rows"].values()}
    visual = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(visual)
    for i, (style, (label, _)) in enumerate(STYLES.items()):
        row = by_style[style]
        scene, items = model_scene(workspace, row)
        image = still(scene, cache / f"{style}.png", list(items.values()))
        image.thumbnail((267, 260), Image.Resampling.LANCZOS)
        x = 10 + i * 267
        visual.alpha_composite(image, (x, 134))
        draw.text((x + 132, 325), label, fill=INK, font=font(25, True), anchor="mt")
        draw.text(
            (x + 132, 361),
            f"{row['objectives']['mass_g'] / 1000:.2f} kg",
            fill=SLATE,
            font=font(21),
            anchor="mt",
        )
    return visual


def scatter(workspace, run):
    values = [
        json.loads(line)
        for line in verified(workspace, run["result"], "study-candidates.jsonl")
        .read_text()
        .splitlines()
    ]
    eligible = [row for row in values if not row["failed"]]
    front = set(run["frontier"])
    visual = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(visual)
    left, bottom, right, top = 110, 405, 750, 74
    pairs = [
        (r["objectives"]["mass_g"] / 1000, r["objectives"]["predicted_sag_mm"]) for r in eligible
    ]
    draw.line((left, top, left, bottom, right, bottom), fill=SLATE, width=2)
    low_x, high_x = min(p[0] for p in pairs), max(p[0] for p in pairs)
    low_y, high_y = min(p[1] for p in pairs), max(p[1] for p in pairs)
    for row, (mass, sag) in zip(eligible, pairs, strict=True):
        x = left + 10 + (right - left - 20) * (mass - low_x) / (high_x - low_x)
        y = bottom - 10 - (bottom - top - 20) * (sag - low_y) / (high_y - low_y)
        radius = 5 if row["id"] in front else 2
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=TEAL if radius == 5 else "#9db3bd",
        )
    for x, y, label in (
        (left, top - 33, "Predicted sag (mm)"),
        (left, bottom + 17, f"{low_x:.2f}"),
        (right - 75, bottom + 17, f"{high_x:.2f}"),
        (left + 245, bottom + 43, "Mass (kg)"),
        (left - 60, top + 2, f"{high_y:.2f}"),
        (left - 60, bottom - 18, f"{low_y:.2f}"),
    ):
        draw.text((x, y), label, font=font(18), fill=SLATE)
    return visual


def assemble(workspace, row, cache):
    scene, items = model_scene(workspace, row)
    original = {name: item.location.copy() for name, item in items.items()}
    offsets = {"deck": (0, 0, 90), "left": (-55, 0, -15), "right": (55, 0, -15)}
    frames = []
    for i in range(24):
        for name, item in items.items():
            item.location = original[name] + Vector(offsets[name]) * (SCALE * (1 - smooth(i / 23)))
        frames.append(still(scene, cache / f"assemble-{i:02d}.png", list(items.values())))
    return frames


def movie(workspace, output):
    evidence = json.loads((workspace / "pareto-evidence.json").read_text())
    metal, revised, repair = (evidence[key] for key in ("metal", "revised", "clearance_repair"))
    first = metal["rows"][metal["summary"]["chosen"]]
    improved = revised["rows"][revised["summary"]["chosen"]]
    cache = workspace / "pareto-stills"
    cache.mkdir(exist_ok=True)
    plotted = scatter(workspace, metal)
    compared = choices(workspace, metal, cache)
    scene, items = model_scene(workspace, first)
    old = still(scene, cache / "initial.png", list(items.values()))
    animated = assemble(workspace, improved, cache)

    stages = (
        (
            0,
            "Start from a brief",
            ("Lift the display above a laptop", "Require 15 mm loaded clearance"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            4,
            "Screen the alternatives",
            (
                f"{metal['summary']['unique']:,} unique designs",
                f"{metal['summary']['eligible']:,} meet the limits",
            ),
            TEAL,
            plotted,
        ),
        (
            8,
            "Same result on Metal",
            ("CPU and Metal select the same", "frontier and three finalists"),
            TEAL,
            plotted,
        ),
        (
            12,
            "Build three exact options",
            ("Bridge, round, and panel ends", "All three reopen as valid STEP"),
            TEAL,
            compared,
        ),
        (
            17,
            "The laptop gets taller",
            (
                f"{repair['laptop_raise_mm']:.0f} mm higher than before",
                f"Old stand leaves {repair['old_loaded_gap_mm']:.2f} mm clearance",
            ),
            RED,
            old,
        ),
        (
            22,
            "Assemble the revision",
            (
                f"Lift {repair['old_lift_mm']:.0f} → {repair['new_lift_mm']:.0f} mm",
                "Exploded view of exact CAD",
            ),
            TEAL,
            animated[0],
        ),
        (
            27,
            "The revised stand fits",
            (
                f"{repair['new_loaded_gap_mm']:.2f} mm loaded clearance",
                "STEP, editable geometry, cut list",
            ),
            TEAL,
            animated[-1],
        ),
    )
    bg, seconds, fps = studio(1280, 720), 32, 15
    with pipe(output, fps) as encoder:
        for i in range(seconds * fps):
            t = i / fps
            number, (start, title, lines, color, visual) = next(
                (j, stage)
                for j, stage in reversed(tuple(enumerate(stages, start=1)))
                if t >= stage[0]
            )
            if start == 22:
                visual = animated[min(len(animated) - 1, round((t - start) * 6))]
            page = paint(
                bg,
                "Display stand study",
                "CPU and Metal screening · Signed solids and STEP checks",
                f"{number} / {len(stages)}",
                title,
                lines,
                color,
                visual,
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
