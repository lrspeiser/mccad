"""Expose stable local solids and placed solids from previously verified STEP files."""

import json

from .exchange import components, read
from .travel_check import reopen as reopen_native


def reopen(root, kind):
    if kind == "native":
        return reopen_native(root, json.loads((root / "plan.json").read_text()))
    parts, placements, _ = reopen_exchange(root)
    return parts, placements


def reopen_exchange(root):
    tree = json.loads((root / "edit-tree.json").read_text())
    known = {row["id"] for row in tree["instances"]}
    parts, placements, poses = {}, {}, {}
    for _, _, names, world, shape in components(read(root / "assembly.step")):
        key = names[-1].split(" ", 1)[0]
        if key not in known or key in parts:
            raise ValueError("Unexpected STEP occurrence after exchange verification")
        parts[key] = shape
        placements[key] = shape.moved(world)
        poses[key] = world
    if set(parts) != known:
        raise ValueError("STEP occurrence count changed since exchange verification")
    return parts, placements, poses
