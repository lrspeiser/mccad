"""Make an editable two-part product and check it against an assembled view."""

import argparse
import asyncio
import base64
import shutil
from pathlib import Path

from examples.picture_parts import bracket
from examples.project_transfer import workspace
from examples.three_views import raster, side


async def build(out, exe):
    project = "photo-assembly"
    async with workspace(out, exe) as call:

        async def attach(name, drawing):
            raw = raster(drawing)
            filename = name + ".png"
            (out / filename).write_bytes(raw)
            result = await call(
                "workflow_attach",
                {
                    "project": project,
                    "filename": filename,
                    "content": base64.b64encode(raw).decode(),
                },
            )
            return {
                "attachment": next(
                    r["id"] for r in result["attachments"] if r["filename"] == filename
                )
            }

        refs = bracket()
        base = await attach(
            "foundation",
            {"width": 600, "height": 360, "loops": [[[20, 20], [579, 20], [579, 339], [20, 339]]]},
        )
        top = await attach("top", refs["drawing"])
        front = await attach("front", refs["front"]["drawing"])
        right = await attach("right", side())
        # The front bore is still visible when the bracket rests on its base.
        view = await attach(
            "assembled",
            {
                "width": 600,
                "height": 240,
                "loops": [
                    [
                        [20, 219],
                        [20, 188],
                        [60, 188],
                        [60, 20],
                        [156, 20],
                        [196, 60],
                        [196, 143],
                        [539, 143],
                        [539, 188],
                        [579, 188],
                        [579, 219],
                    ],
                    [[x + 40, y] for x, y in refs["front"]["drawing"]["loops"][1]],
                ],
            },
        )
        data = {
            "project": project,
            "mode": "assembly",
            "width_mm": 140,
            "view": "front",
            "components": [
                {
                    "name": "base",
                    "width_mm": 140,
                    "thickness_mm": 8,
                    "origin_mm": [0, 0, 0],
                    **base,
                },
                {
                    "name": "bracket",
                    "mode": "paired",
                    "width_mm": 120,
                    "origin_mm": [10, 7.5, 8],
                    **top,
                    "front": front,
                    "right": right,
                },
            ],
            **view,
        }
        trace = await call("image_trace", data)
        print(list(trace["source"]["graph"]["parts"]))
        result = await call("image_to_cad", data | {"key": "build"})
        print(result["image_check"]["status"], result["image_check"]["iou"])
        folder = out / "v2" / result["run"]
        for file in ("image-check.json", "image-match.png", "assembly.step", "assembly.glb"):
            shutil.copyfile(folder / file, out / file)
        if not result["can_commit"]:
            raise ValueError("Assembly projection failed. Inspect image-check.json")
        accepted = await call(
            "change_commit",
            {"project": project, "preview": result["handle"], "revision": result["revision"]},
        )
        bundle = await call(
            "project_bundle", {"project": project, "revision": accepted["revision"]}
        )
        shutil.copyfile(out / "v2" / bundle["run"] / bundle["name"], out / "assembled.mccad")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("workspace", type=Path)
    cli.add_argument("--exe")
    args = cli.parse_args()
    asyncio.run(build(args.workspace.resolve(), args.exe))
