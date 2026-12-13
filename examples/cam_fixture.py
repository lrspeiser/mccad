"""Machine a non-FRC fixture in simulation, repair a clamp collision and sign the post."""

import argparse
import asyncio
import hashlib
import json
from importlib.util import find_spec
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from examples.project_transfer import workspace
from examples.viewer_review import compact
from mccad.release import approval_message

PROJECT = "optical-cam-fixture"
MACHINE = "bench-mill"
REVIEWER = "fixture_demo"


def fixture():
    features = {
        "blank": {"op": "box", "origin": [0, 0, -10], "size": [80, 50, 10]},
        "left_bore": {"op": "cylinder", "origin": [10, 25, -11], "radius": 3, "height": 12},
        "right_bore": {"op": "cylinder", "origin": [70, 25, -11], "radius": 3, "height": 12},
        "bored_left": {"op": "cut", "stock": "blank", "tool": "left_bore"},
        "bored": {"op": "cut", "stock": "bored_left", "tool": "right_bore"},
        "pocket_core": {"op": "box", "origin": [28, 15, -3], "size": [24, 20, 4]},
        "pocket_sides": {"op": "box", "origin": [25, 18, -3], "size": [30, 14, 4]},
        "cross": {"op": "fuse", "left": "pocket_core", "right": "pocket_sides"},
    }
    last = "cross"
    for i, (x, y) in enumerate(((28, 18), (52, 18), (52, 32), (28, 32))):
        corner = f"corner_{i}"
        rounded = f"rounded_{i}"
        features[corner] = {"op": "cylinder", "origin": [x, y, -3], "radius": 3, "height": 4}
        features[rounded] = {"op": "fuse", "left": last, "right": corner}
        last = rounded
    features["finished"] = {"op": "cut", "stock": "bored", "tool": last}
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": {"base": {"body": "finished", "density_kg_m3": 2700}},
            "occurrences": {"base": {"part": "base", "origin": [0, 0, 0]}},
        },
    }


def setup(revision):
    return {
        "project": PROJECT,
        "source": {"kind": "native", "project": PROJECT, "revision": revision},
        "part": "base",
        "machine": {
            "id": MACHINE,
            "configuration": "Metric dry-run profile, example travels and offsets",
            "travel": {"min_mm": [-20, -20, -180], "max_mm": [200, 150, 0]},
            "g54_machine_mm": [20, 10, -100],
            "max_spindle_rpm": 12000,
            "max_cut_mm_min": 1000,
            "max_plunge_mm_min": 300,
        },
        "stock": {
            "material": "6061-T6 example stock",
            "min_mm": [0, 0, -10],
            "max_mm": [80, 50, 0],
        },
        "fixtures": [
            {"id": "near_jaw", "min_mm": [0, -8, -12], "max_mm": [80, 0, -1]},
            {"id": "far_jaw", "min_mm": [0, 50, -12], "max_mm": [80, 58, -1]},
        ],
        "tool": {
            "number": 1,
            "center_cutting": True,
            "diameter_mm": 6,
            "flute_length_mm": 16,
            "shank_diameter_mm": 6,
            "stickout_mm": 20,
            "holder_diameter_mm": 24,
            "holder_length_mm": 26,
            "tool_table_z_mm": 60,
            "max_rpm": 12000,
            "max_cut_mm_min": 850,
            "max_plunge_mm_min": 250,
            "runout_mm": 0,
        },
        "start_mm": [6, 7, 12],
        "safety_height_mm": 12,
        "spindle_rpm": 8000,
        "spinup_seconds": 3,
        "feed_mm_min": 360,
        "plunge_mm_min": 90,
        "operations": [
            {
                "id": "recess",
                "kind": "rectangular_pocket",
                "min_mm": [25, 15],
                "max_mm": [55, 35],
                "bottom_z_mm": -3,
                "stepdown_mm": 1.5,
                "stepover_mm": 4,
            },
            {
                "id": "left_bore",
                "kind": "plunge_bore",
                "center_mm": [10, 25],
                "bottom_z_mm": -10.5,
                "stepdown_mm": 3,
            },
            {
                "id": "right_bore",
                "kind": "plunge_bore",
                "center_mm": [70, 25],
                "bottom_z_mm": -10.5,
                "stepdown_mm": 3,
            },
        ],
        "max_residual_mm3": 0.001,
        "max_gouge_mm3": 0.001,
    }


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace")
    out.mkdir(parents=True, exist_ok=True)
    signer = Ed25519PrivateKey.generate()
    (out / "cam-reviewers.json").write_text(
        json.dumps(
            {
                REVIEWER: {
                    "public_key": signer.public_key().public_bytes_raw().hex(),
                    "projects": [PROJECT],
                    "machines": [MACHINE],
                }
            }
        )
    )
    async with workspace(out, executable) as call:
        model = await call(
            "change_preview", {"project": PROJECT, "key": "machine-fixture", "source": fixture()}
        )
        accepted = await call(
            "change_commit",
            {"project": PROJECT, "revision": model["revision"], "preview": model["handle"]},
        )
        job = setup(accepted["revision"])
        stop = {"id": "shipping_stop", "min_mm": [24, 14, 0], "max_mm": [27, 19, 8]}
        bad_setup = await call("cam_setup_plan", job | {"fixtures": [*job["fixtures"], stop]})
        blocked = await call("cam_simulate", {"setup": bad_setup["handle"]})
        assert blocked["challenge"] is None and "program.ngc" not in blocked["sha256"]
        assert any(
            issue["code"] == "TOOL_FIXTURE_COLLISION" and issue["fixture"] == stop["id"]
            for issue in blocked["report"]["issues"]
        )
        issues = await call("issue_list", {"handle": blocked["handle"]})
        assert any(row["occurrences"] == ["fixture_shipping_stop:0"] for row in issues["issues"])
        good_setup = await call("cam_setup_plan", job)
        passed = await call("cam_simulate", {"setup": good_setup["handle"]})
        assert passed["report"]["status"] == "passed", passed["report"]
        assert "program.ngc" not in passed["sha256"]
        params = {
            "simulation": passed["handle"],
            "reviewer": REVIEWER,
            "signature": signer.sign(approval_message(passed["challenge"], REVIEWER, [])).hex(),
        }
        posted = await call("cam_post", params)
        assert await call("cam_post", params) == posted
        assert posted["program_sha256"] == passed["challenge"]["program_sha256"]
        if executable:
            await call("viewer_open", {"target": {"kind": "bundle", "handle": posted["handle"]}})
    publication = out / "v2" / posted["run"]
    trace = {
        key: compact(value)
        for key, value in {
            "model": model,
            "bad_setup": bad_setup,
            "blocked": blocked,
            "good_setup": good_setup,
            "passed": passed,
            "posted": posted,
        }.items()
    }
    if find_spec("gmsh"):
        from examples.cad_heal_demo import gmsh_readback

        proof = gmsh_readback(publication / "cam-target.step", publication / "cam-remaining.step")
        assert proof["source"]["solids"] == proof["repaired"]["solids"] == 1
        assert abs(proof["source"]["volume_mm3"] - proof["repaired"]["volume_mm3"]) < 1e-5
        trace["independent_readback"] = proof
    evidence = out / "cam-evidence.json"
    evidence.write_text(json.dumps(trace, indent=2) + "\n")
    with ZipFile(out / "cam-fixture.zip", "w", ZIP_DEFLATED) as archive:
        for name, expected in posted["sha256"].items():
            path = publication / name
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Signed machining file changed: {name}")
            archive.write(path, name)
        archive.write(evidence, evidence.name)
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app")
    args = parser.parse_args()
    result = asyncio.run(replay(args.workspace.resolve(), args.app))
    print(result["passed"]["report"])
