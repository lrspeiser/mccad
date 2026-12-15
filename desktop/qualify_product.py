"""Exercise release CAD, bundled solvers and Finder on a disposable Mac workspace."""

import argparse
import asyncio
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from zipfile import ZipFile

from desktop.qualify import NETWORK_PROBE, SANDBOX, binary, check, mcp
from examples.branch_merge import restore_archive
from examples.project_setup import verified_file
from examples.sheet_fold_demo import PROJECT as GUARD
from examples.sheet_fold_demo import check_flat
from examples.study_search import await_result
from examples.thermal_bench import PROJECT as SPREADER
from examples.thermal_bench import analysis, closed_form, source

ROOT = Path(__file__).resolve().parents[1]


async def workflows(executable, out, archive):
    workspace = out / "offline"
    async with mcp(executable, workspace) as (call, protocol):
        caps = await call("workspace_capabilities", {})
        check(caps.get("mode") == "desktop", "The MCP server is outside the desktop profile")
        check("metal" in caps["design_study"]["pareto_backends"], "Bundled Metal is unavailable")

        imported = await restore_archive(call, archive)
        guard = {"project": GUARD, "revision": imported["head"]}
        folded = await call("revision_build", guard)
        flat, _ = check_flat(workspace, folded, (20, 19, 46, 19, 20))
        fit = await call(
            "assembly_check_fit",
            guard | {"pairs": [{"first": "component", "second": "guard", "minimum_mm": 2.5}]},
        )
        gap = fit["fit"]["pairs"][0]["distance_mm"]
        check(math.isclose(gap, 3, abs_tol=1e-6), "The restored guard clearance changed")

        draft = await call(
            "change_preview",
            {"project": SPREADER, "key": "release-heat-spreader", "source": source(16)},
        )
        revised = await call(
            "change_commit",
            {"project": SPREADER, "preview": draft["handle"], "revision": draft["revision"]},
        )
        thermal = await call(
            "thermal_case_plan",
            analysis({"kind": "native", "project": SPREADER, "revision": revised["revision"]}),
        )
        calculated = await call("thermal_run", {"plan": thermal["handle"]})
        result = await call("thermal_result", {"handle": calculated["handle"]})
        peak = result["summary"]["max_temperature_c"]
        check(result["summary"]["status"] == "within_limits", "Thermal check failed")
        check(
            math.isclose(peak, closed_form(16), abs_tol=1e-6), "Thermal result differs from theory"
        )
        for name in ("thermal-field.vtu", "thermal-view.glb"):
            verified_file(workspace, calculated, name)

        handles = {}
        brief = json.loads((ROOT / "examples/stand/studio.json").read_text())["requirement"]
        for backend in ("cpu", "metal"):
            study = await call(
                "study_define",
                {
                    "project": "packaged-display-study",
                    "requirement": brief,
                    "screen_budget": 8192,
                    "trial_budget": 1,
                    "pareto_backend": backend,
                },
            )
            job = await call("study_submit", {"definition": study["handle"]})
            handles[backend] = job["job"]
        screened = {}
        frontiers = {}
        for backend, job in handles.items():
            result_handle = await await_result(call, job)
            result_page = await call(
                "study_results", {"handle": result_handle, "view": "pareto", "limit": 100}
            )
            summary = result_page["study"]
            check(summary["pareto_backend"] == backend, f"Study did not run on {backend}")
            check(summary["verified"] == 1, "The display study failed exact verification")
            candidates = result_page["rows"]
            check(
                result_page["total"] == len(candidates), "The qualification frontier was truncated"
            )
            frontiers[backend] = [row["id"] for row in candidates]
            screened[backend] = {
                "unique": summary["unique"],
                "frontier_count": result_page["total"],
                "chosen": summary["chosen"],
            }
        check(screened["cpu"] == screened["metal"], "Packaged CPU and Metal selected different CAD")
        check(frontiers["cpu"] == frontiers["metal"], "Packaged CPU and Metal frontiers differ")
    return {
        "mcp_protocol": protocol,
        "guard": {
            "revision": imported["head"],
            "bend_count": len(flat["bends"]),
            "round_holes": len(flat["holes"]),
            "flat_length_mm": flat["flat_length_mm"],
            "assembled_gap_mm": gap,
        },
        "thermal": {
            "peak_c": peak,
            "limit_c": result["summary"]["limit_c"],
            "artifact": {key: calculated[key] for key in ("run", "sha256")},
            "surface_view": result["view"]["file"],
        },
        "pareto": screened,
    }


def app_processes(executable):
    result = subprocess.check_output(["/bin/ps", "-axo", "pid=,command="], text=True)
    processes = [line.strip().split(None, 1) for line in result.splitlines() if line.strip()]
    return {int(row[0]) for row in processes if row[1:] == [str(executable)]}


def finder_open(app, executable, out, archive, revision):
    workspace = out / "finder"
    check(not app_processes(executable), "Close the release candidate before the Finder replay")
    subprocess.run(
        [
            "/usr/bin/open",
            "-g",
            "-n",
            "-a",
            str(app),
            "--env",
            f"MCCAD_OUT={workspace}",
            str(archive),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    selection = workspace / "desktop" / "selection.json"
    try:
        deadline = time.monotonic() + 85
        while time.monotonic() < deadline:
            if selection.is_file():
                state = json.loads(selection.read_text())
                if state.get("project") == GUARD and state.get("revision") == revision:
                    manifest = workspace / "v2" / state["run"] / "manifest.json"
                    built = json.loads(manifest.read_text())
                    verified_file(workspace, built, "flat-guard.dxf")
                    check(built["solids"] == 2, "Finder did not open both folded guard solids")
                    return {"revision": revision, "solids": built["solids"], "run": state["run"]}
            time.sleep(0.25)
        raise RuntimeError("Launch Services did not open the archive in the Outpace CAD viewer")
    finally:
        for pid in app_processes(executable):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--finder", action="store_true")
    args = parser.parse_args()
    app, out = args.app.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    archive = out / "folded-electronics-guard.mccad"
    with ZipFile(ROOT / "examples/sheet-fold-guard.zip") as fixture:
        archive.write_bytes(fixture.read(archive.name))
    executable, version = binary(app)
    subprocess.run([*SANDBOX, sys.executable, "-c", NETWORK_PROBE], check=True, timeout=10)
    report = asyncio.run(asyncio.wait_for(workflows(executable, out, archive), timeout=300))
    report["version"] = version
    if args.finder:
        report["finder"] = finder_open(app, executable, out, archive, report["guard"]["revision"])
    evidence = out / "product-checks.json"
    evidence.write_text(json.dumps(report, indent=2) + "\n")
    print(evidence)


if __name__ == "__main__":
    main()
