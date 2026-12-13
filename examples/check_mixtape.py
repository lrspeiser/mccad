"""Reopen the portable scene files using an independent decoder, and the native BREP with OCCT."""

import json
import sys
from pathlib import Path

import cadquery as cq
import numpy as np

from mccad.packages import save, sha
from mccad.solids import extents


def verify_brep(root, items):
    cache = {}
    bad = []
    solids = cq.Shape.importBrep(str(root / "single.brep")).Solids()
    err = []
    for obj, p in zip(solids, items, strict=True):
        b = obj.located(cq.Location())
        if b not in cache:
            cache[b] = b.isValid()
        if not cache[b]:
            bad.append(p["id"])
        err.append(max(abs(np.array(extents(obj)) - p["bounds"])))
    save(
        root,
        "brep-check.json",
        {
            "solids": len(solids),
            "invalid_ids": bad,
            "max_bounds_error_mm": max(err),
            "sha256": sha(root / "single.brep"),
        },
    )


def verify_glb(root, name, items):
    import trimesh

    scene = trimesh.load_scene(root / name, process=False)
    rows = {p["id"]: p for p in items}
    errors = {}
    for node in scene.graph.nodes_geometry:
        k = node.split(" ", 1)[0]
        p = rows.pop(k)
        m, ref = scene.graph[node]
        v = trimesh.transform_points(scene.geometry[ref].vertices, m)[:, [0, 2, 1]] * np.array(
            [1000, -1000, 1000]
        )
        errors[k] = float(abs(np.r_[v.min(axis=0), v.max(axis=0)] - p["bounds"]).max())
    if rows or max(errors.values()) > 0.15:
        raise ValueError(f"missing or misplaced mesh in {name}")
    return {
        "file": name,
        "version": trimesh.__version__,
        "placements": len(errors),
        "max_bounds_error_mm": max(errors.values()),
        "sha256": sha(root / name),
    }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    a = json.loads((root / "tree.json").read_text())["instances"]
    b = json.loads((root / "single-tree.json").read_text())["instances"]
    if "--meshes" in sys.argv:
        from mccad.exchange import mesh

        for p in b:
            if p["ref"].startswith("added-"):
                part = root / ("part-" + p["ref"].removeprefix("added-") + ".step")
                mesh(root, p["ref"], cq.importers.importStep(str(part)).val())
    else:
        save(
            root,
            "glb-check.json",
            [verify_glb(root, "original.glb", a), verify_glb(root, "single.glb", b)],
        )
        verify_brep(root, b)
