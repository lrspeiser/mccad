"""Review glTF from the same CAD solids and poses as a robot STEP."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq
import numpy as np

from .assembly_assets import glb, summary
from .exchange import mesh, transform
from .packages import save, sha
from .solids import extents, location, orthogonal_extents
from .study import digest

FINISH = {
    "cargo_deck": [0.03, 0.54, 0.56, 1],
    "cargo_reference": [0.26, 0.47, 0.69, 0.72],
    "cargo_strap": [0.92, 0.53, 0.12, 1],
    "pan": [0.52, 0.64, 0.70, 1],
    "battery": [0.13, 0.17, 0.24, 1],
    "pad_x": [0.70, 0.12, 0.15, 1],
    "pad_y": [0.70, 0.12, 0.15, 1],
}
VENDOR_FINISH = {
    24: [0.14, 0.24, 0.33, 1],
    30: [0.14, 0.24, 0.33, 1],
    87: [0.09, 0.11, 0.12, 1],
}


def generate(root, plan, parts, vendor=(), axes=None):
    data = {"source": digest(plan["model"]), "definitions": {}, "instances": []}
    local_bounds = {}
    with TemporaryDirectory(dir=root) as directory:
        cache = Path(directory)

        def register(ref, shape, color, vendor_part=False):
            tolerance = {"deflection": 0.25, "angle": 0.38} if vendor_part else {}
            triangles = mesh(cache, ref, shape, **tolerance)
            if not triangles:
                raise ValueError(f"robot body {ref} has no display mesh")
            data["definitions"][ref] = {
                "triangles": triangles,
                "valid": shape.isValid(),
                "rgba": color,
                "kind": "Solid",
            }
            local_bounds[ref] = extents(shape)

        def place(key, ref, shape, label, pose):
            loc = location(pose)
            matrix = np.array(transform(loc))
            rotation, offset = matrix[:3, :3], matrix[:3, 3]
            try:
                limits = orthogonal_extents(local_bounds[ref], rotation, offset).tolist()
            except ValueError:
                limits = extents(shape.moved(loc))
            data["instances"].append(
                {
                    "id": key,
                    "ref": ref,
                    "names": label,
                    "matrix": matrix.tolist(),
                    "bounds": limits,
                }
            )

        for key, shape in parts.items():
            register(key, shape, FINISH.get(key))
        for key, occ in plan["model"]["occurrences"].items():
            ref = occ["part"]
            place(key, ref, parts[ref], ["Robot", ref], plan["placements"][key])
        for index, shape in enumerate(vendor):
            ref = f"x2-{index}"
            register(ref, shape, VENDOR_FINISH.get(index), vendor_part=True)
            for corner, pose in axes.items():
                place(f"{corner}-{ref}", ref, shape, ["Drive", corner, ref], pose)

        result = summary(cache, data)
        if result["unmeshed_occurrences"] or result["invalid_occurrences"]:
            raise ValueError("robot display geometry could not be verified")
        glb(cache, data, root / "robot.glb")
    step = "drivetrain.step" if vendor else "assembly.step"
    save(
        root,
        "viewer-check.json",
        result
        | {
            "step": step,
            "step_sha256": sha(root / step),
            "includes_vendor_modules": bool(vendor),
        },
    )


def frame(root):
    plan = json.loads((root / "plan.json").read_text())
    parts = {
        key: cq.importers.importStep(str(root / f"part-{key}.step")).val()
        for key in plan["model"]["parts"]
    }
    generate(root, plan, parts)


if __name__ == "__main__":
    frame(Path(sys.argv[1]))
