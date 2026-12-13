"""Build five formed features, diagnose a seat collision and verify editable exports."""

import argparse
import asyncio
import json
import math
from importlib.util import find_spec
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq

from examples.project_setup import verified_file
from examples.project_transfer import workspace
from examples.viewer_review import compact

PROJECT = "probe-seat-fixture"


def fixture():
    features = {
        "base": {
            "op": "draft_extrude",
            "profile": [[0, 0], [80, 0], [80, 52], [0, 52]],
            "z": 0,
            "height": 8,
            "taper_deg": 4,
        },
        "seat": {
            "op": "revolve",
            "origin": [0, 0, 0],
            "angle_deg": 360,
            "profile": [[4, 0], [12, 0], [12, 3], [9, 3], [9, 8], [4, 8]],
        },
        "guide": {
            "op": "loft",
            "ruled": True,
            "sections": [
                {"kind": "circle", "z": 0, "center": [0, 0], "radius": 4.5},
                {"kind": "circle", "z": 8, "center": [0, 0], "radius": 4.5},
                {"kind": "circle", "z": 16, "center": [0, 0], "radius": 7},
            ],
        },
        "tube": {
            "op": "sweep",
            "start": [0, 0, 0],
            "radius": 2.5,
            "inner_radius": 1.6,
            "path": [
                {"kind": "line", "end": [12, 0, 0]},
                {"kind": "arc", "via": [18, 2, 0], "end": [22, 10, 0]},
                {"kind": "line", "end": [22, 22, 0]},
            ],
        },
        "tab": {
            "op": "sheet_bend",
            "width": 20,
            "thickness": 1.5,
            "inside_radius": 2.5,
            "first_flange": 18,
            "second_flange": 12,
            "angle_deg": 90,
            "k_factor": 0.42,
        },
    }
    placements = {
        "base": [0, 0, 0],
        "seat": [27, 22, 8],
        "guide": [27, 22, 27],
        "tube": [52, 14, 12],
        "tab": [30, 36, 8],
    }
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": {name: {"body": name, "density_kg_m3": 2700} for name in features},
            "occurrences": {
                name: {"part": name, "origin": xyz} for name, xyz in placements.items()
            },
        },
    }


def checked_volumes(workspace, export):
    taper = math.tan(math.radians(4))
    expected = {
        "base": 80 * 52 * 8 - (80 + 52) * taper * 8**2 + 4 / 3 * taper**2 * 8**3,
        "seat": math.pi * ((12**2 - 4**2) * 3 + (9**2 - 4**2) * 5),
        "guide": math.pi * (3.75**2 * 8 + 8 / 3 * (3.75**2 + 3.75 * 7 + 7**2)),
        "tube": math.pi * (2.5**2 - 1.6**2) * (24 + 5 * math.pi),
        "tab": 20 * 1.5 * (18 + 12 + math.pi / 2 * (2.5 + 1.5 / 2)),
    }
    readback = {}
    for name, analytic in expected.items():
        path = verified_file(workspace, export, f"part-{name}.step")
        solids = cq.importers.importStep(str(path)).solids().vals()
        assert len(solids) == 1 and solids[0].isValid()
        measured = solids[0].Volume()
        assert math.isclose(measured, analytic, rel_tol=5e-7), (name, measured, analytic)
        readback[name] = {"analytic_mm3": analytic, "step_mm3": measured}
    return readback


async def replay(out, app=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace")
    async with workspace(out, app) as call:

        async def preview(key, **request):
            return await call("change_preview", {"project": PROJECT, "key": key, **request})

        async def accept(option):
            return await call(
                "change_commit",
                {"project": PROJECT, "revision": option["revision"], "preview": option["handle"]},
            )

        blank = await call("project_create", {"project": PROJECT, "key": "blank"})
        built = await preview("first-solids", base=blank["revision"], source=fixture())
        base = (await accept(built))["revision"]
        place = {"op": "occurrence.place", "id": "guide", "origin_mm": [27, 22, 8]}
        blocked = await preview("seat-oversize", base=base, operations=[place])
        assert len(blocked["issues"]) == 1 and not blocked["can_commit"]
        clash = blocked["issues"][0]
        assert set(clash["occurrences"]) == {"seat", "guide"}
        edits = [
            {
                "op": "feature.dimension",
                "id": "guide",
                "section": i,
                "dimension": "radius",
                "value": {"value": 3.75, "unit": "mm"},
            }
            for i in (1, 2)
        ]
        repaired = await preview("seat-fit", base=base, operations=[place, *edits])
        assert repaired["can_commit"] and "feature.guide" in repaired["changed"]
        accepted = await accept(repaired)
        pin = {"project": PROJECT, "revision": accepted["revision"]}
        fit = await call(
            "assembly_check_fit",
            pin | {"pairs": [{"first": "seat", "second": "guide", "minimum_mm": 0.2}]},
        )
        clearance = fit["fit"]["pairs"][0]
        expected_clearance = 0.25 / math.hypot(1, (7 - 3.75) / 8)
        assert clearance["passed"] and math.isclose(
            clearance["distance_mm"], expected_clearance, abs_tol=1e-6
        )
        assert not clearance["common_volume_mm3"]
        exported = await call("revision_build", pin)
        editable = await call("project_bundle", pin)
        if app:
            comparison = await call(
                "viewer_compare",
                {
                    "baseline": {"kind": "bundle", "handle": blocked["handle"]},
                    "candidate": {"kind": "bundle", "handle": repaired["handle"]},
                },
            )
            assert comparison["difference"]["changes"] == [
                {"occurrence": "guide", "changes": ["definition"]}
            ]
    assembly = verified_file(out, exported, "assembly.step")
    flats = json.loads(verified_file(out, exported, "flat-patterns.json").read_text())
    independent = None
    if find_spec("gmsh"):
        from examples.cad_heal_demo import gmsh_readback

        independent = gmsh_readback(verified_file(out, built, "assembly.step"), assembly)
        assert independent["repaired"]["solids"] == 5
    trace = {
        "blank": blank,
        "built": compact(built),
        "blocked": compact(blocked),
        "repaired": compact(repaired),
        "exported": compact(exported),
        "project": compact(editable),
        "clearance": clearance,
        "radial_clearance_mm": 0.25,
        "analytic_clearance_mm": expected_clearance,
        "analytic_volumes": checked_volumes(out, exported),
        "flat_patterns": flats,
        "independent_readback": independent,
    }
    report = out / "formed-evidence.json"
    report.write_text(json.dumps(trace, indent=2) + "\n")
    with ZipFile(out / "formed-fixture.zip", "w", ZIP_DEFLATED) as archive:
        for name in (
            "assembly.step",
            "flat-tab.dxf",
            "flat-patterns.json",
            *(f"part-{i}.step" for i in fixture()["graph"]["parts"]),
        ):
            archive.write(verified_file(out, exported, name), name)
        archive.write(verified_file(out, editable, editable["name"]), "probe-seat-fixture.mccad")
        archive.write(report, report.name)
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app")
    args = parser.parse_args()
    result = asyncio.run(replay(args.workspace.resolve(), args.app))
    print(result["clearance"], result["flat_patterns"])
