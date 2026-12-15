"""A calibrated three-view regression with a side detail missing from two views."""

import asyncio
import base64
import io
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from examples.picture_parts import bracket
from examples.project_transfer import workspace


def side():
    return {
        "width": 300,
        "height": 208,
        "loops": [[[20, 187], [20, 132], [92, 20], [202, 20], [279, 104], [279, 187]]],
    }


def raster(drawing):
    image = Image.new("RGB", (drawing["width"], drawing["height"]), "white")
    for i, loop in enumerate(drawing["loops"]):
        ImageDraw.Draw(image).polygon([tuple(p) for p in loop], fill="black" if i == 0 else "white")
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


async def build(out, exe=None):
    root = out / "workspace"
    out.mkdir(exist_ok=True, parents=True)
    request = bracket()
    request["project"] = "three-views"
    async with workspace(root, exe) as call:
        for key, drawing in [
            ("top", request.pop("drawing")),
            ("front", request.pop("front")["drawing"]),
            ("right", side()),
        ]:
            data = raster(drawing)
            (out / (key + ".png")).write_bytes(data)
            doc = await call(
                "workflow_attach",
                {
                    "project": request["project"],
                    "filename": key + ".png",
                    "content": base64.b64encode(data).decode(),
                },
            )
            photo = {
                "attachment": next(
                    a["id"] for a in doc["attachments"] if a["filename"] == key + ".png"
                )
            }
            if key == "top":
                request.update(photo)
            else:
                request[key] = photo
        two = await call("image_trace", {k: v for k, v in request.items() if k != "right"})
        for name, params in (
            ("before", {"mode": "proposal", "proposal": two["source"]}),
            ("after", {}),
        ):
            result = await call("image_to_cad", request | params | {"key": name})
            check = result["image_check"]
            folder = out / name
            folder.mkdir(exist_ok=True)
            for f in (
                "image-check.json",
                "image-match.png",
                "front-match.png",
                "right-match.png",
                "assembly.step",
                "assembly.glb",
                "source.json",
            ):
                shutil.copyfile(root / "v2" / result["run"] / f, folder / f)
            print(
                name,
                check["iou"],
                check["front"]["iou"],
                check["right"]["iou"],
                check["checks"],
                result["can_commit"],
                flush=True,
            )
            assert result["can_commit"] == (name == "after")
        accepted = await call(
            "change_commit",
            {
                "project": request["project"],
                "revision": result["revision"],
                "preview": result["handle"],
            },
        )
        bundle = await call(
            "project_bundle", {"project": request["project"], "revision": accepted["revision"]}
        )
        shutil.copyfile(root / "v2" / bundle["run"] / bundle["name"], out / "bracket.mccad")
        (out / "request.json").write_text(json.dumps(request, indent=2))


if __name__ == "__main__":
    asyncio.run(build(Path(sys.argv[1]).resolve()))
