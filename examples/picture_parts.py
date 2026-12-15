"""Turn a photo and drawings into reviewable native projects over MCP."""

import argparse
import asyncio
import base64
import json
import math
import shutil
from pathlib import Path

from examples.project_transfer import workspace


def plate():
    loops = [[[35, 35], [435, 35], [435, 150], [355, 150], [355, 255], [35, 255]]]
    for x, y in [(88, 85), (88, 205), (290, 85)]:
        loops.append(
            [
                [
                    round(x + 18 * math.cos(i * math.pi / 24)),
                    round(y + 18 * math.sin(i * math.pi / 24)),
                ]
                for i in range(48)
            ]
        )
    return {"width": 470, "height": 290, "loops": loops}


def knob():
    half = [[130, 15], [130, 36], [108, 36], [108, 88], [156, 112], [156, 135]]
    return {
        "width": 184,
        "height": 150,
        "loops": [half + [[184 - x, y] for x, y in reversed(half)]],
    }


def bracket():
    def circle(x, y, r):
        return [
            [round(x + r * math.cos(i * math.pi / 48)), round(y + r * math.sin(i * math.pi / 48))]
            for i in range(96)
        ]

    # Both drawings span 480 pixel cells along X. The front shows a raised ear.
    plan = {
        "width": 520,
        "height": 300,
        "loops": [
            [[20, 20], [475, 20], [499, 44], [499, 255], [475, 279], [20, 279]],
            circle(389, 82, 20),
            circle(389, 218, 20),
        ],
    }
    front = {
        "width": 520,
        "height": 208,
        "loops": [
            [[20, 20], [116, 20], [156, 60], [156, 143], [499, 143], [499, 187], [20, 187]],
            circle(81, 80, 26),
        ],
    }
    return {
        "project": "bearing-bracket",
        "drawing": plan,
        "mode": "paired",
        "front": {"drawing": front},
        "width_mm": 120,
        "density_kg_m3": 2700,
    }


async def run(out, exe=None):
    root = out / "workspace"
    async with workspace(root, exe) as call:
        project = "photo-wrench"
        payload = (Path(__file__).parent / "pictures/wrench.jpg").read_bytes()
        state = await call(
            "workflow_attach",
            {
                "project": project,
                "filename": "wrench.jpg",
                "content": base64.b64encode(payload).decode(),
            },
        )
        photo = {
            "project": project,
            "attachment": state["attachments"][0]["id"],
            "keep_holes": False,
            "threshold": 8,
            "width_mm": 200,
            "thickness_mm": 6,
            "density_kg_m3": 7800,
        }
        trace = await call("image_trace", photo)
        assert trace["trace"]["reference"] == photo["attachment"]
        project = "pen-plate"
        pen = {"project": project, "drawing": plate(), "width_mm": 100, "thickness_mm": 8}
        src = (await call("image_trace", pen))["source"]
        bad = json.loads(json.dumps(src))
        bad["graph"]["features"]["opening_1"]["origin"][0] += 12
        for name, req in [
            ("wrench", photo),
            ("unscaled", {"project": project, "drawing": plate()}),
            ("misplaced", pen | {"mode": "proposal", "proposal": bad, "thickness_mm": None}),
            ("plate", pen),
            ("bracket", bracket()),
            (
                "knob",
                {"project": "turned-handle", "mode": "turned", "width_mm": 64, "drawing": knob()},
            ),
        ]:
            preview = await call("image_to_cad", req | {"key": name})
            match = preview["image_check"]
            print(
                name,
                match["status"],
                match["iou"],
                match["checks"],
                match["seen_openings"],
                flush=True,
            )
            folder = out / name
            folder.mkdir(exist_ok=True)
            for f in [
                "assembly.step",
                "assembly.glb",
                "source.json",
                "image-check.json",
                "image-match.png",
                "image-mask.png",
                "brief-checks.json",
            ]:
                shutil.copyfile(root / "v2" / preview["run"] / f, folder / f)
            if name == "bracket":
                assert match["front"]["matched_openings"] == 1 and match["matched_openings"] == 2
                for f in ["front-mask.png", "front-match.png"]:
                    shutil.copyfile(root / "v2" / preview["run"] / f, folder / f)
            if name in ("unscaled", "misplaced"):
                assert not preview["can_commit"]
                issues = await call("issue_list", {"handle": preview["handle"]})
                assert any(r["code"].startswith("IMAGE_") for r in issues["issues"])
                continue
            assert preview["can_commit"]
            accepted = await call(
                "change_commit",
                {
                    "project": req["project"],
                    "preview": preview["handle"],
                    "revision": preview["revision"],
                },
            )
            bundle = await call(
                "project_bundle", {"project": req["project"], "revision": accepted["revision"]}
            )
            shutil.copyfile(
                root / "v2" / bundle["run"] / bundle["name"], folder / (name + ".mccad")
            )
        return trace["trace"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--executable")
    args = cli.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
