"""Render both installed systems directly from the issued occurrence tree and meshes."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

from examples.film.access_render import framing
from examples.film.render import FINISH, SCALE, configure, load_pack
from examples.film.replay import still, view
from mccad.sequence import sample

BASE = Path(__file__).parents[1] / "service" / "results"
FPS = 18


def render(dest, device):
    from mathutils import Matrix, Quaternion, Vector

    results = json.loads((BASE / "comparison.json").read_text())
    scene = configure(1000, 7, device)
    scene.render.resolution_y = 646
    FINISH.update(
        {
            "plate": ("b3d3df", 0.15, 0.31),
            "rail": ("7e92a9", 0.77, 0.28),
            "m4_screw": ("f6b35a", 0.67, 0.3),
        }
    )
    dest.mkdir(exist_ok=True, parents=True)
    for name, length in (("four", 10.5), ("robot", 7)):
        path = BASE / f"{name}.zip"
        if hashlib.sha256(path.read_bytes()).hexdigest() != results[name]["archive_sha256"]:
            raise ValueError("wrong archive")
        _, plan, seq, items = load_pack(path)
        keys = (
            [
                (0, 80, 48, 5, -72, 48, 224),
                (1.8, 80, 48, 17, -63, 44, 204),
                (3.5, 80, 48, 17, -69, 47, 172),
                (5.1, 80, 48, 16, -72, 33, 212),
                (6.65, 80, 48, 11, -61, 16, 237),
                (7.62, 80, 48, 7, -58, -19, 233),
                (9.4, 80, 48, 14, -76, 49, 222),
                (10.5, 80, 48, 14, -90, 67, 209),
            ]
            if name == "four"
            else [
                (0, 80, 48, 6, -72, -17, 217),
                (1.4, 80, 48, 5, -66, -21, 225),
                (2.9, 80, 48, 12, -60, 23, 224),
                (4.65, 80, 48, 14, -71, 50, 221),
                (5.6, 80, 48, 14, -79, 54, 215),
                (7, 80, 48, 12, -64, 32, 215),
            ]
        )
        for i in range(int(length * FPS) + 1):
            path = dest / f"{name}-{i:03}.png"
            if path.exists():
                continue
            t = i / FPS
            x, y, z, a, e, w = framing(keys, t)
            center = Vector([x, y, z])
            view(scene, center, a, e, w)
            time = t * 2 if name == "four" else 13.28 + 1.23 * t
            active = []
            for k, item in items.items():
                move = sample(seq["tracks"][k], time)
                if move is None:
                    continue
                pose = plan["placements"][k]
                item.location = (Vector(pose["origin"]) + Vector(move[0]) - center) * SCALE
                item.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion() @ Quaternion(
                    (0, 0, 1), move[1]
                )
                active.append(item)
            if active:
                still(scene, path, active)
            else:
                Image.new("RGBA", (1000, 646)).save(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dest", type=Path)
    p.add_argument("--device", default="CPU")
    args = p.parse_args()
    render(args.dest, args.device)
