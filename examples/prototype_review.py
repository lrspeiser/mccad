"""Replay a private prototype study through a headless or Mac Outpace MCP server."""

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
        "material_identify",
        "roller_survey",
        "roller_recovery",
        "roller_redesign",
        "roller_replay",
        "roller_compare",
        "transfer_3d",
        "transfer_redesign",
        "drive_redesign",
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
    if ("transfer_3d" in spec and "guide_study" not in spec) or (
        "transfer_redesign" in spec and "transfer_3d" not in spec
    ):
        raise ValueError(
            "Run guide_study before transfer_3d and transfer_3d before transfer_redesign"
        )
    if "roller_compare" in spec and not {"roller_survey", "transfer_3d"} <= spec.keys():
        raise ValueError("A roller comparison requires a CAD survey and a 3D transfer reference")
    if (
        ("roller_redesign" in spec or "roller_replay" in spec)
        and "roller_recovery" not in spec
        or "roller_recovery" in spec
        and "roller_survey" not in spec
    ):
        raise ValueError("Run roller_survey before recovery, then redesign")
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
            targets = [task] if method == "video_rig" else [task["cad"]] if task.get("cad") else []
            if "roller_survey" in spec:
                targets.append(spec["roller_survey"])
            if not targets:
                raise ValueError(
                    "Choose video registration or a roller survey for the uploaded STEP"
                )
            if any(
                target.setdefault("source", source["sha256"]) != source["sha256"]
                for target in targets
            ):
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
                guides = await stage("guide_study", spec["guide_study"] | {"handle": measured})
        if "material_identify" in spec:
            material = await stage("material_identify", spec["material_identify"])
        if "transfer_3d" in spec:
            simulation = spec["transfer_3d"] | {"handle": guides, "passages": measured}
            if "event_s" in simulation:
                simulation["track_handle"] = source_handle
            if "material_identify" in spec:
                simulation["material_handle"] = material
            reference = await stage("transfer_3d", simulation)
            if "transfer_redesign" in spec:
                await stage("transfer_redesign", spec["transfer_redesign"] | {"handle": reference})
        if "roller_survey" in spec:
            survey = await stage("roller_survey", spec["roller_survey"])
        if "roller_compare" in spec:
            if "replay_layout" in spec["roller_compare"]:
                spec["roller_compare"]["track_handle"] = source_handle
            comparison = await stage(
                "roller_compare",
                spec["roller_compare"] | {"handle": reference, "survey_handle": survey},
            )
        if "roller_recovery" in spec:
            scenario = spec["roller_recovery"] | {"handle": survey}
            if "material_identify" in spec and "material" not in scenario:
                scenario["material_handle"] = material
            if "gap_s" not in scenario and "roller_compare" in spec:
                scenario["reference_handle"] = comparison
                if "replay_layout" in spec["roller_compare"]:
                    scenario["track_handle"] = source_handle
            run_handle = await stage("roller_recovery", scenario)
            if "roller_redesign" in spec:
                design = await stage(
                    "roller_redesign", spec["roller_redesign"] | {"handle": run_handle}
                )
            if "roller_replay" in spec:
                replay = spec["roller_replay"] | {"handle": run_handle}
                if "roller_redesign" in spec:
                    replay["design_handle"] = design
                await stage("roller_replay", replay)
        if "drive_redesign" in spec:
            await stage("drive_redesign", spec["drive_redesign"])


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
