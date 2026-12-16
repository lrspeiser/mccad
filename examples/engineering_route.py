"""Rebuild a two-net front copper route, replay a connector move and export review files via MCP."""

import argparse
import asyncio
import base64
import hashlib
import os
import shutil
from pathlib import Path

from examples.eda_fit import board
from examples.project_transfer import workspace


def unrouted():
    return board().split("      (segment", 1)[0].replace("(at 5 5)", "(at 37 12)") + ")\n"


async def run(out):
    env = {k: os.environ[k] for k in ("MCCAD_KICAD_CLI",) if k in os.environ}
    async with workspace(out / "workspace", None, env=env) as call:
        raw = unrouted().encode()
        data = {"format": "kicad_pcb", "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
        await call("artifact_register", data | {"data_base64": base64.b64encode(raw).decode()})
        original = await call("eda_import", {"board": data})
        (out / "original.kicad_pcb").write_bytes(raw)
        moved = await call(
            "eda_plan", {"handle": original["handle"], "ref": "J1", "at_mm": [47, 20]}
        )
        for name, source in [("first", original), ("moved", moved)]:
            item = await call(
                "eda_route",
                {
                    "handle": source["handle"],
                    "nets": ["SENSOR", "GND"],
                    "match": [{"first": "SENSOR", "second": "GND", "max_skew_mm": 1}],
                },
            )
            print(name, item["routing"], flush=True)
            root = out / "workspace" / "v2" / item["run"]
            for file in ["board.kicad_pcb", "board.step", "routing.json", "kicad-drc.json"]:
                if (root / file).is_file():
                    shutil.copyfile(root / file, out / (name + "-" + file))
            if name == "moved" and item["routing"]["status"] == "review":
                exported = await call(
                    "eda_export", {"handle": item["handle"], "manufacturing": True}
                )
                print(exported["export"], flush=True)
                dest = out / "review"
                dest.mkdir(exist_ok=True)
                for f in [
                    *exported["export"]["fabrication_files"],
                    "board.kicad_pcb",
                    "board.step",
                    "eda-export.json",
                    "kicad-drc.json",
                ]:
                    shutil.copyfile(out / "workspace" / "v2" / exported["run"] / f, dest / f)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    asyncio.run(run(parser.parse_args().out.resolve()))
