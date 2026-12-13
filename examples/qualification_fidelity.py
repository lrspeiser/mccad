"""Compare sampled triangulated points against the original OpenCascade surfaces."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import cadquery as cq
import numpy as np

from mccad.assembly_assets import summary
from mccad.packages import save


def fidelity(cache, tree):
    definitions = tree["definitions"]
    instances = defaultdict(list)
    for row in tree["instances"]:
        instances[row["ref"]].append(row)
    base = summary(cache, tree)
    fallback = [
        {
            "definition": ref,
            "occurrences": [row["id"] for row in instances[ref]],
            "name": instances[ref][0]["names"][-1],
        }
        for ref, meta in definitions.items()
        if not meta["rgba"] and not meta.get("face_rgba")
    ]
    rng = np.random.default_rng(971)
    types = defaultdict(list)
    for ref, meta in definitions.items():
        if meta["valid"] and meta["triangles"]:
            types[meta["kind"]].append(ref)
    chosen = [
        ref
        for collection in types.values()
        for ref in rng.choice(collection, size=min(24, len(collection)), replace=False)
    ]
    worst = []
    for ref in chosen:
        shape = cq.Shape.importBin(str(cache / (ref + ".bin")))
        with np.load(cache / (ref + ".npz")) as data:
            faces = data["f"]
            sampled = faces[rng.choice(len(faces), size=min(12, len(faces)), replace=False)]
            centers = data["v"][sampled].mean(axis=1)
        error = [cq.Vertex.makeVertex(*xyz).distance(shape) for xyz in centers]
        worst.append(
            {
                "definition": ref,
                "kind": definitions[ref]["kind"],
                "samples": len(error),
                "max_mm": max(error),
            }
        )
    return {
        "source": tree["source"],
        "placements": base["occurrences"],
        "unmeshed": base["unmeshed_occurrences"],
        "placed_bounds_delta_mm": base["max_mesh_bounds_error_mm"],
        "fallback_appearance_definitions": fallback,
        "surface_samples": sorted(worst, key=lambda x: -x["max_mm"]),
        "worst_sample_mm": max(row["max_mm"] for row in worst),
        "coverage": "Exact OCCT distance to the original BREP boundary from triangle centroids. Sampled surface checks exclude invalid definitions. Native Onshape masks are not included.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = fidelity(args.cache, json.loads((args.cache / "tree.json").read_text()))
    save(args.output.parent, args.output.name, data)
    print(len(data["surface_samples"]), data["worst_sample_mm"])
