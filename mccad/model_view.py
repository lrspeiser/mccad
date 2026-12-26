"""Create a named review scene from the same part STEP and poses as the assembly."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq

from .assembly_assets import glb, summary
from .exchange import mesh, transform
from .packages import save, sha
from .solids import extents, location
from .study import digest


def generate(root: Path):
    plan = json.loads((root / "plan.json").read_text())
    model = plan["model"]
    tree = {"source": digest(model), "definitions": {}, "instances": []}
    parts = {}
    with TemporaryDirectory(dir=root) as temp:
        cache = Path(temp)
        for key in sorted({occ["part"] for occ in model["occurrences"].values()}):
            bodies = cq.importers.importStep(str(root / f"part-{key}.step")).solids().vals()
            if len(bodies) != 1 or not bodies[0].isValid():
                raise ValueError(f"VIEWER_STEP: expected one valid part solid for {key}")
            body = parts[key] = bodies[0]
            tree["definitions"][key] = {
                "kind": "Solid",
                "rgba": None,
                "valid": True,
                "triangles": mesh(cache, key, body),
            }
        for key, occurrence in model["occurrences"].items():
            part = occurrence["part"]
            pose = location(plan["placements"][key])
            tree["instances"].append(
                {
                    "id": key,
                    "ref": part,
                    "names": ["Outpace", part, key],
                    "matrix": transform(pose),
                    "bounds": extents(parts[part].moved(pose)),
                }
            )
        evidence = summary(cache, tree)
        if evidence["unmeshed_occurrences"]:
            raise ValueError("VIEWER_STEP: missing display meshes")
        glb(cache, tree, root / "assembly.glb")
    save(root, "viewer-check.json", evidence | {"step_sha256": sha(root / "assembly.step")})


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
