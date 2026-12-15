"""Catch a mismatched mating plate with unchanged outside dimensions. No release or purchase."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from examples.engineering_profile import moves, tray
from examples.project_transfer import workspace

PROJECT = "mating-check"


def inspection_plan():
    # Independent example dimensions for a mating device. Do not derive these from the measured tray.
    holes = [
        {
            "name": name,
            "x_mm": x,
            "y_mm": y,
            "diameter_mm": 6,
            "center_tolerance_mm": 0.10,
            "diameter_tolerance_mm": 0.05,
            "capture_radius_mm": 5,
        }
        for name, x, y in [
            ("left_low", 9, 14),
            ("left_high", 9, 50),
            ("right_low", 91, 14),
            ("right_high", 91, 50),
        ]
    ]
    part = {
        "target": "part",
        "part": "plate",
        "title": "Sensor tray",
        "checks": [
            {"axis": axis, "nominal_mm": n, "tolerance_mm": 0.05}
            for axis, n in zip("xyz", [100, 64, 12], strict=True)
        ],
        "section": {"axis": "z", "at_mm": 6, "dxf": True},
        "opening_checks": holes,
        "notes": [
            "Example interface. Confirm requirements with the mating drawing before fabrication."
        ],
    }
    make = {"method": "make", "material": "6061_t6", "process": "mill", "blank_mm": [104, 68, 12.7]}
    return {
        "sheets": [{"target": "assembly"}, part],
        "purchasing": {"assignments": {"plate": make}},
    }


async def run(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty example workspace")
    root = out / "workspace"
    async with workspace(root, executable) as call:
        params = tray()
        for name in "cd":
            params["openings"][name]["constraints"][0]["value"]["value"] = 88
        source = (await call("profile_compose", params))["source"]
        revision = None
        previous = None
        for stage in ("mismatch", "corrected"):
            edit = (
                {"source": source} if not revision else {"base": revision, "operations": moves(91)}
            )
            preview = await call("change_preview", dict(project=PROJECT, key=stage, **edit))
            assert preview["can_commit"] and preview["profile_walls"]["plate"]["passed"]
            revision = preview["revision"]
            await call(
                "change_commit",
                {"project": PROJECT, "revision": revision, "preview": preview["handle"]},
            )
            plan = {"previous_review": previous} if previous else inspection_plan()
            request = dict(project=PROJECT, revision=revision, **plan)
            session = await call(
                "agent_session_start",
                {
                    "project": PROJECT,
                    "base": revision,
                    "brief": "Check the independent requirements of the mating plate.",
                },
            )
            review = await call(
                "agent_session_tool",
                {
                    "session": session["session"],
                    "tool": "revision_recheck",
                    "arguments": {"request": request},
                },
            )
            previous = review["handle"]
            findings = await call("issue_list", {"handle": previous})
            issues = [r for r in findings["issues"] if r["code"] == "DRAWING_OPENING_MISMATCH"]
            assert len(issues) == (2 if stage == "mismatch" else 0), issues
            assert all(abs(r["detail"]["center_error_mm"] - 3) < 1e-6 for r in issues)
            packet = await call(
                "fabrication_packet",
                {
                    "source": {"kind": "native", "project": PROJECT, "revision": revision},
                    "profile": "mill_review",
                    "drawings": previous,
                    "bom": previous,
                },
            )
            preflight = await call("release_preflight", {"handle": packet["handle"]})
            codes = {r["id"] for r in preflight["issues"]}
            print(stage, review["drawings"], packet["shop_release"], codes, flush=True)
            assert review["drawings"]["span_checks_passed"]
            assert review["drawings"]["opening_checks_passed"] == (stage == "corrected")
            assert preflight["eligible"] == (stage == "corrected")
            assert "stock_source_unconfirmed" in codes
            assert (
                "opening_pattern_mismatch" if stage == "mismatch" else "changed_hole_pattern"
            ) in codes
            dest = out / stage
            dest.mkdir()
            (dest / "issues.json").write_text(json.dumps(findings, indent=2))
            directory = root / "v2" / packet["run"]
            for filename in (
                "assembly.step",
                "drawing.pdf",
                "drawing-report.json",
                "inspection-plan.csv",
                "shop-packet.json",
                "section-2.dxf",
                "make-list.csv",
                "revision-impact.json",
                "bom.csv",
            ):
                shutil.copyfile(directory / filename, dest / filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--executable")
    args = parser.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
