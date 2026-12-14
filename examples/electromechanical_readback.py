"""Check the packaged sensor CAD with Gmsh and retain measured import evidence."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile

import gmsh

from examples.project_setup import verified_file


def check(workspace):
    archive = workspace / "electromechanical-fixture.zip"
    trace = json.loads((workspace / "trace.json").read_text())
    result = trace["selected"]
    with ZipFile(archive) as package:
        for name, checksum in result["sha256"].items():
            if hashlib.sha256(package.read(name)).hexdigest() != checksum:
                raise ValueError(f"Packaged file differs from signed CAD result: {name}")
    count = {
        "assembly.step": 9,
        "mechanical.step": 4,
        "part-bracket.step": 1,
        "board.step": 1,
        "harness.step": 1,
    }
    readback = {}
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        for name in (*count, "centerline.step"):
            path = verified_file(workspace, result, name)
            gmsh.clear()
            gmsh.model.add(path.stem)
            gmsh.model.occ.importShapes(str(path))
            gmsh.model.occ.synchronize()
            if name == "centerline.step":
                length = sum(gmsh.model.occ.getMass(*edge) for edge in gmsh.model.getEntities(1))
                expected = result["harness"]["centerline_length_mm"]
                if not math.isclose(length, expected, rel_tol=0, abs_tol=1e-6):
                    raise ValueError("Reopened centerline differs from checked harness path")
                readback[name] = {"length_mm": length, "checked_length_mm": expected}
            else:
                solids = gmsh.model.getEntities(3)
                if len(solids) != count[name] or any(
                    gmsh.model.occ.getMass(*solid) <= 0 for solid in solids
                ):
                    raise ValueError(f"Unexpected solid count or invalid volume in {name}")
                readback[name] = {"solids": len(solids)}
    finally:
        gmsh.finalize()
    return {
        "reader": f"Gmsh {gmsh.__version__}",
        "revision": result["revision"],
        "files": {
            name: value | {"sha256": result["sha256"][name]} for name, value in readback.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.workspace.resolve()), indent=2))
