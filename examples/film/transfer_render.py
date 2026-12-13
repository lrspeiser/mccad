"""Headless rigid assembly shots from the motion tracks and exact package meshes."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile

from examples.film.render import FINISH, SCALE, configure
from examples.film.replay import obj, still, view
from mccad.sequence import placement_hash, sample, smooth

BASE = Path(__file__).parents[1] / "topology" / "results"


def read(folder, key, scene, dest):
    archive = folder / f"{key}.zip"
    data = json.loads((folder / "comparison.json").read_text())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != data[key]["archive_sha256"]:
        raise ValueError("package differs from comparison")
    with ZipFile(archive) as z:
        hashes = json.loads(z.read("manifest.json"))["sha256"]

        def get(name):
            content = z.read(name)
            if hashlib.sha256(content).hexdigest() != hashes[name]:
                raise ValueError("package member mismatch")
            return content

        plan = json.loads(get("plan.json"))
        seq = json.loads(get("sequence.json"))
        spec = json.loads(get("load.json"))["requirement"]
        if placement_hash(plan) != seq["placements_sha256"] or set(seq["tracks"]) != set(
            plan["placements"]
        ):
            raise ValueError("assembly changed")
        center = (spec["width_mm"] / 2, spec["height_mm"] / 2, 4)
        shapes = {}
        for name, item in plan["model"]["occurrences"].items():
            part = item["part"]
            path = dest / f"{key}-{part}.stl"
            path.write_bytes(get(f"part-{part}.stl"))
            shapes[name] = obj(scene, path, name, part, center, plan["placements"][name])
    return center, shapes, plan, seq


def render(dest, folder, device):
    from mathutils import Matrix, Quaternion, Vector

    dest.mkdir(parents=True, exist_ok=True)
    scene = configure(1024, 10, device)
    scene.render.resolution_y = 662
    FINISH.update({"web": ("237989", 0.5, 0.32), "m4_washer": ("ecad55", 0.75, 0.28)})
    for key in ["lab", "robot", "precision"]:
        center, items, plan, seq = read(folder, key, scene, dest)
        scale = 240 if key == "lab" else 206
        view(scene, center, -105, 56, scale)
        still(scene, dest / f"{key}.png", list(items.values()))
        if key != "precision":
            continue
        for frame in range(round(seq["duration_s"] * 20)):
            file = dest / f"assembly-{frame:03}.png"
            if file.exists():
                continue
            time = frame / 20
            shot = smooth((time - 1) / 4.8)
            view(
                scene, center, -74 - 42 * shot, 63 - 30 * math.sin(math.pi * shot), scale - 5 * shot
            )
            active = []
            for label, item in items.items():
                move = sample(seq["tracks"][label], time)
                if move is None:
                    continue
                pose = plan["placements"][label]
                offset, spin = move
                item.location = (Vector(pose["origin"]) + Vector(offset) - Vector(center)) * SCALE
                item.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion() @ Quaternion(
                    (0, 0, 1), spin
                )
                active.append(item)
            still(scene, file, active)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dest", type=Path)
    p.add_argument("--device", default="CPU")
    p.add_argument("--results", type=Path, default=BASE)
    args = p.parse_args()
    render(args.dest, args.results, args.device)
