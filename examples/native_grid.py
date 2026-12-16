"""Exercise two supplied fixture graphs and their placements over MCP."""

import asyncio
import csv
import json
import sys
from pathlib import Path

from examples.project_transfer import fixture, workspace
from mccad.material_data import ALUMINUM, MaterialLock, MaterialPlan


def request():
    pair = fixture()
    three = fixture()
    g = three["graph"]
    g["features"]["third"] = {"op": "cylinder", "origin": [24, 18, -1], "radius": 4, "height": 10}
    g["features"]["lightened"] = {"op": "cut", "stock": "finished", "tool": "third"}
    g["parts"]["plate"]["body"] = "lightened"

    def axis(name, dim, low, count, step, target):
        return {
            "op": "placement" if name == "rear" else "sketch.dimension",
            "id": name,
            "dimension": dim,
            "values_mm": [low + i * step for i in range(count)],
            "target_mm": target,
            "scale_mm": step,
        }

    return {
        "project": "sensor-study",
        "strategy": "coverage",
        "trial_budget": 640,
        "parallel_trials": 5,
        "time_budget_s": 1200,
        "requirement": {
            "kind": "native_grid.v1",
            "max_mass_g": 80,
            "templates": {"two_hole": pair, "three_hole": three},
            "materials": {
                name: MaterialPlan(parts={"plate": MaterialLock(material=ALUMINUM)}).model_dump()
                for name in ["two_hole", "three_hole"]
            },
            "axes": [
                axis("outline", "width", 42, 8, 2, 48),
                axis("outline", "depth", 30, 4, 3, 36),
                axis("rear", "x", 44, 10, 2, 54),
            ],
            "gaps": [{"first": "front", "second": "rear", "minimum_mm": 4}],
        },
    }


async def run(out, executable=None):
    out.mkdir(parents=True, exist_ok=True)
    config = request()
    (out / "definition.json").write_text(json.dumps(config, indent=2))
    async with workspace(out / "workspace", executable) as call:
        study = await call("study_define", config)
        job = await call("study_submit", {"definition": study["handle"]})
        while True:
            event = await call("job_status", {"job": job["job"]})
            if event["state"] in ("failed", "cancelled"):
                raise RuntimeError(str(event)[:600])
            if event["state"] == "complete":
                break
            await asyncio.sleep(2)
        result = event["result"]
        report = result["study"]
        (out / "summary.json").write_text(json.dumps(report, indent=2))
        rows = []
        cursor = 0
        while cursor is not None:
            page = await call(
                "study_results",
                {"handle": result["handle"], "view": "all", "offset": cursor, "limit": 100},
            )
            rows.extend(page["rows"])
            cursor = page["next_offset"]
        if report["worker_errors"] or len(rows) != 640 or report["exact_attempts"] != len(rows):
            raise ValueError(
                str(
                    next(
                        (
                            r
                            for r in rows
                            if not r["exact"] or r["exact"]["state"] == "worker_error"
                        ),
                        report,
                    )
                )[:800]
            )
        with (out / "grid.csv").open("w", newline="") as fp:
            csvout = csv.writer(fp)
            csvout.writerow(
                [
                    "id",
                    "template",
                    "width_mm",
                    "depth_mm",
                    "rear_x_mm",
                    "gap_mm",
                    "mass_g",
                    "state",
                    "failed",
                    "run",
                ]
            )
            for r in rows:
                exact = r["exact"]
                x, y, rear = r["parameters"]["values_mm"]
                gap = next(
                    v["actual"] for v in exact["verification"] if v["metric"].startswith("gap_mm")
                )
                if abs(max(0, rear - x) - gap) > 1e-5:
                    raise ValueError("Gap disagrees with the analytic fixture check")
                csvout.writerow(
                    [
                        r["id"],
                        r["architecture"],
                        x,
                        y,
                        rear,
                        gap,
                        exact["mass_g"],
                        exact["state"],
                        "|".join(exact["failed"]),
                        exact["asset"]["run"],
                    ]
                )
        proposal = await call(
            "study_materialize", {"handle": result["handle"], "candidate": report["chosen"]}
        )
        if not proposal["can_commit"]:
            raise ValueError("Selected fixture failed to rebuild")
        (out / "preview.json").write_text(json.dumps(proposal))
        print(
            {
                k: report[k]
                for k in (
                    "screened",
                    "verified",
                    "worker_errors",
                    "verified_by_architecture",
                    "elapsed_s",
                    "chosen",
                )
            }
        )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv) > 2 else None))
