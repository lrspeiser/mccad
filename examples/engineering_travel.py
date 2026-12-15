"""Reproduce an intermediate obstruction and its correction via stdio MCP."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from examples.project_transfer import workspace

BASE = {"ground_mm": 100, "crank_mm": 40, "coupler_mm": 90, "rocker_mm": 65, "input_deg": [15, 150]}


def sweep(y):
    return BASE | {"posts": [{"center_mm": [0, y], "radius_mm": 4}]}


async def run(out):
    async with workspace(out / "workspace", None) as call:
        motion = await call(
            "four_bar_solve", BASE | {"input_deg": [15 + 0.5 * i for i in range(271)]}
        )
        assert motion["all_closed"]
        (out / "poses.json").write_text(json.dumps([p["pivots_mm"] for p in motion["poses"]]))
        for name, y in [("blocked", 18), ("clear", 58)]:
            travel = await call("four_bar_travel", sweep(y))
            assert travel["status"] == name
            preview = await call(
                "change_preview", {"project": "linkage", "key": name, "source": travel["source"]}
            )
            preview.pop("handle", None)
            (out / (name + ".json")).write_text(
                json.dumps({"travel": travel, "preview": preview}, indent=2)
            )
            root = out / "workspace" / "v2" / preview["run"]
            shutil.copyfile(root / "assembly.step", out / (name + ".step"))
            print(name, travel["model_deg"], preview["run"], preview["can_commit"])
            assert preview["can_commit"] == (name == "clear")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    asyncio.run(run(parser.parse_args().out.resolve()))
