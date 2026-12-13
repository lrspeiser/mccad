"""Benchmark the same 100 temporary edits against exact CAD on both backends."""

import argparse
import json
import resource
import sys
from pathlib import Path
from time import perf_counter

import cadquery as cq
import numpy as np

from mccad.broadphase import candidates
from mccad.exchange import placement
from mccad.solids import extents


def benchmark(root):
    start = perf_counter()
    tree = json.loads((root / "tree.json").read_text())
    rows = [r for r in tree["instances"] if tree["definitions"][r["ref"]]["kind"] == "Solid"]
    bounds = np.array([row["bounds"] for row in rows])
    rng = np.random.default_rng(2273)
    chosen = rng.choice(len(rows), 100, replace=True)
    # Local, deliberately small locator additions around known occupied regions.
    centers = (bounds[chosen, :3] + bounds[chosen, 3:]) / 2 + rng.uniform(-4, 4, (100, 3))
    probes = [cq.Solid.makeBox(3, 3, 3, cq.Vector(*point)) for point in (centers - 1.5)]
    p_bounds = np.array([extents(probe) for probe in probes])
    prepare_s = perf_counter() - start
    timings = {}
    masks = {}
    for backend in ("cpu", "metal"):
        start = perf_counter()
        try:
            masks[backend] = candidates(p_bounds, bounds, backend)
        except (ImportError, RuntimeError) as exc:
            timings[backend] = {"unavailable": str(exc)}
            continue
        cold = perf_counter() - start
        start = perf_counter()
        for _ in range(30):
            candidates(p_bounds, bounds, backend)
        timings[backend] = {"first_s": cold, "warm_s": (perf_counter() - start) / 30}
    if "metal" in masks and np.any(masks["cpu"] & ~masks["metal"]):
        raise ValueError("GPU filter missed a CPU candidate")
    store = {}
    checked = {}
    start = perf_counter()
    for i, j in zip(*np.nonzero(np.logical_or.reduce(list(masks.values()))), strict=True):
        row = rows[j]
        ref = row["ref"]
        if not tree["definitions"][ref]["valid"]:
            checked[(i, j)] = None
            continue
        if ref not in store:
            store[ref] = cq.Shape.importBin(str(root / (ref + ".bin")))
        part = store[ref].moved(placement(row["matrix"]))
        checked[(i, j)] = abs(probes[i].intersect(part).Volume()) > 1e-4
    decisions = {
        backend: {
            "candidate_pairs": int(mask.sum()),
            "interferences": sum(
                bool(mask[i, j]) and hit is True for (i, j), hit in checked.items()
            ),
            "unresolved": sum(bool(mask[i, j]) and hit is None for (i, j), hit in checked.items()),
        }
        for backend, mask in masks.items()
    }
    exact_sets = [
        {key for key, hit in checked.items() if hit and mask[key]} for mask in masks.values()
    ]
    identical = all(results == exact_sets[0] for results in exact_sets)
    if not identical:
        raise ValueError("backend changed the exact interference decisions")
    scale = 1 if sys.platform == "darwin" else 1024
    return {
        "source": tree["source"],
        "edits": len(probes),
        "solid_placements": len(rows),
        "prepare_s": prepare_s,
        "timings": timings,
        "exact_s": perf_counter() - start,
        "decisions": decisions,
        "exact_results_match": identical if "metal" in masks else None,
        "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale,
        "cache_bytes": sum(file.stat().st_size for file in root.iterdir() if file.is_file()),
        "cache_read_reused_definitions": len(store),
        "cache_invalidation_rule": "Different source bytes use a separate cache. Edits reuse the original definitions.",
    }


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("cache", type=Path)
    args.add_argument("output", type=Path)
    options = args.parse_args()
    options.output.write_text(json.dumps(benchmark(options.cache), indent=2) + "\n")
