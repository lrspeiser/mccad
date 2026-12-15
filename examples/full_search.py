"""Run and audit every eligible monitor-stand combination over real MCP."""

import asyncio
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from examples.project_transfer import workspace
from mccad.packages import sha


async def replay(out, backend="cpu"):
    brief = json.loads(Path("examples/stand/studio.json").read_text())
    brief.update(
        strategy="diverse",
        pareto_backend=backend,
        trial_budget=1024,
        screen_budget=16384,
        parallel_trials=5,
        time_budget_s=1500,
    )
    work = out / "workspace"
    out.mkdir(parents=True, exist_ok=True)
    receipt = out / "job.json"
    async with workspace(work, None) as call:
        if receipt.exists():
            stored = json.loads(receipt.read_text())
            if stored["brief"] != brief:
                raise ValueError("Use a different directory for a different brief")
            job = stored["job"]
        else:
            signed = await call("study_define", brief)
            start = await call("study_submit", {"definition": signed["handle"]})
            job = start["job"]
            receipt.write_text(json.dumps({"job": job, "brief": brief}, indent=2))
        while True:
            status = await call("job_status", {"job": job})
            if status["state"] in ("failed", "cancelled"):
                raise RuntimeError(str(status)[:400])
            if status["state"] == "complete":
                break
            await asyncio.sleep(4)
        result = status["result"]
        summary = result["study"]
        if (
            summary["budget_reached"]
            or summary["eligible"] != summary["exact_attempts"]
            or summary["worker_errors"]
        ):
            raise ValueError("Study did not finish checking every eligible combination")
        rows = []
        offset = 0
        while offset is not None:
            data = await call(
                "study_results",
                {"handle": result["handle"], "view": "all", "offset": offset, "limit": 100},
            )
            rows += data["rows"]
            offset = data["next_offset"]
        if len(rows) != summary["unique"] or len({r["id"] for r in rows}) != len(rows):
            raise ValueError("Incomplete study pages")
        (out / "candidates.json").write_text(json.dumps(rows))
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        top = await call(
            "study_materialize", {"handle": result["handle"], "candidate": summary["chosen"]}
        )
        if not top["can_commit"]:
            raise ValueError("Winning preview failed the final geometry check")
        (out / "preview.json").write_text(json.dumps(top))
    return rows, summary


def audit(out, rows, summary):
    import cadquery as cq

    solids = Counter()
    designs = set()
    exact = []
    for row in rows:
        if row["failed"]:
            if row["exact"]:
                raise ValueError("Ineligible trial received an exact build")
            continue
        trial = row["exact"]
        folder = out / "workspace" / "v2" / trial["asset"]["run"]
        step = folder / "assembly.step"
        fit = json.loads((folder / "fit.json").read_bytes())
        if (
            sha(folder / "manifest.json") != trial["asset"]["manifest_sha256"]
            or sha(step) != fit["assembly_step_sha256"]
        ):
            raise ValueError("Changed STEP or trial manifest")
        model = cq.importers.importStep(str(step)).solids().vals()
        if len(model) != 3 or not all(s.isValid() for s in model):
            raise ValueError("Invalid reopened assembly")
        p = row["parameters"]
        designs.add(tuple(sorted((k, v) for k, v in p.items() if k != "wood")))
        solids[row["architecture"]] += len(model)
        exact.append(
            dict(
                candidate=row["id"],
                state=trial["state"],
                **p,
                loaded_gap_mm=fit["loaded_gap_mm"],
                sag_mm=fit["sag_mm"],
                mass_g=row["objectives"]["mass_g"],
                frontier=row["id"] in summary["verified_frontier"],
                step_sha256=sha(step),
            )
        )
    with (out / "verified.csv").open("w", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(exact[0]))
        writer.writeheader()
        writer.writerows(exact)
    report = {
        "unique_shapes": len(designs),
        "valid_reopened_solids": sum(solids.values()),
        "by_style": solids,
        "exact_trials": len(exact),
        "passed": sum(x["state"] == "passed" for x in exact),
    }
    (out / "audit.json").write_text(json.dumps(report, indent=2))
    print(report)


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    audit(path, *asyncio.run(replay(path, sys.argv[2] if len(sys.argv) > 2 else "cpu")))
