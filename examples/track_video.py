"""Inspect footage or run a complete configured study through Outpace's local MCP connection."""

import argparse
import asyncio
import json
import os
from pathlib import Path

from examples.project_transfer import workspace
from examples.reefscape_report import read
from examples.video_carriage import register


async def run(args):
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)

    def save(name, value):
        (folder / name).write_text(json.dumps(value, indent=2) + "\n")

    env = None if args.exe else {"PYTHONPATH": os.getenv("PYTHONPATH", "")}
    async with workspace(args.workspace.resolve(), args.exe, env=env) as call:

        async def export(result, names):
            for name in names:
                if name in result["sha256"]:
                    buf = await read(call, result["handle"], name, result["sha256"][name])
                    (folder / name).write_bytes(buf)

        clip = await register(call, args.video, "video")
        source = None
        if args.step:
            source = await register(call, args.step, "step")
            library = await call("cad_import", source)
            save(
                "instances.json",
                [{"id": row["id"], "names": row["names"]} for row in library["items"]],
            )

        if args.config is None:
            inspection = await call(
                "video_inspect", {"clip": clip, "times_s": args.times, "long_edge": args.long_edge}
            )
            await export(inspection, [k for k in inspection["sha256"] if k.endswith(".jpg")])
            save("inspection.json", inspection["summary"] | {"clip": clip})
            print(folder / "sheet.jpg")
            return
        request = json.loads(args.config.read_text())
        if "clip" in request and request["clip"] != clip:
            raise ValueError(
                "This request belongs to a different clip. Check all image coordinates before removing its clip field."
            )
        request["clip"] = clip
        if source:
            cad = request.get("cad")
            if not cad or cad.setdefault("source", source["sha256"]) != source["sha256"]:
                raise ValueError(
                    "Provide calibration for this exact STEP revision in the cad field."
                )
        result = await call("video_track", request)
        await export(
            result,
            [
                "request.json",
                "info.json",
                "diagnosis.json",
                "observations.json",
                "travel.json",
                "observed.step",
                "intended.step",
            ],
        )
        print(json.dumps(result["summary"], indent=2), flush=True)
        if not args.measure_only:
            replay = await call(
                "video_replay",
                {
                    "handle": result["handle"],
                    "windows": [{"start_s": a, "end_s": b} for a, b in args.window],
                    "speed": args.speed,
                },
            )
            await export(replay, ["annotated.mp4", "preview.jpg", "edit.json"])
            print(folder / "annotated.mp4")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path, help="New private review folder")
    parser.add_argument(
        "--workspace", type=Path, default=Path.home() / ".mccad" / "video-workspace"
    )
    parser.add_argument("--exe", help="Use the Outpace app executable as the MCP server")
    parser.add_argument(
        "--step", type=Path, help="Register the corresponding STEP and list occurrence IDs"
    )
    parser.add_argument(
        "--config", type=Path, help="VideoTrack JSON. Omit to inspect the clip and STEP first."
    )
    parser.add_argument(
        "--times", type=float, nargs="+", default=[], help="Inspection times in source seconds"
    )
    parser.add_argument(
        "--long-edge",
        type=int,
        default=960,
        help="Inspection size. Use the same long_edge in the configuration.",
    )
    parser.add_argument(
        "--window",
        type=float,
        nargs=2,
        action="append",
        default=[],
        metavar=("START", "END"),
        help="Replay interval in source seconds. Repeat in chronological order.",
    )
    parser.add_argument("--speed", type=float, default=1)
    parser.add_argument("--measure-only", action="store_true")
    asyncio.run(run(parser.parse_args()))
