"""Design two fitted FRC practice robots and compare real module swaps over stdio."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from examples.project_transfer import workspace
from mccad.swerve import Swerve

PROJECT = "cargo-fleet"


async def prepare(out, exe=None):
    robots = []
    base = None
    spec = json.loads((Path(__file__).parent / "robot-trial/practice.json").read_text())[
        "requirement"
    ]
    async with workspace(out / "workspace", exe) as call:
        for name, n, post, gauge in [
            ("compact", 26, 184.15, 4.763),
            ("raised", 27.5, 209.55, 6.35),
        ]:
            job = Swerve.model_validate(
                spec | {"width_in": n, "min_width_in": n, "depth_in": n, "min_depth_in": n}
            )
            trial = next(
                t
                for t in job.candidates()
                if all(c.evidence()["passed"] for c in t.checks)
                and all(
                    t.parameters["payload"][k] == v
                    for k, v in {"post_mm": post, "thickness_mm": gauge, "anchor_y_mm": 61}.items()
                )
            )
            src = job.source(trial).model_dump()
            print(name, trial.parameters, flush=True)
            draft = await call(
                "change_preview", {"project": PROJECT, "base": base, "key": name, "source": src}
            )
            assert draft["can_commit"], str(draft)[:500]
            saved = await call(
                "change_commit",
                {"project": PROJECT, "revision": draft["revision"], "preview": draft["handle"]},
            )
            base = saved["revision"]
            print(name, draft["run"], base, flush=True)
            mid = round(n * 12.7, 3)
            members = [k for k in src["graph"]["occurrences"] if k.startswith("cargo_")]
            robots.append(
                {
                    "id": name,
                    "source": {"kind": "native", "project": PROJECT, "revision": base},
                    "center_mm": [mid, mid, 0],
                    "track_mm": round(2 * mid - 177.8, 3),
                    "wheelbase_mm": round(2 * mid - 177.8, 3),
                    "module": {
                        "members": members,
                        "seats": [f"cargo_post_{i}" for i in range(4)],
                        "mount": "belly",
                        "target": "cargo_reference",
                        "datum_mm": [mid, mid, 101.6],
                        "interface": "practice-deck-61",
                    },
                    "drive": {"extra_mass_per_corner_kg": 2.2},
                }
            )
            (out / "request.json").write_text(
                json.dumps(
                    {
                        "project": PROJECT,
                        "robots": robots,
                        "mission": {
                            "max_width_mm": 850,
                            "min_target_top_mm": 420,
                            "max_sprint_s": 1.4,
                            "require_spice": True,
                        },
                    },
                    indent=2,
                )
            )


async def compare(out, exe=None):
    root = out / "workspace"
    request = json.loads((out / "request.json").read_text())
    async with workspace(root, exe, env={"MCCAD_DESKTOP": "1"}) as call:
        base = request["robots"][-1]["source"]["revision"]
        versions = await call("robot_inputs", {"project": PROJECT, "revision": base})
        assert all(
            len(row["suggestion"]["module"]["members"]) == 16 for row in versions["history"][:2]
        )
        result = await call("robot_compare", request)
        study = result["comparison"]
        print(result["run"], study["recommendation"], flush=True)
        for row in study["cases"]:
            print(
                row["id"],
                row.get("mass_kg"),
                row.get("width_mm"),
                row.get("target_top_mm"),
                row.get("drive_passes"),
                row["failures"],
                flush=True,
            )
        assert study["recommendation"] == "candidate-3" and study["drive_trials"] == 300
        assert study["ranking"] == ["candidate-3"]
        for i in (1, 2, 4, 3):
            scene = await call(
                "desktop_present", {"handle": result["handle"], "scene": f"candidate_{i}"}
            )
            assert scene["viewer_file"] == f"candidate-{i}.glb"
        history = await call("review_history", {"project": PROJECT, "revision": base})
        assert any(row["run"] == result["run"] for row in history["reviews"])
        issues = await call("issue_list", {"handle": result["handle"]})
        assert len([x for x in issues["issues"] if x["code"] == "ROBOT_CANDIDATE_REJECTED"]) == 3
        # This example explicitly accepts the hybrid in its own isolated workspace.
        candidate = await call(
            "robot_hybrid_preview",
            {
                "project": PROJECT,
                "comparison": result["handle"],
                "candidate": "candidate-3",
                "base": base,
                "key": "hybrid-" + result["run"],
            },
        )
        assert candidate["can_commit"]
        saved = await call(
            "change_commit",
            {"project": PROJECT, "preview": candidate["handle"], "revision": candidate["revision"]},
        )
        bundle = await call("project_bundle", {"project": PROJECT, "revision": saved["revision"]})
        shutil.copyfile(root / "v2" / bundle["run"] / bundle["name"], out / "hybrid.mccad")
        print("Editable hybrid", candidate["run"], saved["revision"], flush=True)
        return root / "v2" / result["run"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--executable")
    args = cli.parse_args()
    destination = args.out.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    if not (destination / "request.json").exists():
        asyncio.run(prepare(destination, args.executable))
    print(asyncio.run(compare(destination, args.executable)))
