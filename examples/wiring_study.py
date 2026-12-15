"""Search 300 slide locations against the stored DC harness and travel requirements."""

import argparse
import asyncio
import csv
import json
import shutil
from collections import Counter
from pathlib import Path

from examples.branched_wiring import blocks
from examples.project_transfer import workspace


async def run(out, exe=None):
    root = out / "workspace"
    async with workspace(root, exe) as call:
        project = "cable-travel"
        accepted = await call("project_open", {"project": project})
        assert accepted["metadata"]["design_checks"]["wiring"]
        trial = {
            "project": project,
            "base": accepted["revision"],
            "trial_budget": 300,
            "parallel_trials": 4,
            "time_budget_s": 1200,
            "strategy": "coverage",
            "requirement": {
                "kind": "native_grid.v1",
                "templates": {"slide_travel": blocks()},
                "max_mass_g": 100,
                "axes": [
                    {
                        "op": "placement",
                        "id": "slide",
                        "dimension": "x",
                        "values_mm": [round(74.3 + 4 * i, 1) for i in range(15)],
                        "target_mm": 78.3,
                        "scale_mm": 4,
                    },
                    {
                        "op": "placement",
                        "id": "slide",
                        "dimension": "y",
                        "values_mm": [round(-21.6 + 2 * i, 1) for i in range(20)],
                        "target_mm": -1.6,
                        "scale_mm": 2,
                    },
                ],
            },
        }
        path = out / "search-request.json"
        if path.exists():
            assert json.loads(path.read_text()) == trial
            job = json.loads((out / "search-job.json").read_text())
        else:
            definition = await call("study_define", trial)
            submitted = await call("study_submit", {"definition": definition["handle"]})
            job = {"job": submitted["job"]}
            path.write_text(json.dumps(trial, indent=2))
            (out / "search-job.json").write_text(json.dumps(job))
        while True:
            status = await call("job_status", job)
            print(status["state"], status.get("completed"), flush=True)
            if status["state"] == "complete":
                break
            if status["state"] in ("failed", "cancelled"):
                raise RuntimeError(str(status)[:450])
            await asyncio.sleep(5)
        result = status["result"]
        summary = result["study"]
        (out / "study.json").write_text(json.dumps(summary, indent=2))
        rows = []
        for offset in (0, 100, 200):
            page = await call(
                "study_results",
                {"handle": result["handle"], "view": "all", "offset": offset, "limit": 100},
            )
            rows.extend(page["rows"])
        counts = Counter()
        with (out / "slide-options.csv").open("w", newline="") as f:
            table = csv.writer(f)
            table.writerow(["id", "x_mm", "y_mm", "result", "wiring_issues", "target_error"])
            for row in rows:
                outcome = row["exact"]
                labels = " ".join(v for v in outcome.get("failed", []) if v.startswith("harness."))
                counts[labels or outcome["state"]] += 1
                table.writerow(
                    [
                        row["id"],
                        *row["parameters"]["values_mm"],
                        outcome["state"],
                        labels,
                        row["objectives"]["target_error"],
                    ]
                )
        print(counts, summary["chosen"], summary["worker_errors"], flush=True)
        assert (
            len(rows) == summary["exact_attempts"] == 300
            and summary["worker_errors"] == 0
            and 0 < summary["verified"] < 300
        )
        winner = await call(
            "study_materialize", {"handle": result["handle"], "candidate": summary["chosen"]}
        )
        assert winner["can_commit"] and winner["design_checks"]["passed"]
        for name in (
            "wired.step",
            "wired.glb",
            "wiring.json",
            "wire-cut.csv",
            "design-checks.json",
        ):
            shutil.copyfile(root / "v2" / winner["run"] / name, out / ("selected-" + name))
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--executable")
    args = parser.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
