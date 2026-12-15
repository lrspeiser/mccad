"""Search 300 mounting patterns with the same spacing constraints on two pocket profiles."""

import asyncio
import csv
import json
import sys
from pathlib import Path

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


async def run(out):
    async with workspace(out / "workspace", None) as call:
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
                ]
            )
            for row in rows:
                x, y = row["parameters"]["values_mm"]
                exact = row["exact"]
                gap = next(
                    v["actual"] for v in exact["verification"] if v["metric"] == "wall_mm.plate"
                )
                assert (exact["state"] == "passed") == (gap >= 2)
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
                    ]
                )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]).resolve()))
