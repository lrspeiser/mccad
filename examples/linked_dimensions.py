"""Generate a constrained part, resize it twice and project the STEP via MCP. No AI or commits."""

import argparse
import asyncio
import base64
import json
from pathlib import Path

from examples.project_transfer import workspace


async def replay(folder, executable):
    data = json.loads(
        Path(__file__).with_name("sketch-chat").joinpath("constrained.json").read_text()
    )
    async with workspace(folder, executable) as call:
        ink = await call("sketch_submit", data)
        scope = {"project": data["project"]}
        for stage, edit in enumerate(
            [
                {
                    "sketch": ink["sketch"],
                    "values": {"width": 80, "depth": 45, "height": 8, "diameter": 6},
                },
                {"feature": "board_stock", "values": {"width": 120, "height": 15}},
                {"feature": "board_hole_1", "values": {"diameter": 14}},
            ],
            1,
        ):
            result = await call("drawing_preview", scope | {"edit": edit})
            if not result["can_commit"]:
                raise ValueError("Inspect the failed geometry preview")
            scope["viewed_run"] = result["run"]
            view = await call("drawing_inspect", scope | {"include_png": True})
            print(stage, view["features"], view["reference_mm"], flush=True)
            (folder / f"projection-{stage}.png").write_bytes(
                base64.b64decode(view["background_png"])
            )
            model = folder / "v2" / result["run"] / "assembly.step"
            (folder / f"preview-{stage}.step").write_bytes(model.read_bytes())
        if (
            view["reference_mm"] != [120, 45, 15]
            or view["features"]["board_hole_1"]["diameter"] != 14
        ):
            raise ValueError("Unexpected final dimensions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new folder for this private workspace")
    parser.add_argument("--app", help="Path to Outpace.app/Contents/MacOS/McCAD")
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True)
    asyncio.run(replay(args.output.resolve(), args.app))
