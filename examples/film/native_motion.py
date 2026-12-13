"""Replay checked sensor-guard motion with the actual signed meshes and native poses."""

import argparse
import json
from pathlib import Path

import bpy  # noqa: F401  # Blender initializes its mathutils module.
from mathutils import Matrix, Vector
from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import RED, H, W, obj, paint, pipe, still, view


def render(workspace, event, cache, key):
    model = json.loads(verified(workspace, event, "plan.json").read_text())["model"]
    frames = json.loads(verified(workspace, event, "motion-frames.json").read_text())["frames"]
    report = json.loads(verified(workspace, event, "motion.json").read_text())
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    center = (27, 24, 6)
    view(scene, center, -73, 52, 100)
    items = {
        name: obj(
            scene,
            verified(workspace, event, f"part-{occ['part']}.stl"),
            name,
            "guard-" + name,
            center,
        )
        for name, occ in model["occurrences"].items()
    }
    for item in items.values():
        item.rotation_mode = "QUATERNION"
    results = []
    for index, frame in enumerate(frames):
        at = frame["at_s"]
        witness = report["witness"]
        for name, shape in items.items():
            pose = frame["poses"][name]
            shape.location = (Vector(pose["origin"]) - Vector(center)) * SCALE
            shape.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion()
            clash = witness and at == witness["at_s"] and name in witness["occurrences"]
            shape.data.materials[0] = finish("motion-fault" if clash else "guard-" + name)
        results.append(still(scene, cache / f"{key}-{index:02d}.png", list(items.values())))
        if key == "blocked" and index == 0:
            still(scene, cache / "base.png", [items["base"]])
    return frames, results, report


def movie(workspace, output):
    trace = json.loads((workspace / "trace.json").read_text())
    cache = output.parent / "motion-stills"
    cache.mkdir(exist_ok=True)
    FINISH.update(
        {
            "guard-base": ("697d91", 0.38, 0.3),
            "guard-arm": ("247a9e", 0.31, 0.28),
            "guard-head": ("2b957a", 0.22, 0.34),
            "guard-stop": ("cd8b47", 0.27, 0.36),
            "motion-fault": ("de4638", 0.2, 0.32),
        }
    )
    old_frames, old, old_report = render(workspace, trace["blocked"], cache, "blocked")
    _, new, new_report = render(workspace, trace["clear"], cache, "clear")
    hits_at = old_report["witness"]["at_s"]
    hit = next(i for i, frame in enumerate(old_frames) if frame["at_s"] == hits_at)
    overlap = old_report["witness"]["common_volume_mm3"]
    lower = new_report["certified_lower_gap_mm"]
    queries = new_report["query_count"]
    blank = Image.new("RGBA", (W, H))
    base = Image.open(cache / "base.png").convert("RGBA")
    bg, duration, fps = studio(1280, 720), 22, 15

    def slide(t):
        if t < 3:
            return (
                "1 / 5",
                "Build the guard",
                ("Base, hinge arm, slider and stop",),
                TEAL,
                (blank if t < 0.7 else base if t < 1.55 else old[0]),
            )
        if t < 7:
            return (
                "2 / 5",
                "Both end poses clear",
                ("0° → 90° hinge", "2 → 7 mm slider"),
                TEAL,
                (old[0] if t < 5 else old[-1]),
            )
        if t < 12:
            i = min(hit, int((t - 7) * hit / 2))
            return (
                "3 / 5",
                "Collision during travel",
                (
                    f"At {hits_at:g} s · hinge at 45°",
                    f"{overlap:.1f} mm³ of common volume",
                ),
                RED,
                old[i],
            )
        if t < 15:
            return (
                "4 / 5",
                "Move the stop datum",
                ("Same hinge and slider path", "Rebuild the exact STEP"),
                TEAL,
                new[hit],
            )
        if t < 19:
            i = min(len(new) - 1, int((t - 15) * len(new) / 4))
            return (
                "5 / 5",
                "Replay the repaired path",
                ("Poses solved from native mates",),
                TEAL,
                new[i],
            )
        return (
            "5 / 5",
            "Clear over the full path",
            (
                f"{queries} exact distance checks",
                f"Certified gap ≥ {int(lower * 1000) / 1000:g} mm",
                "Readback verified both STEP poses",
            ),
            TEAL,
            new[-1],
        )

    with pipe(output, fps) as encoder:
        for i in range(duration * fps):
            t = i / fps
            image = paint(
                bg,
                "Sensor guard",
                "Continuous clearance · Exact STEP · Mac playback",
                *slide(t),
                t / duration,
            )
            encoder.stdin.write(image.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)
