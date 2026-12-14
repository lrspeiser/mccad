"""Design, diagnose and revise a heat spreader through the MCP server."""

import argparse
import asyncio
import json
import math
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from examples.project_setup import verified_file
from examples.project_transfer import workspace

PROJECT = "heat-spreader"
PART = "spreader"
LENGTH_MM = 60
WIDTH_MM = 20
CONDUCTIVITY = 15
AMBIENT_C = 20
FILM = 3000
POWER_W = 1
LIMIT_C = 40


def blank(thickness):
    return {
        "op": "rectangle_extrude",
        "origin": [0, -WIDTH_MM / 2, -thickness / 2],
        "size": [LENGTH_MM, WIDTH_MM],
        "height": thickness,
    }


def source(thickness):
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {"blank": blank(thickness)},
            "parts": {PART: {"body": "blank", "density_kg_m3": 7800}},
            "occurrences": {PART: {"part": PART, "origin": [0, 0, 0]}},
        },
    }


def analysis(cad, occurrence=PART):
    return {
        "source": cad,
        "occurrence": occurrence,
        "material": {
            "name": "Isotropic reference solid",
            "conductivity_w_m_k": CONDUCTIVITY,
            "basis": "Prescribed constant for verification against Fourier conduction.",
        },
        "regions": {
            "cold": {"point_mm": [0, 0, 0], "outward": [-1, 0, 0]},
            "hot": {"point_mm": [LENGTH_MM, 0, 0], "outward": [1, 0, 0]},
        },
        "boundaries": [
            {"kind": "convection", "region": "cold", "ambient_c": AMBIENT_C, "film_w_m2_k": FILM},
            {"kind": "heat_input", "region": "hot", "heat_w": POWER_W},
        ],
        "max_temperature_c": LIMIT_C,
        "mesh": {"coarse_mm": 5, "fine_mm": 3, "temperature_tolerance_c": 0.15},
    }


def closed_form(thickness):
    area = WIDTH_MM * thickness * 1e-6
    return AMBIENT_C + (POWER_W / area) * (LENGTH_MM * 1e-3 / CONDUCTIVITY + 1 / FILM)


async def replay(out):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")

    async with workspace(out, None) as call:

        async def accept(draft):
            return await call(
                "change_commit",
                {"project": PROJECT, "preview": draft["handle"], "revision": draft["revision"]},
            )

        async def solve(request):
            plan = await call("thermal_case_plan", request)
            artifact = await call("thermal_run", {"plan": plan["handle"]})
            result = await call("thermal_result", {"handle": artifact["handle"]})
            assert result["source"] == plan["thermal_plan"]["source"]
            assert result["step_sha256"] == artifact["sha256"]["analysis-part.step"]
            return plan, artifact, result

        created = await call("project_create", {"project": PROJECT, "key": "empty"})
        first_base = created["revision"]
        first = await call(
            "change_preview",
            {"project": PROJECT, "key": "thin", "base": first_base, "source": source(8)},
        )
        revision = (await accept(first))["revision"]
        cad = {"kind": "native", "project": PROJECT, "revision": revision}
        first_plan, first_run, first_result = await solve(analysis(cad))
        assert first_result["summary"]["status"] == "over_limit"
        issues = await call("issue_list", {"handle": first_run["handle"]})
        assert [(item["code"], item["occurrences"]) for item in issues["issues"]] == [
            ("THERMAL_LIMIT", [PART])
        ]

        revised = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "thicken",
                "base": revision,
                "operations": [{"op": "feature.replace", "id": "blank", "value": blank(16)}],
            },
        )
        revision = (await accept(revised))["revision"]
        cad = {"kind": "native", "project": PROJECT, "revision": revision}
        revised_plan, revised_run, revised_result = await solve(analysis(cad))
        assert revised_result["summary"]["status"] == "within_limits"
        assert (await call("issue_list", {"handle": revised_run["handle"]}))["total"] == 0
        evidence = await call(
            "evidence_add",
            {
                "source": cad,
                "scope": {"kind": "occurrence", "id": PART},
                "title": "Verified steady thermal case",
                "record": {
                    "kind": "simulation",
                    "analysis": "thermal",
                    "result": revised_run["handle"],
                },
            },
        )
        recorded = await call("evidence_read", {"handle": evidence["handle"]})
        assert recorded["record"]["assessment"]["status"] == "passed"
        assert (
            recorded["record"]["selector"]["case_sha256"]
            == revised_plan["sha256"]["analysis-case.json"]
        )

        internal = analysis(cad)
        internal["boundaries"] = [
            {"kind": "temperature", "region": name, "temperature_c": AMBIENT_C}
            for name in ("cold", "hot")
        ]
        internal["volume_heat_w"] = 2
        internal["max_temperature_c"] = None
        internal_plan, internal_run, internal_result = await solve(internal)
        assert internal_result["summary"]["status"] == "solved"

    for thickness, result in ((8, first_result), (16, revised_result)):
        assert math.isclose(
            result["fine"]["max_temperature_c"], closed_form(thickness), abs_tol=1e-6
        )
        assert math.isclose(result["fine"]["heat_balance"]["convection_out_w"], POWER_W)
    with np.load(verified_file(out, internal_run, "thermal-fine.npz")) as fields:
        length = LENGTH_MM * 1e-3
        x = fields["points_mm"][:, 0] * 1e-3
        area = WIDTH_MM * 16e-6
        q = internal["volume_heat_w"] / (length * area)
        expected = AMBIENT_C + q * x * (length - x) / (2 * CONDUCTIVITY)
        max_error = float(np.max(np.abs(expected - fields["temperature_c"])))
    assert max_error < 0.07
    assert math.isclose(internal_result["fine"]["heat_balance"]["thermostat_out_w"], 2)

    trace = {
        "initial_model": first,
        "revised_model": revised,
        "initial_plan": first_plan,
        "revised_plan": revised_plan,
        "internal_plan": internal_plan,
        "initial": first_run,
        "revised": revised_run,
        "internal": internal_run,
        "engineering_evidence": evidence,
        "initial_result": first_result,
        "revised_result": revised_result,
        "internal_result": internal_result,
        "benchmarks": {
            "initial_c": closed_form(8),
            "revised_c": closed_form(16),
            "internal_peak_c": AMBIENT_C + q * length**2 / (8 * CONDUCTIVITY),
            "internal_max_nodal_error_c": max_error,
        },
    }
    for entry in trace.values():
        entry.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


def bundle(workspace_path, destination):
    trace = json.loads((workspace_path / "trace.json").read_text())
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        archive.write(workspace_path / "trace.json", "trace.json")
        for tag in ("initial", "revised", "internal"):
            entry = trace[tag]
            for name in (
                "analysis-case.json",
                "analysis-part.step",
                "assembly.step",
                "source.json",
                "thermal-result.json",
                "thermal-field.vtu",
                "thermal-view.glb",
                "coarse.msh",
                "fine.msh",
                "thermal-coarse.npz",
                "thermal-fine.npz",
            ):
                archive.write(verified_file(workspace_path, entry, name), f"{tag}/{name}")
        archive.write(
            verified_file(workspace_path, trace["engineering_evidence"], "evidence.json"),
            "revised/engineering-evidence.json",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--zip", type=Path)
    args = parser.parse_args()
    print(asyncio.run(replay(args.workspace))["benchmarks"])
    if args.zip:
        bundle(args.workspace, args.zip)
