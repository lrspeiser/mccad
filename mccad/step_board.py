"""Render current STEP placements into an orthographic markup board."""

import base64
import io
import os
import zlib

from PIL import Image
from pydantic import Field

from .sketch_chat import Ink, SketchInput, _shape
from .studio.board import board_lock, index_at, load, meshes, save, source_cache, span
from .validation import Strict
from .whiteboard import render, validate


class StepBoard(Strict):
    thread: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    revision: int = Field(ge=0)
    strokes: list[Ink] | None = Field(default=None, max_length=128)
    include_png: bool = True


def project_mesh(state, idx, bounds):
    import numpy as np

    source = state["source"]
    info = meshes(source, idx)
    data = zlib.decompress((source_cache(source) / "mesh-v1.bin").read_bytes())

    def batches():
        for row in idx["items"]:
            offset, n, count = info["definitions"][str(row["ref"])]
            xyz = np.frombuffer(data, dtype="<f4", count=n * 3, offset=offset).reshape(-1, 3)
            faces = np.frombuffer(data, dtype="<u4", count=count, offset=offset + n * 12).reshape(
                -1, 3
            )
            mat = np.array(row["matrix"])[:3]
            world = xyz @ mat[:, :3].T + mat[:, 3] + state["offsets"].get(row["id"], [0, 0, 0])
            yield world, faces

    return raster(bounds, batches())


def raster(bounds, batches):
    import cv2
    import numpy as np

    center = (np.array(bounds[3:]) + bounds[:3]) / 2
    scale = 536 / max(0.001, max(np.array(bounds[3:]) - bounds[:3]))
    images = [np.full((720, 720, 3), 247, dtype=np.uint8) for _ in range(3)]
    for world, faces in batches:
        world = (world - center) * scale
        for image, (i, j) in zip(images, ((0, 2), (1, 2), (0, 1)), strict=True):
            pts = np.rint(360 + world[:, [i, j]] * [1, -1]).astype(np.int32)
            mask = np.zeros((720, 720), dtype=np.uint8)
            for triangle in pts[faces]:
                cv2.fillConvexPoly(mask, triangle, 255)
            image[mask > 0] = (178, 204, 213)
            contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(image, contours, -1, (51, 82, 96), 2)
    return Image.fromarray(np.hstack(images))


def native_views(root, manifest):
    import tempfile
    from pathlib import Path

    import cadquery as cq
    import numpy as np

    from .delivery import signed_bytes

    with tempfile.TemporaryDirectory() as scratch:
        file = Path(scratch) / "assembly.step"
        file.write_bytes(signed_bytes(root, manifest, "assembly.step"))
        shape = cq.Compound.makeCompound(cq.importers.importStep(str(file)).vals())
    box = shape.BoundingBox()
    bounds = [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax]

    def batches():
        for part in shape.Solids():
            vertices, triangles = part.tessellate(0.15, 0.18)
            if triangles:
                yield np.array([p.toTuple() for p in vertices]), np.array(triangles)

    payload = io.BytesIO()
    raster(bounds, batches()).save(payload, format="PNG")
    return {
        "background_png": base64.b64encode(payload.getvalue()).decode(),
        "reference_mm": [round(x, 4) for x in (box.xlen, box.ylen, box.zlen)],
    }


def drawing_step(request: StepBoard) -> dict[str, object]:
    """Open a STEP placement thread at its current revision. Omit strokes to read, send a full list to save markup. Dimensions are reference spans. Never changes STEP geometry."""
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Open STEP drawings in the local workspace")
    with board_lock(request.thread) as path:
        state = load(path / "state.json")
        if not state or state["revision"] != request.revision:
            raise ValueError("Reopen the drawing on the current placement revision")
        idx = index_at(str(source_cache(state["source"])), state["sha"])
        box = span(idx["items"], state["offsets"])
        record = path / f"drawing-{state['sha']}-{request.revision}.json"
        marks = request.strokes
        if marks is None:
            marks = [Ink.model_validate(s) for s in load(record, [])]
        ink = [s.model_dump(exclude_none=True) for s in marks]
        board = None
        if marks:
            board = SketchInput(project="step-board", width=720, height=720, strokes=marks)
            if not validate(board) or sum(len(s.points) for s in marks) > 16384:
                raise ValueError("Use linked STEP markup with at most 16384 points")
        if request.strokes is not None:
            save(record, ink)
    result = {
        "revision": request.revision,
        "sha": state["sha"],
        "reference_mm": [round(box[i + 3] - box[i], 4) for i in range(3)],
        "strokes": ink,
    }
    if request.include_png:
        bg = project_mesh(state, idx, box)
        for key, image in [
            ("background_png", bg),
            ("annotated_png", render(board, bg, True, _shape) if board else bg),
        ]:
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            result[key] = base64.b64encode(buffer.getvalue()).decode()
    return result
