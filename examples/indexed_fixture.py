"""Opposite-face blind pockets on a gauge plate, simulated without machine output."""

import argparse
import asyncio
import shutil
from pathlib import Path

from examples.cam_fixture import PROJECT, setup
from examples.project_transfer import workspace


def block():
    features = {
        "blank": {"op": "box", "origin": [0, 0, -10], "size": [80, 50, 10]},
        "top_hole": {"op": "cylinder", "origin": [18, 15, -4], "radius": 3, "height": 5},
        "back_hole": {"op": "cylinder", "origin": [60, 15, -11], "radius": 3, "height": 4},
        "front": {"op": "cut", "stock": "blank", "tool": "top_hole"},
        "finished": {"op": "cut", "stock": "front", "tool": "back_hole"},
    }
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


def sequence(revision, example):
    a, b = setup(revision), setup(revision)
    a.update(
        orientation="top",
        operations=[
            {
                "id": "first",
                "kind": "plunge_bore",
                "center_mm": [18, 15],
                "bottom_z_mm": -4,
                "stepdown_mm": 2,
            }
        ],
    )
    b.update(
        orientation="bottom",
        part_offset_mm=[0, 50, -10],
        operations=[
            {
                "id": "second",
                "kind": "plunge_bore",
                "center_mm": [60, 15 if example == "unmirrored" else 35],
                "bottom_z_mm": -3,
                "stepdown_mm": 1.5,
            }
        ],
    )
    if example == "clamp":
        b["fixtures"].append({"id": "toe", "min_mm": [58, 30, 0], "max_mm": [70, 40, 6]})
    if example == "wrong_frame":
        b["part_offset_mm"][1] = 45
    return {"setups": [a, b]}


def inspection(rev):
    return {
        "project": PROJECT,
        "revision": rev,
        "sheets": [
            {"target": "assembly"},
            {
                "target": "part",
                "part": "base",
                "checks": [
                    {"axis": a, "nominal_mm": n, "tolerance_mm": 0.05}
                    for a, n in zip("xyz", (80, 50, 10), strict=True)
                ],
            },
        ],
        "purchasing": {
            "assignments": {
                "base": {
                    "method": "make",
                    "material": "6061-T6 example stock",
                    "process": "mill",
                    "blank_mm": [80, 50, 10],
                }
            }
        },
    }


async def packets(call, root, rev, handles, out):
    review = await call("revision_recheck", inspection(rev))
    for name in ("missing", "unmirrored", "clamp", "correct"):
        packet = await call(
            "fabrication_packet",
            {
                "source": {"kind": "native", "project": PROJECT, "revision": rev},
                "profile": "mill_review",
                "drawings": review["handle"],
                "bom": review["handle"],
                "required_machining": ["base"],
                "machining": {"base": handles[name]} if name != "missing" else {},
            },
        )
        check = await call("release_preflight", {"handle": packet["handle"]})
        print("Shop review", name, packet["shop_release"], flush=True)
        assert check["eligible"] == (name == "correct")
        if name != "correct":
            required = (
                "machining_sequence_missing" if name == "missing" else "machining_sequence_failed"
            )
            assert required in {r["id"] for r in check["issues"]}
        folder = root / "v2" / packet["run"]
        shutil.copyfile(folder / "shop-packet.json", out / f"{name}-packet.json")
        if name == "correct":
            assert (folder / "indexed-base-finished.step").exists()
            shutil.copyfile(folder / "drawing.pdf", out / "drawing.pdf")


async def run(out, exe=None):
    root = out / "workspace"
    async with workspace(root, exe) as call:
        preview = await call(
            "change_preview", {"project": PROJECT, "key": "two-sides", "source": block()}
        )
        rev = preview["revision"]
        await call(
            "change_commit", {"project": PROJECT, "revision": rev, "preview": preview["handle"]}
        )
        session = await call(
            "agent_session_start",
            {
                "project": PROJECT,
                "base": rev,
                "brief": "Verify both indexed setups on the same piece of stock.",
            },
        )
        handles = {}
        for label in ("unmirrored", "clamp", "correct"):
            request = sequence(rev, label)
            if label == "correct":
                trace = await call(
                    "agent_session_tool",
                    {
                        "session": session["session"],
                        "tool": "cam_sequence",
                        "arguments": {"request": request},
                    },
                )
            else:
                trace = await call("cam_sequence", request)
            handles[label] = trace["handle"]
            folder = root / "v2" / trace["run"]
            dest = out / label
            dest.mkdir(exist_ok=True)
            report = trace["report"]
            print(label, report["status"], report["issues"][:3], flush=True)
            for p in folder.iterdir():
                if p.is_file() and p.name != "manifest.json":
                    shutil.copyfile(p, dest / p.name)
            a, b = report["stations"]
            assert abs(a["remaining_mm3"] - b["stock_volume_mm3"]) < 1e-6
            assert a["output_sha256"] == b["previous_output_sha256"]
            assert not report["posted"]
            if label == "correct":
                assert report["status"] == "passed"
                assert b["uncut_upper_mm3"] < 1e-6 and b["gouge_upper_mm3"] < 1e-6
            else:
                issue = await call("issue_list", {"handle": trace["handle"]})
                codes = {r["code"] for r in issue["issues"]}
                if label == "unmirrored":
                    assert {"TARGET_GOUGED", "EXCESS_UNCUT_STOCK"} <= codes
                else:
                    assert "TOOL_FIXTURE_COLLISION" in codes
        await packets(call, root, rev, handles, out)
        return rev


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--executable")
    args = cli.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
