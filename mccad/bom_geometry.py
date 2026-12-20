"""Extract occurrence and part quantities from checked STEP geometry."""

import json
import math
import sys
from pathlib import Path

from .cad_reopen import reopen
from .packages import save
from .solids import extents


def analyze(root):
    source = json.loads((root / "bom-request.json").read_text())["source"]
    local, placed = reopen(root, source["kind"])
    if source["kind"] == "native":
        plan = json.loads((root / "plan.json").read_text())
        model = plan["model"]
        definitions = model["parts"]
        rows = [
            {"id": key, "part": occ["part"], "path": path_for(occ, model, key)}
            for key, occ in model["occurrences"].items()
            if occ.get("role", "product") == "product"
        ]
    else:
        tree = json.loads((root / "edit-tree.json").read_text())
        definitions = tree["definitions"]
        rows = [
            {"id": row["id"], "part": row["ref"], "path": "/".join(row["names"])}
            for row in tree["instances"]
        ]

    snapshot = root / "materials.json"
    locks = json.loads(snapshot.read_text())["parts"] if snapshot.is_file() else {}
    parts, occurrences = {}, []
    for row in rows:
        key, reference = row["id"], row["part"]
        shape = local[reference if source["kind"] == "native" else key]
        density = (
            definitions[reference].get("density_kg_m3") if source["kind"] == "native" else None
        )
        lock = locks.get(reference)
        if lock:
            density = lock["material"]["density_kg_m3"]
        if reference not in parts:
            limits = extents(shape)
            spans = [limits[i + 3] - limits[i] for i in range(3)]
            valid = shape.isValid() and bool(shape.Solids())
            part = {
                "id": reference,
                "name": reference if source["kind"] == "native" else row["path"].rsplit("/", 1)[-1],
                "spans_mm": spans,
                "solid": valid,
                "volume_mm3": abs(shape.Volume()) if valid else None,
                "density_kg_m3": density,
            }
            if lock:
                part["material_lock"] = lock
            parts[reference] = part
        part = parts[reference]
        volume = abs(placed[key].Volume()) if part["solid"] else None
        if volume is not None and not math.isclose(
            volume, part["volume_mm3"], rel_tol=1e-5, abs_tol=1e-6
        ):
            raise ValueError(f"Definition volume differs at occurrence {key}")
        occurrences.append(
            row
            | {
                "volume_mm3": volume,
                "mass_g": volume * density * 1e-6
                if volume is not None and density is not None
                else None,
            }
        )
    save(root, "bom-geometry.json", {"parts": parts, "occurrences": occurrences})


def path_for(occurrence, model, name):
    chain = [name]
    frame = occurrence.get("frame")
    while frame:
        chain.append(frame)
        frame = model["frames"][frame].get("parent")
    return "/".join(reversed(chain))


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
