"""Promote a study, transfer it through a native archive, and try three unsafe edits over MCP."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from examples.engineering_inspection import inspection_plan
from examples.engineering_profile import loop, moves, tray
from examples.engineering_search import pattern
from examples.project_transfer import workspace
from mccad.material_data import ALUMINUM, MaterialLock, MaterialPlan


async def run(out, exe=None):
    root = out / "workspace"
    async with workspace(root, exe) as call:
        source = (await call("profile_compose", tray()))["source"]
        axes = pattern()
        axes[0]["values_mm"] = [88, 91]
        axes[1]["values_mm"] = [14]
        material = MaterialPlan(parts={"plate": MaterialLock(material=ALUMINUM)}).model_dump()
        grid = {
            "kind": "native_grid.v1",
            "max_mass_g": 150,
            "templates": {"rounded": source},
            "materials": {"rounded": material},
            "axes": axes,
            "opening_checks": {"plate": inspection_plan()["sheets"][1]["opening_checks"]},
            "cutter_diameters_mm": {"plate": 5},
        }
        project = "retained"
        definition = await call(
            "study_define", {"project": project, "requirement": grid, "trial_budget": 2}
        )
        job = await call("study_submit", {"definition": definition["handle"]})
        for _ in range(150):
            state = await call("job_status", {"job": job["job"]})
            if state["state"] in ("failed", "complete", "cancelled"):
                break
            await asyncio.sleep(1)
        assert state["state"] == "complete", str(state)[:300]
        results = state["result"]
        assert results["study"]["verified"] == 1
        selected = await call(
            "study_materialize",
            {"handle": results["handle"], "candidate": results["study"]["chosen"]},
        )
        assert selected["can_commit"]
        spec = selected["design_checks"]["spec_sha256"]
        accepted = await call(
            "change_commit",
            {"project": project, "preview": selected["handle"], "revision": selected["revision"]},
        )
        revision = accepted["revision"]
        print("Promoted", revision, spec, flush=True)
        archive = await call("project_bundle", {"project": project, "revision": revision})
        shutil.copyfile(root / "v2" / archive["run"] / archive["name"], out / "tray.mccad")
        clone = await call(
            "project_clone", {"project": project, "revision": revision, "target": "recipient"}
        )
        head = clone["head"]
        project = "recipient"
        req = await call("requirements_read", {"project": project, "revision": head})
        assert req["design_checks"]["max_mass_g"] == 150
        square = tray()
        square["openings"]["recess"] = loop(x=18, y=12, width=64, depth=40) | {"floor_mm": 3}
        tight = (await call("profile_compose", square))["source"]
        heavy = tray() | {"height_mm": 16, "openings": tray()["openings"]}
        heavy["openings"]["recess"]["floor_mm"] = 7
        thick = (await call("profile_compose", heavy))["source"]
        for name, opts, code in [
            ("moved", {"operations": moves(88)}, "mating_pattern"),
            ("square", {"source": tight}, "cutter_access"),
            ("heavy", {"source": thick}, "mass"),
            ("repaired", {"operations": moves(90.95)}, None),
        ]:
            item = await call(
                "change_preview", {"project": project, "base": head, "key": name, **opts}
            )
            assert item["design_checks"]["spec_sha256"] == spec
            failed = [r["code"] for r in item["design_checks"]["checks"] if not r["passed"]]
            assert failed == ([code] if code else []), failed
            assert item["can_commit"] == (not code)
            print(name, failed, item["mass_g"], flush=True)
            if code:
                failures = await call("issue_list", {"handle": item["handle"]})
                assert any(row["code"] == "DESIGN_CHECK_FAILED" for row in failures["issues"])
            else:
                final = await call(
                    "change_commit",
                    {"project": project, "preview": item["handle"], "revision": item["revision"]},
                )
            dest = out / name
            dest.mkdir(exist_ok=True)
            for f in ("assembly.step", "design-checks.json", "brief-checks.json"):
                shutil.copyfile(root / "v2" / item["run"] / f, dest / f)
        plan = inspection_plan()
        del plan["sheets"][1]["opening_checks"]
        replay = await call(
            "revision_recheck", {"project": project, "revision": final["revision"], **plan}
        )
        assert (
            replay["drawings"]["opening_checks_passed"]
            and replay["recheck"]["evidence"]["design_checks"] == "passed"
        )
        packet = await call(
            "fabrication_packet",
            {
                "source": {"kind": "native", "project": project, "revision": final["revision"]},
                "profile": "mill_review",
                "drawings": replay["handle"],
                "bom": replay["handle"],
            },
        )
        assert packet["shop_release"]["blocking_count"] == 0, packet["shop_release"]
        for f in ("drawing.pdf", "inspection-plan.csv", "design-checks.json", "shop-packet.json"):
            shutil.copyfile(root / "v2" / packet["run"] / f, out / f)
        assert json.loads((out / "design-checks.json").read_text())["spec_sha256"] == spec
        return final["revision"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--executable")
    args = parser.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
