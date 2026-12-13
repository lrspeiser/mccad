"""Author a fixture arm, check two meshes, and revise its thickness through MCP."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.project_transfer import workspace

PROJECT = "cantilever-fixture-arm"
LENGTH = 120
WIDTH = 30
YOUNG = 69000
FORCE = 80


def arm(thickness):
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "blank": {
                    "op": "box",
                    "origin": [0, -WIDTH / 2, -thickness / 2],
                    "size": [LENGTH, WIDTH, thickness],
                }
            },
            "parts": {"fixture_arm": {"body": "blank", "density_kg_m3": 2700}},
            "occurrences": {"fixture_arm": {"part": "fixture_arm", "origin": [0, 0, 0]}},
        },
    }


def analysis(revision):
    return {
        "source": {"kind": "native", "project": PROJECT, "revision": revision},
        "occurrence": "fixture_arm",
        "material": {
            "name": "Aluminum benchmark",
            "young_mpa": YOUNG,
            "poisson": 0.33,
            "density_kg_m3": 2700,
            "basis": "Illustrative nominal isotropic material for the benchmark.",
        },
        "regions": {
            "clamp": {"point_mm": [0, 0, 0], "outward": [-1, 0, 0]},
            "tip": {"point_mm": [LENGTH, 0, 0], "outward": [1, 0, 0]},
        },
        "supports": [{"region": "clamp"}],
        "loads": [
            {
                "id": "payload",
                "actions": [{"kind": "force", "region": "tip", "vector_n": [0, 0, -FORCE]}],
                "max_displacement_mm": 0.3,
            },
            {
                "id": "self_weight",
                "body_acceleration_m_s2": [0, 0, -9.80665],
                "max_displacement_mm": 0.3,
            },
        ],
        "mesh": {"coarse_mm": 7, "fine_mm": 4.5},
        "display_scale": 14,
    }


def closed_form(thickness, payload=FORCE):
    return payload * LENGTH**3 / (3 * YOUNG * WIDTH * thickness**3 / 12)


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")

    async with workspace(out, str(executable) if executable else None) as call:

        async def design(key, thickness, base=None):
            inputs = {"project": PROJECT, "key": key, "source": arm(thickness)}
            if base:
                inputs["base"] = base
            trial = await call("change_preview", inputs)
            accepted = await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": trial["handle"],
                    "revision": trial["revision"],
                },
            )
            return trial, accepted["revision"]

        async def solve(revision):
            plan = await call("analysis_case_plan", analysis(revision))
            run = await call("analysis_run", {"plan": plan["handle"]})
            case = await call("analysis_result", {"handle": run["handle"], "load": "payload"})
            return plan, run, case["loads"][0]

        first, a = await design("thin-arm", 6)
        plan_a, result_a, report_a = await solve(a)
        assert report_a["status"] == "over_limit"
        thicker, b = await design("thick-arm", 12, a)
        plan_b, result_b, report_b = await solve(b)
        assert report_b["status"] == "within_limits"

    trace = {
        "initial_model": first,
        "initial_plan": plan_a,
        "initial": result_a,
        "revised_model": thicker,
        "revised_plan": plan_b,
        "revised": result_b,
        "initial_payload": report_a,
        "revised_payload": report_b,
        "benchmarks_mm": {"initial": closed_form(6), "revised": closed_form(12)},
    }
    for row in trace.values():
        row.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    print(
        asyncio.run(replay(args.workspace.resolve(), args.app_executable))["revised"]["structural"]
    )
