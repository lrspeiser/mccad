"""Isolated exact shape distance checks for a materialized native assembly."""

import json
import sys
from pathlib import Path

import cadquery as cq

from .native_assembly import Fit
from .packages import save
from .solids import collisions, location


def measure(root):
    request = Fit.model_validate_json((root / "fit-request.json").read_bytes())
    plan = json.loads((root / "plan.json").read_text())
    graph = plan["model"]
    needed = {name for pair in request.pairs for name in (pair.first, pair.second)}
    parts = {}
    placed = {}
    for name in sorted(needed):
        part = graph["occurrences"][name]["part"]
        if part not in parts:
            parts[part] = cq.importers.importStep(str(root / f"part-{part}.step")).solids().val()
        placed[name] = parts[part].moved(location(plan["placements"][name]))
    results = []
    for pair in request.pairs:
        objects = {name: placed[name] for name in (pair.first, pair.second)}
        left, right = objects.values()
        overlap = collisions(objects)
        common = overlap[0]["volume_mm3"] if overlap else 0
        distance = left.distance(right)
        results.append(
            {
                "occurrences": list(objects),
                "distance_mm": distance,
                "common_volume_mm3": common,
                "minimum_mm": pair.minimum_mm,
                "passed": not overlap and distance + 1e-6 >= pair.minimum_mm,
            }
        )
    save(root, "fit.json", {"revision": request.revision, "pairs": results})


if __name__ == "__main__":
    measure(Path(sys.argv[1]))
