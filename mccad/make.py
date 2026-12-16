"""Project-local stock counts and millimetre STL exports for the Make panel."""

import hashlib
import math
import os
import sqlite3
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field, model_validator

from .api import outputs
from .packages import publish_files, sha
from .project_parts import Token, result_parts, stored_result
from .studio import board
from .studio.session import load
from .validation import Strict


class MakeRequest(Strict):
    op: Literal["inventory", "count", "stl"]
    run: Token | None = None
    thread: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    revision: int | None = Field(default=None, ge=0)
    item: str | None = Field(default=None, max_length=512)
    pieces: int | None = Field(default=None, ge=0, le=1_000_000_000)
    target: str | None = Field(default=None, max_length=512)
    filename: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}\.step$")

    @model_validator(mode="after")
    def scope(self):
        if bool(self.run) == bool(self.thread):
            raise ValueError("Provide one CAD run or one STEP board")
        if self.thread and self.revision is None:
            raise ValueError("Specify the saved STEP revision")
        if self.op == "count" and not self.item:
            raise ValueError("Choose an inventory item")
        if self.op == "stl":
            if self.thread and (not self.target or self.filename):
                raise ValueError("Select one occurrence on the STEP board")
            if self.run and (not self.filename or self.target):
                raise ValueError("Choose a signed STEP filename")
        return self


def stock(scope, rows, request):
    """Aggregate repeat lines before allocating stock. Missing counts remain unknown."""
    demand = {}
    for key, label, qty in rows:
        if key not in demand:
            demand[key] = {"item": label, "required": 0, "id": key}
        demand[key]["required"] += qty
    if request.op == "count" and request.item not in demand:
        raise ValueError("This file does not require that item")
    root = outputs() / "desktop"
    root.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(root / "inventory.sqlite")
    try:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS counts (scope TEXT, id TEXT, pieces INTEGER, PRIMARY KEY(scope,id))"
            )
            if request.op == "count":
                if request.pieces is None:
                    db.execute("DELETE FROM counts WHERE scope=? AND id=?", (scope, request.item))
                else:
                    db.execute(
                        "INSERT OR REPLACE INTO counts VALUES (?,?,?)",
                        (scope, request.item, request.pieces),
                    )
            current = dict(db.execute("SELECT id,pieces FROM counts WHERE scope=?", (scope,)))
    finally:
        db.close()
    for key, row in demand.items():
        row["have"] = current.get(key)
        row["missing"] = max(row["required"] - current[key], 0) if key in current else None
    return {"items": list(demand.values()), "unit": "pieces", "scope": scope}


def mesh(shape, source):
    import numpy as np

    if not shape.Solids() or not shape.isValid():
        raise ValueError("Export requires valid solid CAD")
    directory = outputs() / "v2"
    directory.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=directory) as temp:
        root = Path(temp) / "export"
        root.mkdir()
        path = root / "model.stl"
        shape.exportStl(str(path), tolerance=0.05, angularTolerance=0.1, relative=False)
        with path.open("rb") as file:
            file.seek(80)
            count = struct.unpack("<I", file.read(4))[0]
            if count == 0 or path.stat().st_size != 84 + 50 * count:
                raise ValueError("Incomplete STL file")
            triangles = np.memmap(
                path, mode="r", dtype=[("xyz", "<f4", 12), ("attribute", "<u2")], offset=84
            )
            if not np.isfinite(triangles["xyz"]).all() or not math.isfinite(shape.Volume()):
                raise ValueError("Non-finite export coordinates")
        return publish_files(
            root,
            {
                "status": "mesh_export",
                "source": source,
                "units": "mm",
                "triangles": count,
                "solids": len(shape.Solids()),
                "filename": "model.stl",
                "release": False,
            },
        )


def make_action(request: MakeRequest) -> dict[str, object]:
    """Local Make panel. List inventory, record pieces (null clears), or export a saved STEP to STL in mm.
    Use the exact run and signed STEP filename or the STEP board thread, revision and one target ID.
    """
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Make uses a local workspace")
    if request.thread:
        with board.board_lock(request.thread) as directory:
            state = load(directory / "state.json")
            if not state or request.revision != state["revision"]:
                raise ValueError("Select a current saved STEP revision")
            index = board.index_at(str(board.source_cache(state["source"])), state["sha"])
            rows = index["items"]
            if request.op != "stl":
                scope = f"step/{request.thread}/{state['sha']}"
                return stock(scope, [(str(row["ref"]), row["name"], 1) for row in rows], request)
            if state.get("draft") or (state.get("job") or {}).get("status") in board.PENDING:
                raise ValueError("Apply or dismiss the pending move before STL export")
            pos = next((i for i, r in enumerate(rows) if r["id"] == request.target), None)
            if pos is None:
                raise ValueError("Choose a single part instance")
            import cadquery as cq

            shape = board.bodies(state["source"], index)[pos]
            shift = state["offsets"].get(request.target, [0, 0, 0])
            shape = shape.moved(cq.Location(cq.Vector(*shift)))
            source = {
                "thread": request.thread,
                "revision": request.revision,
                "target": request.target,
                "sha": state["sha"],
            }
        return mesh(shape, source)
    root, manifest = stored_result(request.run)
    if request.op == "stl":
        file = root / request.filename
        expected = manifest["sha256"].get(request.filename)
        if not expected or not file.is_file() or file.is_symlink() or sha(file) != expected:
            raise ValueError("Select a verified STEP from this result")
        if manifest.get("status") == "preview":
            raise ValueError("Accept a revision before exporting its mesh")
        import cadquery as cq

        shape = cq.Compound.makeCompound(cq.importers.importStep(str(file)).vals())
        return mesh(shape, {"run": request.run, "file": request.filename, "sha": expected})
    bill = result_parts(root, manifest, False)
    scope = f"design/{bill['project'] or request.run}/{manifest.get('branch', 'main')}"

    def identifier(row):
        if row.get("sku") and row.get("vendor"):
            return "sku/" + row["vendor"] + "/" + row["sku"]
        # Unidentified parts cannot inherit stock from a geometrically different revision.
        return "part/" + request.run + "/" + hashlib.sha256(row["id"].encode()).hexdigest()

    return stock(scope, [(identifier(r), r["item"], r["quantity"]) for r in bill["items"]], request)
