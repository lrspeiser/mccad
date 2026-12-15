"""Search 300 mounting patterns with the same spacing constraints on two pocket profiles."""

import argparse
import asyncio
import csv
import json
from pathlib import Path

from examples.engineering_inspection import inspection_plan
from examples.engineering_profile import loop, tray
from examples.project_transfer import workspace
from mccad.material_data import ALUMINUM, MaterialLock, MaterialPlan


def pattern():
    def target(k, d):
        return {"op": "sketch.dimension", "id": k, "dimension": d}

    return [
        target("c", "x")
        | {
            "linked": [target("d", "x")],
            "values_mm": [86 + i * 0.5 for i in range(15)],
            "target_mm": 86,
            "scale_mm": 1,
        },
        target("a", "y")
        | {
            "linked": [
                target("c", "y"),
                *[target(k, "y") | {"mirror": True, "offset_mm": 64} for k in "bd"],
            ],
            "values_mm": list(range(11, 21)),
            "target_mm": 14,
            "scale_mm": 1,
        },
    ]


async def run(out, *, mating=False, mill=False, executable=None):
    async with workspace(out / "workspace", executable) as call:
        square = tray()
        square["openings"]["recess"] = loop(x=18, y=12, width=64, depth=40) | {"floor_mm": 3}
        templates = {
            k: (await call("profile_compose", profile))["source"]
            for k, profile in [("arcs", tray()), ("square", square)]
        }
        material = MaterialPlan(parts={"plate": MaterialLock(material=ALUMINUM)}).model_dump()
        config = {
            "project": "sensor-tray",
            "strategy": "coverage",
            "trial_budget": 300,
            "parallel_trials": 5,
            "time_budget_s": 900,
            "requirement": {
                "kind": "native_grid.v1",
                "preferred_wall_mm": 3,
                "templates": templates,
                "materials": dict.fromkeys(templates, material),
                "axes": pattern(),
                "max_mass_g": 150,
            },
        }
        if mill:
            config["requirement"]["cutter_diameters_mm"] = {"plate": 5}
        if mating:
            config["requirement"]["opening_checks"] = {
                "plate": inspection_plan()["sheets"][1]["opening_checks"]
            }
        path = out / "job.json"
        if path.is_file():
            if json.loads((out / "definition.json").read_text()) != config:
                raise ValueError("Select a fresh folder for a different study")
            job = json.loads(path.read_text())
        else:
            (out / "definition.json").write_text(json.dumps(config, indent=2))
            definition = await call("study_define", config)
            job = await call("study_submit", {"definition": definition["handle"]})
            path.write_text(json.dumps({"job": job["job"]}))
        while True:
            state = await call("job_status", {"job": job["job"]})
            print(state["state"], state.get("completed"), flush=True)
            if state["state"] in ["cancelled", "failed"]:
                raise RuntimeError(str(state)[:500])
            if state["state"] == "complete":
                break
            await asyncio.sleep(3)
        result = state["result"]
        summary = result["study"]
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        print(summary, flush=True)
        rows = []
        for i in range(0, 300, 100):
            page = await call(
                "study_results",
                {"handle": result["handle"], "view": "all", "offset": i, "limit": 100},
            )
            rows.extend(page["rows"])
        assert len(rows) == summary["exact_attempts"] == 300 and summary["worker_errors"] == 0
        with (out / "alternatives.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "id",
                    "profile",
                    "right_x_mm",
                    "lower_y_mm",
                    "upper_y_mm",
                    "minimum_wall_mm",
                    "mass_g",
                    "status",
                    *(["mating_pattern_passed"] if mating else []),
                    *(["cutter_access_passed"] if mill else []),
                ]
            )
            for row in rows:
                x, y = row["parameters"]["values_mm"]
                exact = row["exact"]
                gap = next(
                    v["actual"] for v in exact["verification"] if v["metric"] == "wall_mm.plate"
                )
                if mating:
                    interface = [
                        v
                        for v in exact["verification"]
                        if v["metric"].startswith(("opening_failures.", "unassigned_openings."))
                    ]
                    assert len(interface) == 2
                    fits = all(v["passed"] for v in interface)
                    assert fits == (x == 91 and y == 14)
                else:
                    fits = True
                reachable = True
                if mill:
                    result = next(
                        v
                        for v in exact["verification"]
                        if v["metric"] == "cutter_access_failed.plate"
                    )
                    reachable = result["passed"]
                    assert reachable == (row["architecture"] == "arcs")
                assert (exact["state"] == "passed") == (gap >= 2 and fits and reachable)
                writer.writerow(
                    [
                        row["id"],
                        row["architecture"],
                        x,
                        y,
                        64 - y,
                        gap,
                        exact["mass_g"],
                        exact["state"],
                        *([fits] if mating else []),
                        *([reachable] if mill else []),
                    ]
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--mating",
        action="store_true",
        help="Apply the independent mating pattern in each CAD trial.",
    )
    parser.add_argument(
        "--mill",
        action="store_true",
        help="Require access by a round 5 mm cutter at the top of each opening.",
    )
    parser.add_argument("--executable")
    args = parser.parse_args()
    asyncio.run(
        run(args.out.resolve(), mating=args.mating, mill=args.mill, executable=args.executable)
    )
