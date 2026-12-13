"""Render verified fastener packages, including the accepted four-anchor variant."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from PIL import Image

from examples.film.render import FINISH, SCALE, configure, load_pack
from examples.film.replay import still, view
from mccad.sequence import sample, smooth

BASE = Path(__file__).parents[1] / "strength" / "results"


def render(dest, device):
    from mathutils import Matrix, Quaternion, Vector

    dest.mkdir(exist_ok=True, parents=True)
    scene = configure(1024, 8, device)
    scene.render.resolution_y = 662
    FINISH.update({"web": ("237989", 0.5, 0.32), "m4_washer": ("ecad55", 0.75, 0.28)})
    results = json.loads((BASE / "comparison.json").read_text())
    for name in ("original", "bearing", "loss-4"):
        archive = BASE / f"{name}.zip"
        if sha256(archive.read_bytes()).hexdigest() != results[name]["archive_sha256"]:
            raise ValueError("changed archive")
        _, plan, seq, objects = load_pack(archive)
        center = Vector((80, 48, 4))
        for i in range(108) if name != "bearing" else [107]:
            path = dest / f"{name}-{i:03}.png"
            if path.exists():
                continue
            time = i / 18
            view(
                scene, center, -66 - 33 * smooth(time / 5), 37 + 24 * smooth((time - 3.7) / 2), 227
            )
            active = []
            for k, item in objects.items():
                move = sample(seq["tracks"][k], time)
                if move is None:
                    continue
                offset, spin = move
                pose = plan["placements"][k]
                item.location = (Vector(pose["origin"]) + Vector(offset) - center) * SCALE
                item.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion() @ Quaternion(
                    (0, 0, 1), spin
                )
                active.append(item)
            if active:
                still(scene, path, active)
            else:
                Image.new("RGBA", (1024, 662)).save(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--device", default="CPU")
    args = parser.parse_args()
    render(args.dest, args.device)
