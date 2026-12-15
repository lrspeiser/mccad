"""Replay a private prototype study through a headless or Mac McCAD MCP server."""

import argparse
import asyncio
import json
import os
from pathlib import Path

from examples.project_transfer import workspace
from examples.reefscape_report import read
from examples.video_carriage import register


async def run(args):
    spec = json.loads(args.config.read_bytes())
    unknown = set(spec) - {
        "video_track",
        "video_rig",
        "video_signals",
        "guide_observe",
        "guide_study",
    }
    if unknown or len(set(spec) & {"video_rig", "video_track"}) != 1:
        raise ValueError("Use one tracking method plus optional signals and guide steps")
    if (
        "guide_study" in spec
        and "guide_observe" not in spec
        or "guide_observe" in spec
        and "video_track" not in spec
    ):
        raise ValueError("A guide study requires object tracks followed by station measurements")
    folder = args.output.resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    env = None if args.exe else {"PYTHONPATH": os.getenv("PYTHONPATH", "")}
    async with workspace(args.workspace.resolve(), args.exe, env=env) as call:
        clip = await register(call, args.video, "video")
        method = "video_rig" if "video_rig" in spec else "video_track"
        task = spec[method]
        if task.setdefault("clip", clip) != clip:
            raise ValueError("This configuration belongs to a different video")
        if args.step:
            source = await register(call, args.step, "step")
            await call("cad_import", source)
            target = task if method == "video_rig" else task["cad"]
            if target.setdefault("source", source["sha256"]) != source["sha256"]:
                raise ValueError("STEP revision differs from configuration")

        async def stage(name, params):
            result = await call(name, params)
            destination = folder / name
            destination.mkdir(mode=0o700)
            for key, digest in result["sha256"].items():
                if key.endswith((".mp4", ".json", ".step", ".xml", ".csv", ".jpg")):
                    (destination / key).write_bytes(await read(call, result["handle"], key, digest))
            print(name, destination, flush=True)
            return result["handle"]

        source_handle = await stage(method, task)
        if "video_signals" in spec:
            await stage("video_signals", spec["video_signals"] | {"handle": source_handle})
        if "guide_observe" in spec:
            measured = await stage(
                "guide_observe", spec["guide_observe"] | {"handle": source_handle}
            )
            if "guide_study" in spec:
                await stage("guide_study", spec["guide_study"] | {"handle": measured})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--step", type=Path)
    parser.add_argument(
        "--workspace", type=Path, default=Path.home() / ".mccad" / "video-workspace"
    )
    parser.add_argument("--exe")
    asyncio.run(run(parser.parse_args()))
