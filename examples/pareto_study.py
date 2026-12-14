"""Compare CPU and Metal through MCP, then adapt a display stand to a taller laptop."""

import argparse
import asyncio
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq
import numpy as np

from examples.mechanical_gate import restore
from examples.project_setup import verified_file
from examples.project_transfer import workspace
from examples.study_search import await_result
from mccad.packages import sha
from mccad.study_pareto import cpu_frontier, metal_frontier, metal_runtime

PROJECT = "display-architecture-study"


def signed_run(workspace_path, handle):
    run, fingerprint = handle["run"], handle["manifest_sha256"]
    path = workspace_path / "v2" / run / "manifest.json"
    if sha(path) != fingerprint:
        raise ValueError("Study manifest changed")
    return json.loads(path.read_text())


def actual(row, metric):
    return next(
        check["actual"] for check in row["exact"]["verification"] if check["metric"] == metric
    )


def timed(task, scores, runs=7):
    times = []
    reference = task(scores)
    for _ in range(runs):
        start = perf_counter()
        checked = task(scores)
        times.append(perf_counter() - start)
        if not np.array_equal(reference, checked):
            raise ArithmeticError("Repeated comparison changed the frontier")
    return reference, median(times)


def stage_benchmark():
    # Synthetic workload where every option makes one of two competing objectives worse.
    # The identical first two axes stress the comparison loop without changing the answer.
    count = 8192
    axis = np.arange(count, dtype=np.float64)
    scores = np.column_stack([np.ones(count), np.ones(count), axis, -axis])
    host, cpu_s = timed(cpu_frontier, scores)
    device, metal_s = timed(metal_frontier, scores)
    if not np.array_equal(host, device) or not host.all():
        raise ArithmeticError("Metal disagrees with the CPU dense frontier")
    mx, _ = metal_runtime()
    return {
        "case": "synthetic_dense_tradeoff",
        "eligible_options": count,
        "objectives": scores.shape[1],
        "warm_repetitions": 7,
        "cpu_median_s": cpu_s,
        "metal_median_s": metal_s,
        "match": True,
        "device": mx.device_info()["device_name"],
        "mlx_version": mx.__version__,
    }


async def replay(out):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    brief = json.loads(Path("examples/stand/studio.json").read_text())["requirement"]
    async with workspace(out, None) as call:

        async def study(base, requirement, backend):
            command = {
                "project": PROJECT,
                "base": base,
                "requirement": requirement,
                "strategy": "diverse",
                "screen_budget": 16_384,
                "trial_budget": 3,
                "parallel_trials": 3,
                "pareto_backend": backend,
            }
            definition = await call("study_define", command)
            entered = await call("study_submit", {"definition": definition["handle"]})
            return entered["job"]

        async def report(job):
            handle = await await_result(call, job)
            inventory = await call("artifact_manifest", {"handle": handle})
            manifest = signed_run(out, inventory)
            evidence = json.loads(verified_file(out, manifest, "study-results.json").read_text())
            page = await call("study_results", {"handle": handle, "view": "verified"})
            assert evidence["summary"]["verified"] == len(page["rows"]) == 3
            rows = {}
            for row in page["rows"]:
                row["exact"].pop("handle", None)
                asset = signed_run(out, row["exact"]["asset"])
                step = verified_file(out, asset, "assembly.step")
                solids = cq.importers.importStep(str(step)).solids().vals()
                assert len(solids) == 3 and all(solid.isValid() for solid in solids)
                row["readback"] = {
                    "solid_count": len(solids),
                    "volume_mm3": sum(solid.Volume() for solid in solids),
                }
                rows[row["id"]] = row
            assert {row["architecture"] for row in rows.values()} == {"bridge", "round", "panel"}
            return handle, {
                "result": manifest,
                "summary": evidence["summary"],
                "rows": rows,
                "frontier": evidence["pareto"],
            }

        async def accept(handle, report):
            preview = await call(
                "study_materialize",
                {"handle": handle, "candidate": report["summary"]["chosen"]},
            )
            assert preview["can_commit"]
            return await call(
                "change_commit",
                {"project": PROJECT, "preview": preview["handle"], "revision": preview["revision"]},
            )

        empty = await call("project_create", {"project": PROJECT, "key": "empty"})
        cpu_job = await study(empty["revision"], brief, "cpu")
        metal_job = await study(empty["revision"], brief, "metal")
        _, cpu = await report(cpu_job)
        metal_handle, metal = await report(metal_job)
        assert cpu["summary"]["screened"] == metal["summary"]["screened"] == 10_944
        assert (
            cpu["result"]["sha256"]["study-candidates.jsonl"]
            == metal["result"]["sha256"]["study-candidates.jsonl"]
        )
        assert cpu["frontier"] == metal["frontier"]
        assert cpu["summary"]["planned_trials"] == metal["summary"]["planned_trials"]
        for cid, exact in cpu["rows"].items():
            peer = metal["rows"][cid]
            assert exact["id"] == peer["id"] and exact["readback"] == peer["readback"]
            assert exact["exact"]["verification"] == peer["exact"]["verification"]
        accepted = await accept(metal_handle, metal)
        metal["project"] = await call(
            "project_bundle", {"project": PROJECT, "revision": accepted["revision"]}
        )

        taller = brief | {"laptop_top_mm": brief["laptop_top_mm"] + 20}
        old = metal["rows"][metal["summary"]["chosen"]]
        old_gap = actual(old, "loaded_gap_mm") - 20
        assert old_gap < brief["min_gap_mm"]
        taller_job = await study(accepted["revision"], taller, "metal")
        updated_handle, updated = await report(taller_job)
        new = updated["rows"][updated["summary"]["chosen"]]
        new_gap = actual(new, "loaded_gap_mm")
        assert new_gap >= brief["min_gap_mm"]
        revised = await accept(updated_handle, updated)
        updated["project"] = await call(
            "project_bundle", {"project": PROJECT, "revision": revised["revision"]}
        )

    for key, study_report, revision in (
        ("initial", metal, accepted["revision"]),
        ("revised", updated, revised["revision"]),
    ):
        study_report["project"].pop("handle", None)
        artifact = study_report["project"]
        study_report["offline_restore"] = await restore(
            out / ("reopen-" + key),
            verified_file(out, artifact, artifact["name"]),
            PROJECT,
            revision,
        )
    evidence = {
        "cpu": cpu,
        "metal": metal,
        "revised": updated,
        "accepted_revisions": [accepted["revision"], revised["revision"]],
        "clearance_repair": {
            "laptop_raise_mm": 20,
            "old_lift_mm": old["parameters"]["lift_mm"],
            "new_lift_mm": new["parameters"]["lift_mm"],
            "old_loaded_gap_mm": old_gap,
            "new_loaded_gap_mm": new_gap,
            "required_gap_mm": brief["min_gap_mm"],
        },
        "comparison_kernel": stage_benchmark(),
    }
    (out / "pareto-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return evidence


def bundle(out, destination, evidence):
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        archive.write(out / "pareto-evidence.json", "pareto-evidence.json")
        for name in ("cpu", "metal", "revised"):
            result = evidence[name]["result"]
            for filename in (
                "study-definition.json",
                "study-results.json",
                "study-candidates.jsonl",
            ):
                if name == "cpu" and filename == "study-candidates.jsonl":
                    continue
                archive.write(verified_file(out, result, filename), f"{name}/{filename}")
            if name == "cpu":
                continue
            portable = evidence[name]["project"]
            archive.write(
                verified_file(out, portable, portable["name"]), f"{name}/display-stand.mccad"
            )
            for row in evidence[name]["rows"].values():
                artifact = signed_run(out, row["exact"]["asset"])
                for filename in (
                    "assembly.step",
                    "assembly.glb",
                    "part-deck.step",
                    "part-end.step",
                    "source.json",
                    "search-trial.json",
                    "cut-list.csv",
                    "fit.json",
                    "stress.json",
                    "deck.dxf",
                    "end.dxf",
                ):
                    verified = verified_file(out, artifact, filename)
                    archive.write(verified, f"{name}/{row['architecture']}/{filename}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--zip", type=Path)
    args = parser.parse_args()
    evidence = asyncio.run(replay(args.workspace))
    print(
        json.dumps(
            {"repair": evidence["clearance_repair"], "benchmark": evidence["comparison_kernel"]},
            indent=2,
        )
    )
    if args.zip:
        bundle(args.workspace, args.zip, evidence)
