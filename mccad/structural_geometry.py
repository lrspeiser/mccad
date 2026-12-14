"""Resolve planar boundaries and extract a verified placed solid for the mesher."""

import json
import math
import sys
from pathlib import Path

import cadquery as cq

from .cad_reopen import reopen
from .packages import save, sha
from .solids import extents, readback


def run(root):
    payload = json.loads((root / "analysis-input.json").read_text())
    request, pin = payload["request"], payload["pin"]
    thermal = payload.get("thermal", False)
    _, geometry = reopen(root, pin["kind"])
    name = request["occurrence"]
    shape = geometry[name]
    if len(shape.Solids()) != 1 or not shape.isValid():
        raise ValueError("Analysis requires a single valid solid occurrence")
    path = root / "analysis-part.step"
    shape.Solids()[0].exportStep(str(path))
    solid = readback(path, {name: shape})[name]
    surfaces = {}
    available = [face for face in solid.Faces() if face.geomType() == "PLANE"]
    chosen = []
    for tag, query in sorted(request["regions"].items()):
        vertex = cq.Vertex.makeVertex(*query["point_mm"])
        matches = [
            (index, face)
            for index, face in enumerate(available)
            if math.dist(face.normalAt().toTuple(), query["outward"]) <= 1e-6
            and face.distance(vertex) <= 1e-5
        ]
        if len(matches) != 1:
            raise ValueError(f"Region {tag}: point and normal must select exactly one planar face")
        index, face = matches[0]
        if index in chosen:
            raise ValueError(f"Region {tag}: this face already has a named region")
        chosen.append(index)
        surfaces[tag] = {
            "area_mm2": face.Area(),
            "center_mm": list(face.Center().toTuple()),
            "outward": list(face.normalAt().toTuple()),
            "bounds_mm": list(extents(face)),
        }
    save(
        root,
        "analysis-case.json",
        {
            "version": "steady-thermal.v1" if thermal else "static-elastic.v1",
            "source": pin,
            "inputs": request,
            "material_lock": payload.get("material_lock"),
            "occurrence": name,
            "assembly_step_sha256": sha(root / "assembly.step"),
            "step_sha256": sha(path),
            "volume_mm3": solid.Volume(),
            "bounds_mm": list(extents(solid)),
            "centroid_mm": list(solid.Center().toTuple()),
            "surfaces": surfaces,
            "units": {"length": "mm", "temperature": "C", "power": "W"}
            if thermal
            else {"length": "mm", "force": "N", "stress": "MPa"},
        },
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    try:
        run(root)
    except ValueError as error:
        save(root, "analysis-case.json", {"diagnostic": str(error)})
