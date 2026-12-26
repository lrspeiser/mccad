"""Run one development brief and two frozen comparison briefs through MCP."""

import argparse
import asyncio
import json
from hashlib import sha256
from pathlib import Path

from examples.project_transfer import workspace

FIELDS = ("span_mm", "end_load_n", "acceleration_g", "max_tip_mm", "max_mass_g")
BRIEFS = {
    "support-demo": (140, 10.16, 8, 0.075, 60),
    "support-short": (106, 7.3, 6, 0.060, 52),
    "support-long": (155, 8.8, 5, 0.093, 70),
}


async def await_result(call, job):
    for _ in range(720):
        current = await call("job_status", {"job": job})
        if current["state"] == "complete":
            return current["result"]["handle"]
        if current["state"] != "queued" and current["state"] != "running":
            raise RuntimeError(current)
        await asyncio.sleep(0.5)
    raise TimeoutError(job)


def readback(out, evidence):
    """Open each finalist from STEP and retain edges for the published replay."""
    import cadquery as cq

    for group in evidence["comparisons"].values():
        for strategy in group.values():
            for row in strategy["exact"]:
                link = row["exact"]["asset"]
                folder = out / "v2" / link["run"]
                manifest_file = folder / "manifest.json"
                assert sha256(manifest_file.read_bytes()).hexdigest() == link["manifest_sha256"]
                manifest = json.loads(manifest_file.read_text())
                path = folder / "assembly.step"
                checksum = sha256(path.read_bytes()).hexdigest()
                assert checksum == manifest["sha256"]["assembly.step"]
                solids = cq.importers.importStep(str(path)).solids().vals()
                assert len(solids) == 1 and solids[0].isValid()
                row["step_readback"] = {
                    "sha256": checksum,
                    "solids": len(solids),
                    "volume_mm3": solids[0].Volume(),
                    "edges_mm": [
                        [vertex.toTuple() for vertex in edge.Vertices()]
                        for edge in solids[0].Edges()
                    ],
                }
    (out / "search-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")


async def compare(out, executable=None):
    jobs = {}
    async with workspace(out, executable) as call:
        for project, inputs in BRIEFS.items():
            for strategy in ("ranked", "uniform"):
                design = await call(
                    "study_define",
                    {
                        "project": project,
                        "requirement": {
                            "kind": "support_load.v1",
                            **dict(zip(FIELDS, inputs, strict=True)),
                        },
                        "strategy": strategy,
                        "seed": 13,
                        "screen_budget": 512,
                        "trial_budget": 3,
                        "parallel_trials": 3,
                    },
                )
                job = await call("study_submit", {"definition": design["handle"]})
                jobs[project, strategy] = job["job"]

    # Reconnect so that job completion does not depend on the original MCP process.
    async with workspace(out, executable) as call:
        reports = {}
        development_handle = None
        for (project, strategy), job in jobs.items():
            handle = await await_result(call, job)
            rows = []
            offset = 0
            while offset is not None:
                page = await call(
                    "study_results",
                    {"handle": handle, "offset": offset, "limit": 100},
                )
                rows.extend(page["rows"])
                offset = page["next_offset"]
            summary = page["study"]
            if len(rows) != summary["unique"] or summary["exact_attempts"] != 3:
                raise RuntimeError(summary)
            for row in rows:
                if row["exact"]:
                    row["exact"].pop("handle", None)
            run = {
                "result": handle.split(".")[0],
                "summary": summary,
                "exact": [row for row in rows if row["exact"]],
                "frontier": [row["id"] for row in rows if row["pareto"]],
            }
            reports.setdefault(project, {})[strategy] = run
            print(project, strategy, summary["verified"], summary["chosen"], flush=True)
            if project == "support-demo" and strategy == "ranked":
                development_handle = handle
        for report in reports.values():
            assert report["ranked"]["frontier"] == report["uniform"]["frontier"]
        development = reports["support-demo"]["ranked"]
        chosen = development["summary"]["chosen"]
        assert chosen and development_handle
        preview = await call(
            "study_materialize",
            {"handle": development_handle, "candidate": chosen},
        )
        record = await call(
            "change_commit",
            {
                "project": "support-demo",
                "preview": preview["handle"],
                "revision": preview["revision"],
            },
        )
        evidence = {
            "briefs": {
                key: dict(zip(FIELDS, values, strict=True)) for key, values in BRIEFS.items()
            },
            "comparisons": reports,
            "preview": preview["handle"].split(".")[0],
            "revision": record["revision"],
        }
        readback(out, evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app", help="Optional path to the packaged Outpace executable")
    args = parser.parse_args()
    asyncio.run(compare(args.output.resolve(), args.app))
