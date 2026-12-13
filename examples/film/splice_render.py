"""Render the three measured lap joint designs with rigid insertion and an absent-pin view."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

from examples.film.access_render import framing
from examples.film.render import FINISH, SCALE, configure, load_pack
from examples.film.replay import still, view
from mccad.sequence import sample, smooth

BASE = Path(__file__).parents[1] / "splice" / "results"
FPS = 18


def render(root, device):
    from mathutils import Matrix, Vector

    results = json.loads((BASE / "comparison.json").read_text())
    scene = configure(1024, 8, device)
    scene.render.resolution_y = 662
    FINISH.update(
        {
            "upper": ("127987", 0.47, 0.28),
            "lower": ("b2c2d5", 0.63, 0.31),
            "rivet": ("efaa45", 0.62, 0.32),
        }
    )
    root.mkdir(parents=True, exist_ok=True)
    for name in ("pair", "redundant", "robot", "duct"):
        path = BASE / f"{name}.zip"
        if hashlib.sha256(path.read_bytes()).hexdigest() != results[name]["archive_sha256"]:
            raise ValueError("wrong archive")
        _, plan, seq, objects = load_pack(path)
        full = (110, 43, 0, -68, 44, 271)
        close = (110, 43, 1, -83, 55, 144)
        keys = [
            (0, *full),
            (3.06, 110, 43, 0, -72, 38, 280),
            (4.14, *close),
            (6.34, *close),
            (7.4, *full),
            (8.25, *full),
            (9, 107, 43, 0, -90, 75, 192),
        ]
        for i in range(9 * FPS + 1) if name == "robot" else [0]:
            dst = root / f"{name}-{i:03}.png"
            if dst.exists():
                continue
            t = i / FPS if name == "robot" else 7.5
            x, y, z, az, el, width = framing(keys, t)
            if name == "duct":
                x, y, width = 80, 32, 198
            center = Vector([x, y, z])
            view(scene, center, az, el, width)
            active = []
            for k, item in objects.items():
                movement = sample(seq["tracks"][k], t)
                if movement is None:
                    continue
                offset = Vector(movement[0])
                if k == "pin_0" and t > 7.5:
                    offset.z += 190 * smooth((t - 7.5) / 1.25)
                pose = plan["placements"][k]
                item.location = (Vector(pose["origin"]) + offset - center) * SCALE
                item.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion()
                active.append(item)
            if active:
                still(scene, dst, active)
            else:
                Image.new("RGBA", (1024, 662)).save(dst)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--device", default="CPU")
    args = parser.parse_args()
    render(args.dest, args.device)
