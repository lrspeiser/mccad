"""Prepare exact cassette and fixture meshes for the qualification milestone film."""

import argparse
import json
from pathlib import Path

import cadquery as cq
import numpy as np

from mccad.mixtape import world


def render_data(cache, packet, root):
    root.mkdir(parents=True, exist_ok=True)
    paths = {p.stem: p for p in sorted(packet.glob("*.step")) if p.stem != "cassette"}
    shapes = {name: cq.importers.importStep(str(path)).val() for name, path in paths.items()}
    tree = json.loads((cache / "tree.json").read_text())
    shapes["original-ramp"] = world(
        cache, next(row for row in tree["instances"] if row["id"] == "1.4.6:0")
    )
    for key, value in shapes.items():
        vertices, faces = value.tessellate(0.35, 0.28)
        np.savez(root / (key + ".npz"), vertices=[v.toTuple() for v in vertices], faces=faces)


if __name__ == "__main__":
    app = argparse.ArgumentParser()
    app.add_argument("cache", type=Path)
    app.add_argument("packet", type=Path)
    app.add_argument("output", type=Path)
    args = app.parse_args()
    render_data(args.cache, args.packet, args.output)
