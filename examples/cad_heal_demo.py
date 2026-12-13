"""Repair a micron-scale seam in a shared collar from an imported STEP assembly."""

import argparse
import asyncio
import base64
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.TopoDS import TopoDS_Shell

from examples.project_transfer import workspace
from examples.viewer_review import compact
from mccad.cad_ingest import CHUNK_BYTES
from mccad.exchange import transform
from mccad.packages import sha
from mccad.step_instances import IDENTITY, write_instances

GAP_MM = 0.004


def fixture(path):
    collar = cq.Workplane().box(40, 30, 12).faces(">Z").workplane().hole(8).val()
    builder = BRep_Builder()
    skin = TopoDS_Shell()
    builder.MakeShell(skin)
    for face in collar.Faces():
        if face.geomType() == "PLANE" and face.Center().z > 5:
            face = face.translate((0, 0, GAP_MM))
        builder.Add(skin, BRepBuilderAPI_Copy(face.wrapped).Shape())
    bushing = cq.Shape.cast(skin)
    base = cq.Solid.makeBox(165, 50, 5, (-32, -25, -16))
    parts = []
    for i, x in enumerate((0, 75)):
        parts.append(
            {
                "id": f"post-{i}",
                "names": [f"Bored collar {i + 1}"],
                "ref": "collar",
                "parent": "bench",
                "matrix": transform(cq.Location((x, 0, 0))),
            }
        )
    parts.append(
        {"id": "stock", "names": ["Base plate"], "ref": "stock", "parent": "", "matrix": IDENTITY}
    )
    finishes = {
        "collar": {"rgba": [0.19, 0.49, 0.72, 1], "face_rgba": {"0": [0.31, 0.77, 0.70, 1]}},
        "stock": {"rgba": [0.38, 0.44, 0.49, 1]},
    }
    write_instances(
        path,
        parts,
        finishes,
        {"collar": bushing, "stock": base},
        {"bench": {"name": "Inspection fixture", "matrix": IDENTITY}},
        profile="ap242",
    )


def gmsh_readback(source, repaired):
    import gmsh

    gmsh.initialize()
    results = {}
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        for name, path in (("source", source), ("repaired", repaired)):
            gmsh.clear()
            gmsh.model.add(name)
            gmsh.model.occ.importShapes(str(path))
            gmsh.model.occ.synchronize()
            bodies = gmsh.model.getEntities(3)
            results[name] = {
                "solids": len(bodies),
                "volume_mm3": sum(
                    gmsh.model.occ.getMass(dimension, tag) for dimension, tag in bodies
                ),
            }
    finally:
        gmsh.finalize()
    return {"application": "Gmsh", "version": gmsh.__version__, **results}


async def demo(out, app=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty demo directory")
    out.mkdir(parents=True, exist_ok=True)
    source_file = out / "fixture-open-seam.step"
    fixture(source_file)
    request = {"format": "step", "size": source_file.stat().st_size, "sha256": sha(source_file)}
    stage = out / "workspace"
    async with workspace(stage, app) as call:
        with source_file.open("rb") as stream:
            while chunk := stream.read(CHUNK_BYTES):
                await call(
                    "artifact_register",
                    request
                    | {
                        "offset": stream.tell() - len(chunk),
                        "data_base64": base64.b64encode(chunk).decode(),
                    },
                )
        original = await call("cad_import", request | {"expected_unit": "mm"})
        open_rows = [row for row in original["items"] if row["properties"]["kind"] != "Solid"]
        assert len(open_rows) == 2 and open_rows[0]["ref"] == open_rows[1]["ref"]
        repair = {
            "source": original["source"],
            "method": "sew_closed_shell",
            "scope": "shared_definition",
            "targets": [open_rows[0]["id"]],
        }
        blocked = await call("cad_heal", repair | {"tolerance_mm": 0.001})
        healed = await call("cad_heal", repair | {"tolerance_mm": 0.01})
        assert blocked["status"] == "repair_blocked"
        assert set(blocked["sha256"]) == {"repair-report.json"}
        issues = await call("issue_list", {"handle": blocked["handle"]})
        issue = next(row for row in issues["issues"] if row["code"] == "OPEN_OR_NONMANIFOLD_SKIN")
        assert set(issue["occurrences"]) == {row["id"] for row in open_rows}
        assert healed["summary"]["healing"]["selected_occurrences"] == 2
        if app:
            comparison = await call(
                "viewer_compare",
                {
                    "baseline": {"kind": "bundle", "handle": original["handle"]},
                    "candidate": {"kind": "bundle", "handle": healed["handle"]},
                },
            )
            assert {
                row["occurrence"]: row["changes"] for row in comparison["difference"]["changes"]
            } == {row["id"]: ["definition"] for row in open_rows}
        reopened = await call("cad_validate_exchange", {"handle": healed["handle"]})
        assert reopened["solids"] == 3 and reopened["finish_definitions_checked"] == 2
        assert not reopened["failed_ids"] and not reopened["new_placed_invalid"]
        for before, after in zip(original["items"], healed["items"], strict=True):
            assert before["id"] == after["id"] and before["matrix"] == after["matrix"]
        assert sha(source_file) == request["sha256"]

    def artifact(manifest, name):
        path = stage / "v2" / manifest["handle"].split(".")[0] / name
        if sha(path) != manifest["sha256"][name]:
            raise ValueError(f"{name} differs from its MCP manifest")
        return path

    repaired = artifact(healed, "assembly.step")
    independent = gmsh_readback(source_file, repaired)
    assert (independent["source"]["solids"], independent["repaired"]["solids"]) == (1, 3)
    volumes = cq.importers.importStep(str(repaired)).solids().vals()
    assert abs(sum(s.Volume() for s in volumes) - independent["repaired"]["volume_mm3"]) < 1e-5
    details = json.loads(artifact(healed, "repair-report.json").read_text())
    attempts = json.loads(artifact(blocked, "repair-report.json").read_text())
    result = {
        "gap_mm": GAP_MM,
        "before": compact(original) | {"run": original["handle"].split(".")[0]},
        "after": compact(healed) | {"run": healed["handle"].split(".")[0]},
        "blocked": attempts,
        "issue": issue,
        "repair": details,
        "reopened": compact(reopened),
        "gmsh_readback": independent,
    }
    evidence = out / "cad-heal-evidence.json"
    evidence.write_text(json.dumps(result, indent=2) + "\n")
    repaired_output = out / "fixture-repaired.step"
    repaired_output.write_bytes(repaired.read_bytes())
    with ZipFile(out / "cad-heal-fixture.zip", "w", ZIP_DEFLATED) as bundle:
        bundle.write(source_file, source_file.name)
        bundle.write(repaired_output, repaired_output.name)
        bundle.write(evidence, evidence.name)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--app")
    args = parser.parse_args()
    evidence = asyncio.run(demo(args.output.resolve(), args.app))
    print(json.dumps(evidence["gmsh_readback"]))
