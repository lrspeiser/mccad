"""Render reassembled solids and both travel directions from the measured motion study."""

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
from zipfile import ZipFile

import bpy
from mathutils import Matrix, Quaternion, Vector
from PIL import Image

from examples.film.render import FINISH, SCALE, configure, finish, load_pack
from examples.film.replay import obj, still, view
from mccad.sequence import sample, smooth

BASE = Path(__file__).parents[1] / "access" / "results"
FPS = 18


def ease(t):
    t = max(0, min(t, 1))
    return t**3 * (10 - 15 * t + 6 * t * t)


def framing(keys, t):
    for a, b in itertools.pairwise(keys):
        if t <= b[0]:
            u = smooth((t - a[0]) / (b[0] - a[0]))
            return tuple((1 - u) * x + u * y for x, y in zip(a[1:], b[1:], strict=True))
    return keys[-1][1:]


def marker(name, size):
    bpy.ops.mesh.primitive_cube_add(size=1)
    item = bpy.context.object
    item.name = name
    item.dimensions = Vector(size) * SCALE
    item.data.materials.append(finish(name))
    return item


def cover(scene, folder, dest):
    archive = folder / "lab.zip"
    with ZipFile(archive) as z:
        case = json.loads(z.read("motion-case.json"))
        data = json.loads(z.read("decision.json"))
    witness = data["attempts"][0]["motion"]["blocked"]["sample_rack"]
    k = case["requirement"]["keepouts"][0]
    key = "rack"
    rack = marker(key, (k["width_mm"], k["depth_mm"], 40))
    rack_center = Vector([k["x_mm"] + k["width_mm"] / 2, k["y_mm"] + k["depth_mm"] / 2, 20])
    _, plan, seq, parts = load_pack(archive)
    joint = seq["joint"]
    pivot = Vector([*joint["pivot_mm"], 0])
    close = (-12.5, -12.5, 3, -121, 32, 46)
    wide = (60, 35, 0, -77, 54, 302)
    below = (-12.5, -12.5, -7, -112, -34, 46)
    keys = [
        (0, *wide),
        (1.25, *wide),
        (1.92, *close),
        (2.86, *close),
        (3.72, *wide),
        (4.13, *wide),
        (4.68, *close),
        (5.9, *close),
        (6.60, *below),
        (8.04, *below),
        (9.2, 46, 46, 4, -90, 68, 333),
        (10.65, 18, 74, 6, -90, 69, 363),
        (11.9, 18, 74, 6, -90, 69, 363),
        (13.4, 49, 43, 4, -90, 66, 345),
        (15.45, 60, -16, 2, -90, 66, 507),
        (16.95, 60, -16, 2, -78, 58, 515),
    ]
    for i in range(17 * FPS):
        path = dest / f"cover-{i:03}.png"
        if path.exists():
            continue
        t = i / FPS
        x, y, z, az, el, width = framing(keys, t)
        center = Vector([x, y, z])
        view(scene, center, az, el, width)
        rejected = witness["at_deg"] * (ease((t - 9.4) / 1.5) - ease((t - 12) / 1.35))
        accepted = joint["travel_deg"] * ease((t - 13.5) / (joint["end_s"] - joint["start_s"]))
        items = []
        for name, item in parts.items():
            moved = sample(seq["tracks"][name], t)
            if moved is None:
                continue
            pose = plan["placements"][name]
            off, spin = moved
            angle = math.radians(rejected + accepted) if name in joint["moving"] else 0
            turn = Quaternion((0, 0, 1), angle)
            item.location = (
                pivot + turn @ (Vector(pose["origin"]) - pivot) + Vector(off) - center
            ) * SCALE
            item.rotation_quaternion = (
                turn @ Matrix(pose["rotation"]).to_quaternion() @ Quaternion((0, 0, 1), spin)
            )
            items.append(item)
        if t > 8.15:
            rack.location = (
                rack_center - center + Vector((0, 0, 250 * (1 - smooth((t - 8.15) / 1))))
            ) * SCALE
            items.append(rack)
        if items:
            still(scene, path, items)
        else:
            Image.new("RGBA", (1024, 662)).save(path)


def laptop(scene, folder, dest):
    trials = json.loads((folder / "comparison.json").read_text())["laptop"]["trials"]
    row = trials[-1]
    archive = folder / f"laptop-{row['offset_mm']}.zip"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != row["archive_sha256"]:
        raise ValueError("changed package")
    with ZipFile(archive) as z:
        hashes = json.loads(z.read("manifest.json"))["sha256"]

        def get(name):
            data = z.read(name)
            if hashlib.sha256(data).hexdigest() != hashes[name]:
                raise ValueError("changed member")
            return data

        plan = json.loads(get("plan.json"))
        joint = json.loads(get("motion-case.json"))["joint"]
        parts = {}
        for name, occ in plan["model"]["occurrences"].items():
            part = occ["part"]
            path = dest / f"{part}.stl"
            path.write_bytes(get("part-" + part + ".stl"))
            parts[name] = obj(scene, path, name, part, [0, 0, 0], plan["placements"][name])
    base = marker("chassis", (355.7, 248.1, 10.8))
    pivot = Vector(joint["pivot_mm"])
    wide = (330, -50, 306, -63, 16, 1190)
    keys = [
        (0, 330, 75, 80, -53, 26, 885),
        (1, 330, 75, 80, -53, 26, 885),
        (2.25, *wide),
        (3.4, *wide),
        (5.4, 330, -45, 275, -40, 12, 1140),
        (6.95, 330, -42, 293, -87, 4, 1100),
    ]
    steps = {
        "left": 0,
        "right": 0.2,
        "deck": 0.6,
        "foot": 1.2,
        "post": 1.42,
        "neck": 1.55,
        "display": 1.92,
        "glass": 1.92,
        "lid": 2.65,
        "screen": 2.65,
    }
    for i in range(7 * FPS):
        path = dest / f"laptop-{i:03}.png"
        if path.exists():
            continue
        t = i / FPS
        x, y, z, az, el, width = framing(keys, t)
        center = Vector([x, y, z])
        view(scene, center, az, el, width)
        items = []
        angle = math.radians(joint["travel_deg"] * ease((t - 3.55) / 2))
        for name, item in parts.items():
            if t < steps[name]:
                continue
            pose = plan["placements"][name]
            lid = name in ("screen", "lid")
            turn = Quaternion(joint["axis"], angle if lid else 0)
            off = (Vector((0, -850, 0)) if lid else Vector((0, 0, 885))) * (
                1 - smooth((t - steps[name]) / 0.82)
            ) ** 1.55
            item.location = (pivot + turn @ (Vector(pose["origin"]) - pivot) + off - center) * SCALE
            item.rotation_quaternion = turn @ Matrix(pose["rotation"]).to_quaternion()
            items.append(item)
            if name == "lid":
                base.location = (Vector((330, pivot.y - 124.05, 5.4)) + off - center) * SCALE
                items.append(base)
        if items:
            still(scene, path, items)
        else:
            Image.new("RGBA", (1024, 662)).save(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dest", type=Path)
    p.add_argument("--device", default="CPU")
    p.add_argument("--results", type=Path, default=BASE)
    p.add_argument("--only", choices=["cover", "laptop"])
    args = p.parse_args()
    args.dest.mkdir(parents=True, exist_ok=True)
    FINISH.update(
        {
            "frame": ("8fa7be", 0.61, 0.31),
            "leaf": ("137e87", 0.48, 0.29),
            "sleeve": ("d98028", 0.62, 0.30),
            "m4_washer": ("fac360", 0.73, 0.31),
            "rack": ("e85e24", 0.08, 0.39),
            "deck": ("995e40", 0, 0.44),
            "end": ("71422e", 0, 0.45),
            "glass": ("17495a", 0.13, 0.25),
            "screen": ("157e84", 0.08, 0.28),
            "display": ("414b56", 0.6, 0.25),
            "lid": ("596877", 0.62, 0.27),
            "chassis": ("a5b1be", 0.56, 0.32),
        }
    )
    scene = configure(1024, 8, args.device)
    scene.render.resolution_y = 662
    if args.only != "laptop":
        cover(scene, args.results, args.dest)
    if args.only != "cover":
        laptop(scene, args.results, args.dest)
