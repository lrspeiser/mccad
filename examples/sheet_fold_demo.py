"""Design a four-bend guard, repair an interference, and check both sheet layouts."""

import argparse
import asyncio
import json
import math
import subprocess
from importlib.util import find_spec
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq

from examples.mechanical_gate import restore
from examples.project_setup import verified_file
from examples.project_transfer import workspace
from examples.viewer_review import compact

PROJECT = "folded-electronics-guard"
ANGLES = (90, -90, -90, 90)
HOLES = (
    (1, 10, 10, 2.5),
    (1, 10, 30, 2.5),
    (2, 7, 12, 2.0),
    (3, 15, 20, 3.0),
    (5, 10, 10, 2.5),
    (5, 10, 30, 2.5),
)


def fixture():
    guard = {
        "op": "sheet_fold",
        "width": 40,
        "thickness": 1.5,
        "flanges": [{"length": length} for length in (20, 14, 46, 14, 20)],
        "bends": [{"angle_deg": angle, "k_factor": 0.42, "inside_radius": 3} for angle in ANGLES],
        "holes": [
            {"flange": flange, "offset": offset, "across": across, "radius": radius}
            for flange, offset, across, radius in HOLES
        ],
    }
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "guard": guard,
                "envelope": {"op": "box", "origin": [0, 0, 0], "size": [32, 26, 23.5]},
            },
            "parts": {
                "guard": {"body": "guard", "density_kg_m3": 2700},
                "envelope": {"body": "envelope", "density_kg_m3": 1000},
            },
            "occurrences": {
                "guard": {"part": "guard", "origin": [0, 0, 0]},
                "component": {"part": "envelope", "origin": [34, 48, 0]},
            },
        },
    }


def node_dxf(path, module, flat):
    result = subprocess.run(
        [
            "node",
            "-e",
            (
                "const fs=require('node:fs'); const DxfParser=require(process.argv[1]);"
                "const parsed=new DxfParser().parseSync(fs.readFileSync(process.argv[2], 'utf8'));"
                "console.log(JSON.stringify({units:parsed.header.$INSUNITS,entities:parsed.entities}));"
            ),
            str(module.resolve()),
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    read = json.loads(result.stdout)
    entities = read["entities"]
    outline = [row for row in entities if row["type"] == "LWPOLYLINE"]
    lines = [row for row in entities if row["type"] == "LINE"]
    holes = [row for row in entities if row["type"] == "CIRCLE"]
    assert read["units"] == 4 and len(outline) == 1 and outline[0]["shape"]
    assert outline[0]["layer"] == "CUT"
    length, width = flat["flat_length_mm"], flat["width_mm"]
    assert [(v["x"], v["y"]) for v in outline[0]["vertices"]] == [
        (0, 0),
        (length, 0),
        (length, width),
        (0, width),
    ]
    assert len(lines) + len(holes) + len(outline) == len(entities)
    for line, expected in zip(lines, flat["bends"], strict=True):
        assert line["layer"] == expected["layer"]
        assert [(v["x"], v["y"]) for v in line["vertices"]] == [
            (expected["line_x_mm"], 0),
            (expected["line_x_mm"], width),
        ]
    for hole, expected in zip(holes, flat["holes"], strict=True):
        assert hole["layer"] == "CUT"
        assert (hole["center"]["x"], hole["center"]["y"], hole["radius"]) == (
            expected["x_mm"],
            expected["y_mm"],
            expected["radius_mm"],
        )
    return {"parser": "dxf-parser", "units": "mm", "bends": len(lines), "holes": len(holes)}


def check_flat(out, artifact, straight_lengths):
    flat = json.loads(verified_file(out, artifact, "flat-patterns.json").read_text())["parts"][0]
    allowance = math.pi * (3 + 0.42 * 1.5) / 2
    length = sum(straight_lengths) + 4 * allowance
    area_removed = sum(math.pi * radius**2 for _, _, _, radius in HOLES)
    folded_volume = (40 * (sum(straight_lengths) + math.tau * 3.75) - area_removed) * 1.5
    flat_volume = (40 * length - area_removed) * 1.5
    assert math.isclose(flat["flat_length_mm"], length, abs_tol=1e-9)
    assert [bend["angle_deg"] for bend in flat["bends"]] == list(ANGLES)
    for i, (bend, angle) in enumerate(zip(flat["bends"], ANGLES, strict=True), start=1):
        center = sum(straight_lengths[:i]) + (i - 0.5) * allowance
        assert math.isclose(bend["line_x_mm"], center, abs_tol=1e-9)
        assert bend["layer"] == ("BEND_UP" if angle > 0 else "BEND_DOWN")
    for row, (flange, offset, across, radius) in zip(flat["holes"], HOLES, strict=True):
        x = sum(straight_lengths[: flange - 1]) + (flange - 1) * allowance + offset
        assert (row["flange"], row["y_mm"], row["radius_mm"]) == (flange, across, radius)
        assert math.isclose(row["x_mm"], x, abs_tol=1e-9)

    for filename, expected in (
        (flat["flat_step"], flat_volume),
        ("part-guard.step", folded_volume),
    ):
        solids = (
            cq.importers.importStep(str(verified_file(out, artifact, filename))).solids().vals()
        )
        assert len(solids) == 1 and solids[0].isValid()
        assert math.isclose(solids[0].Volume(), expected, rel_tol=1e-7)
    return flat, {"folded_mm3": folded_volume, "flat_mm3": flat_volume}


async def replay(out, dxf_module=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace")
    async with workspace(out, None) as call:

        async def preview(key, **request):
            return await call("change_preview", {"project": PROJECT, "key": key, **request})

        async def accept(option):
            return await call(
                "change_commit",
                {"project": PROJECT, "revision": option["revision"], "preview": option["handle"]},
            )

        empty = await call("project_create", {"project": PROJECT, "key": "empty"})
        first = await preview("fold-guard", base=empty["revision"], source=fixture())
        first_pin = (await accept(first))["revision"]
        place = {"op": "occurrence.place", "id": "component", "origin_mm": [34, 7, 0]}
        failed = await preview("insert-envelope", base=first_pin, operations=[place])
        assert not failed["can_commit"] and failed["interference_count"] == 1
        issue = failed["issues"][0]
        assert issue["code"] == "SOLID_INTERFERENCE" and set(issue["occurrences"]) == {
            "component",
            "guard",
        }
        edits = [
            {
                "op": "feature.dimension",
                "id": "guard",
                "section": i,
                "dimension": "flange_length",
                "value": {"value": 19, "unit": "mm"},
            }
            for i in (2, 4)
        ]
        fixed = await preview("increase-height", base=first_pin, operations=[place, *edits])
        assert fixed["can_commit"] and fixed["interference_count"] == 0
        final = await accept(fixed)
        pin = {"project": PROJECT, "revision": final["revision"]}
        fit = await call(
            "assembly_check_fit",
            pin | {"pairs": [{"first": "component", "second": "guard", "minimum_mm": 2.5}]},
        )
        clearance = fit["fit"]["pairs"][0]
        assert clearance["passed"] and math.isclose(clearance["distance_mm"], 3, abs_tol=1e-6)
        assert clearance["common_volume_mm3"] == 0
        tree = await call("model_tree", pin)
        guard = next(row for row in tree["nodes"] if row["id"] == "feature.guard")
        controls = {(row["name"], row.get("section")): row["value"] for row in guard["dimensions"]}
        assert [controls["flange_length", i] for i in (2, 4)] == [19, 19]
        assert controls["bend_angle_deg", 2] == -90 and controls["hole_radius", 4] == 3
        exported = await call("revision_build", pin)
        editable = await call("project_bundle", pin)
        drawing_request = {
            "source": {"kind": "native", **pin},
            "sheets": [
                {"target": "assembly", "title": "Guard and component clearance"},
                {
                    "target": "part",
                    "part": "guard",
                    "title": "Folded sheet guard",
                    "checks": [
                        {"axis": axis, "nominal_mm": value, "tolerance_mm": 0.01}
                        for axis, value in (("x", 101), ("y", 40), ("z", 28))
                    ],
                    "section": {"axis": "y", "at_mm": 5},
                    "notes": [
                        "1.5 mm sheet. Four bends with 3 mm inside radius.",
                        "See the flat DXF and bend table for cut locations and bend directions.",
                    ],
                },
            ],
        }
        drawing_plan = await call("drawing_plan", drawing_request)
        assert drawing_plan["span_checks_passed"]
        drawing = await call(
            "drawing_generate", drawing_request | {"planned_sha256": drawing_plan["plan_sha256"]}
        )
        assert drawing["drawings"]["span_checks_passed"]

    first_flat, _ = check_flat(out, first, (20, 14, 46, 14, 20))
    flat, expected = check_flat(out, exported, (20, 19, 46, 19, 20))
    imported = await restore(
        out / "reopened", verified_file(out, editable, editable["name"]), PROJECT, final["revision"]
    )
    readers = {}
    if dxf_module:
        dxf = verified_file(out, exported, flat["flat_file"])
        readers["dxf"] = node_dxf(dxf, dxf_module, flat)
    if find_spec("gmsh"):
        from examples.cad_heal_demo import gmsh_readback

        readers["step"] = gmsh_readback(
            verified_file(out, exported, "part-guard.step"),
            verified_file(out, exported, flat["flat_step"]),
        )
        for tag, form in (("source", "folded_mm3"), ("repaired", "flat_mm3")):
            observed = readers["step"][tag]
            assert observed["solids"] == 1
            assert math.isclose(observed["volume_mm3"], expected[form], rel_tol=1e-7)

    evidence = {
        "first": compact(first),
        "failed": compact(failed),
        "fixed": compact(fixed),
        "exported": compact(exported),
        "project": compact(editable),
        "drawing": compact(drawing),
        "first_flat": first_flat,
        "flat": flat,
        "clearance": clearance,
        "volumes_mm3": expected,
        "independent_readback": readers,
        "offline_restore": imported,
    }
    (out / "sheet-fold-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return evidence


def bundle(out, destination, evidence):
    exported, editable = evidence["exported"], evidence["project"]
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for name in (
            "assembly.step",
            "assembly.glb",
            "part-guard.step",
            "part-envelope.step",
            "flat-guard.step",
            "flat-guard.dxf",
            "flat-guard-bends.csv",
            "flat-patterns.json",
            "source.json",
            "plan.json",
            "provenance.json",
        ):
            archive.write(verified_file(out, exported, name), name)
        for name in ("drawing.pdf", "drawing-report.json"):
            archive.write(verified_file(out, evidence["drawing"], name), name)
        archive.write(
            verified_file(out, editable, editable["name"]), "folded-electronics-guard.mccad"
        )
        archive.write(out / "sheet-fold-evidence.json", "sheet-fold-evidence.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--dxf-parser", type=Path)
    parser.add_argument("--zip", type=Path)
    args = parser.parse_args()
    evidence = asyncio.run(replay(args.workspace, args.dxf_parser))
    if args.zip:
        bundle(args.workspace, args.zip, evidence)
    print(evidence["clearance"], evidence["flat"]["flat_length_mm"])
