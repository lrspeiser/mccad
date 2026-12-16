"""Assembly workspace for screen gestures. Distinguish occurrences from definitions."""

import base64
import functools
import math
import os
import re
import tempfile
import time
import uuid
import zlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..validation import Strict
from .session import load, root, save
from .stock import digest

CHUNK = 680000
AXES = {"top": (0, 1, 2), "front": (0, 2, 1), "right": (1, 2, 0)}


class Command(Strict):
    op: Literal[
        "open",
        "mesh",
        "click",
        "select",
        "preview",
        "apply",
        "status",
        "undo",
        "resume",
        "list",
        "cancel",
        "explore",
        "sweep",
        "wire",
        "unwire",
        "parts",
    ]
    source: str = Field(default="kitbot", pattern="^(kitbot|sample|[a-f0-9]{32})$")
    title: str = Field(default="", max_length=300)
    chunk: int = Field(default=0, ge=0, le=2048)
    revision: int = Field(default=0, ge=0)
    view: Literal["top", "front", "right", "orbit"] = "top"
    # Right and up in world coordinates for the viewer's orthographic camera.
    plane: list[Annotated[list[float], Field(min_length=3, max_length=3)]] | None = Field(
        default=None, min_length=2, max_length=2
    )
    reproject: bool = False
    # All stroke coordinates are in the two projected world axes, in mm.
    stroke: list[Annotated[list[float], Field(min_length=2, max_length=2)]] = Field(
        default_factory=list, max_length=500
    )
    hits: dict[str, Annotated[list[int], Field(min_length=2, max_length=2)]] = Field(
        default_factory=dict, max_length=25000
    )
    target: str = Field(default="", max_length=512)
    sink: str = Field(default="", max_length=512)
    label: str = Field(default="", max_length=80)
    range_mm: float = Field(default=25, ge=0.01, le=10000)
    gap_mm: float = Field(default=1, ge=0, le=10000)
    token: str = Field(default="", pattern="^([0-9a-f]{32})?$")


def folder(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("Invalid workspace")
    return root() / "boards" / name


def board_lock(name):
    import contextlib
    import fcntl

    @contextlib.contextmanager
    def locked():
        path = folder(name)
        path.mkdir(exist_ok=True, parents=True)
        with (path / "lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield path

    return locked()


def custom(key):
    if key == "sample":
        return Path(__file__).parent / "assets" / "enclosure.step"
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise ValueError("Invalid import ID")
    directory = root() / "imports"
    file = directory / (key + ".step")
    if file.is_symlink() or not file.is_file():
        raise ValueError("Open a local STEP file first")
    return file


def source_cache(key):
    if key in {"kitbot", "sample"}:
        return root() / "assets" / key
    return custom(key).with_suffix("")


def prepare(key):
    if key == "kitbot":
        from .stock import prepare as reference

        return reference(root() / "assets", "kitbot")
    import cadquery as cq

    from ..exchange import components, read, transform
    from ..solids import extents

    path = custom(key)
    dest = source_cache(key)
    dest.mkdir(exist_ok=True, parents=True)
    prev = load(dest / "index.json")
    sha = digest(path)
    if (
        prev
        and prev["sha256"] == sha
        and (dest / "geometry.bin").is_file()
        and prev["geometry_sha256"] == digest(dest / "geometry.bin")
    ):
        return prev
    rows = []
    pieces = []
    for address, ref, names, loc, shape in components(read(path, {})):
        solid = shape.located(loc)
        if not solid.Vertices():
            raise ValueError(f"Occurrence {address} has no usable geometry. Check the STEP file.")
        rows.append(
            {
                "id": address,
                "ref": ref,
                "name": names[-1],
                "parents": names[:-1],
                "matrix": transform(loc),
                "box": [round(v, 6) for v in extents(solid)],
            }
        )
        pieces.append(solid)
    if not rows:
        raise ValueError("No assembly occurrences found")
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        result = Path(tmp) / "geometry.bin"
        cq.Compound.makeCompound(pieces).exportBin(str(result))
        os.replace(result, dest / "geometry.bin")
        index = {"items": rows, "sha256": sha, "geometry_sha256": digest(dest / "geometry.bin")}
        save(dest / "index.json", index)
    return index


def bodies(key, index):
    import cadquery as cq

    path = source_cache(key) / "geometry.bin"
    if digest(path) != index["geometry_sha256"]:
        raise ValueError("CAD geometry changed. Reopen the source.")
    pieces = list(cq.Shape.importBin(str(path)))
    if len(pieces) != len(index["items"]):
        raise ValueError("Occurrence count changed")
    return pieces


def meshes(key, index):
    """One tessellation per unique definition, shared by repeated occurrences."""
    import cadquery as cq
    import numpy as np

    dest = source_cache(key)
    data = dest / "mesh-v1.bin"
    info = load(dest / "mesh-v1.json")
    if (
        info
        and info["source"] == index["geometry_sha256"]
        and data.is_file()
        and info["sha"] == digest(data)
    ):
        return info
    binary = bytearray()
    definitions = {}
    for row, piece in zip(index["items"], bodies(key, index), strict=True):
        ref = str(row["ref"])
        if ref in definitions:
            continue
        raw = piece.located(cq.Location())
        vertices, triangles = raw.tessellate(0.38, 0.48)
        if not triangles:
            raise ValueError("This viewer needs solid or surface components")
        points = np.asarray([v.toTuple() for v in vertices], dtype="<f4")
        faces = np.asarray(triangles, dtype="<u4")
        definitions[ref] = [len(binary), len(points), faces.size]
        binary.extend(points.tobytes())
        binary.extend(faces.tobytes())
    payload = zlib.compress(binary, 3)
    with tempfile.TemporaryDirectory(dir=dest) as tempdir:
        new = Path(tempdir) / "mesh-v1.bin"
        new.write_bytes(payload)
        os.replace(new, data)
    info = {
        "source": index["geometry_sha256"],
        "sha": digest(data),
        "definitions": definitions,
        "size": len(payload),
        "chunks": math.ceil(len(payload) / CHUNK),
    }
    save(dest / "mesh-v1.json", info)
    return info


@functools.lru_cache(4)
def index_at(path, sha):
    data = load(Path(path) / "index.json")
    if not data or data["sha256"] != sha:
        raise ValueError("The assembly source has changed")
    return data


def snapshot(s):
    return {
        k: s[k] for k in ("title", "source", "sha", "revision", "offsets", "history", "job")
    } | {"wires": s.get("wires", [])}


def load_view(s):
    directory = source_cache(s["source"])
    idx = index_at(str(directory), s["sha"])
    return snapshot(s) | {"items": idx["items"], "mesh": meshes(s["source"], idx)}


def handle(thread, cmd):
    if cmd.op == "list":
        recent = sorted(
            (root() / "boards").glob("*/state.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        boards, assemblies = [], []
        counts = {}
        for path in recent:
            try:
                state = load(path)
                key = state["source"], state["sha"]
                directory = source_cache(state["source"])
                if not (directory / "geometry.bin").is_file():
                    continue
                if key not in counts:
                    counts[key] = len(index_at(str(directory), state["sha"])["items"])
                boards.append([path.parent.name, state["title"]])
                if counts[key] > 1:
                    assemblies.append(path.parent.name)
            except (KeyError, TypeError, ValueError, OSError):
                # An unavailable import must not prevent other studies from reopening.
                continue
        return {"boards": boards, "assemblies": assemblies}
    with board_lock(thread) as directory:
        file = directory / "state.json"
        s = load(file)
        if cmd.op == "open":
            if s:
                raise ValueError("Choose a new workspace for a new source")
            idx = prepare(cmd.source)
            s = {
                "title": "FIRST KitBot 2026"
                if cmd.source == "kitbot"
                else cmd.title or "Imported STEP",
                "source": cmd.source,
                "sha": idx["sha256"],
                "revision": 0,
                "offsets": {},
                "history": [],
                "job": None,
            }
            result = load_view(s)
            save(file, s)
            return result
        if not s:
            raise ValueError("Open an assembly first")
        if cmd.op == "resume":
            return load_view(s)
        if cmd.op == "mesh":
            with (source_cache(s["source"]) / "mesh-v1.bin").open("rb") as f:
                f.seek(CHUNK * cmd.chunk)
                return {"data": base64.b64encode(f.read(CHUNK)).decode()}
        job = s.get("job") or {}
        if job.get("status") in PENDING:
            try:
                os.kill(job["pid"], 0)
            except ProcessLookupError:
                job.update(
                    status="failed", error="The check stopped. Original retained. Try again."
                )
                save(file, s)
        if cmd.op == "status":
            return snapshot(s)
        result = edit(thread, directory, s, cmd)
        save(file, s)
        return result


def span(items, offsets):
    return [
        (min if i < 3 else max)(
            row["box"][i] + offsets.get(row["id"], [0, 0, 0])[i % 3] for row in items
        )
        for i in range(6)
    ]


def group(rows, target):
    return [r for r in rows if r["id"] == target or r["id"].startswith(target + ".")]


def inspect_placement(pin, cursor=0, search=""):
    """Read only the board revision the user was viewing when they sent the question."""
    if cursor < 0 or len(search) > 200:
        raise ValueError("Supply a nonnegative cursor and at most 200 search characters")
    with board_lock(pin.thread) as directory:
        state = load(directory / "state.json")
        if not state or (state["sha"], state["revision"]) != (pin.sha, pin.revision):
            raise ValueError("The STEP file changed. Reopen it and ask again.")
        rows = index_at(str(source_cache(state["source"])), pin.sha)["items"]
        offsets = state["offsets"]
        selected = group(rows, pin.target) if pin.target else []
        if pin.target and not selected:
            raise ValueError("The selection does not exist in this STEP file")
        matches = [
            row for row in rows if search.casefold() in (row["id"] + " " + row["name"]).casefold()
        ]
        return {
            "title": state["title"],
            "revision": pin.revision,
            "occurrences": len(rows),
            "wires": state.get("wires", []),
            "bounds_mm": span(rows, offsets),
            "selection": {
                "id": pin.target,
                "occurrences": len(selected),
                "bounds_mm": span(selected, offsets),
                "sample_names": [row["name"] for row in selected[:5]],
            }
            if selected
            else None,
            "matches": len(matches),
            "parts": [
                {"id": row["id"], "name": row["name"], "bounds_mm": span([row], offsets)}
                for row in matches[cursor : cursor + 20]
            ],
            "next_cursor": cursor + 20 if cursor + 20 < len(matches) else None,
        }


def center(box):
    return [(box[i] + box[i + 3]) / 2 for i in range(3)]


def dot(x, y):
    return sum(a * b for a, b in zip(x, y, strict=True))


def basis(cmd):
    if cmd.view != "orbit":
        if cmd.plane is not None:
            raise ValueError("Use the preset projection.")
        return [[float(i == j) for j in range(3)] for i in AXES[cmd.view][:2]]
    if cmd.plane is None:
        raise ValueError("Missing orbit projection.")
    u, v = cmd.plane
    if abs(dot(u, u) - 1) > 1e-7 or abs(dot(v, v) - 1) > 1e-7 or abs(dot(u, v)) > 1e-7:
        raise ValueError("Camera axes must be orthonormal.")
    return cmd.plane


def rank(rows, offsets, cmd):
    # ID-buffer counts are measured on the same depth-tested image as the CAD view.
    camera = basis(cmd)
    click = cmd.op == "click"
    if click:
        if len(cmd.hits) != 1 or len(cmd.stroke) != 1 or list(cmd.hits.values()) != [[1, 1]]:
            raise ValueError("Click one visible part.")
    elif len(cmd.stroke) < 8 or not cmd.hits:
        raise ValueError("Draw a closed loop around a visible part.")
    x, y = zip(*cmd.stroke, strict=True)
    w, h = max(x) - min(x), max(y) - min(y)
    if not click and (
        min(w, h) < 1e-5 or math.dist(cmd.stroke[0], cmd.stroke[-1]) > 0.44 * math.hypot(w, h)
    ):
        raise ValueError("Close the circle around the part.")
    cx, cy = (max(x) + min(x)) / 2, (max(y) + min(y)) / 2
    total = sum(a for a, b in cmd.hits.values() if 0 < a <= b)
    if not total:
        raise ValueError("Select a visible part.")
    options = []
    lookup = {row["id"]: row for row in rows}
    for key, (inside, visible) in cmd.hits.items():
        if key not in lookup or not 0 < inside <= visible:
            continue
        row = lookup[key]
        box = span([row], offsets)
        mid = center(box)
        size = [box[i + 3] - box[i] for i in range(3)]
        # Project the eight box corners by summing each axis' contribution.
        bw, bh = [dot(list(map(abs, axis)), size) for axis in camera]
        dx, dy = abs(dot(camera[0], mid) - cx), abs(dot(camera[1], mid) - cy)
        if dx > (bw + w) * 0.5 + 1e-4 or dy > (bh + h) * 0.5 + 1e-4:
            continue
        score = 1.0
        if not click:
            mismatch = sum(
                abs(math.log(max(0.001, extent / span_mm)))
                for extent, span_mm in ((bw, w), (bh, h))
            )
            score = (
                0.55 * inside / total
                + 0.19 * inside / visible
                + 0.14 * math.exp(-mismatch)
                + 0.12 * math.exp(-5 * math.hypot(dx / w, dy / h))
            )
        options.append(
            {"id": key, "name": row["name"], "count": 1, "score": round(score, 5), "center": mid}
        )
    options.sort(key=lambda r: -r["score"])
    if not options:
        raise ValueError("No visible part there. Try another view.")
    ambiguous = len(options) > 1 and (
        options[0]["score"] - options[1]["score"] < 0.1 or options[0]["score"] < 0.33
    )
    # Preserve every visible hit. Pagination is a presentation choice, not a selection limit.
    parents = {}
    for obj in options:
        row = lookup[obj["id"]]
        ids = obj["id"].split(".")
        for n in range(len(ids) - 1, 0, -1):
            parents.setdefault(".".join(ids[:n]), row["parents"][n - 1])
    groups = {k: [] for k in parents}
    for row in rows:
        key = row["id"]
        while "." in key:
            key = key.rsplit(".", 1)[0]
            if key in groups:
                groups[key].append(row)
    for key, members in groups.items():
        if 1 < len(members) < len(rows):
            options.append(
                {
                    "id": key,
                    "name": parents[key],
                    "count": len(members),
                    "center": center(span(members, offsets)),
                }
            )
    return {
        "token": uuid.uuid4().hex,
        "candidates": options,
        "ambiguous": ambiguous,
        "view": cmd.view,
        "plane": cmd.plane,
        "kind": "click" if click else "lasso",
        "circle": cmd.stroke,
    }


def tip(points):
    if len(points) < 2:
        raise ValueError("Draw a direction and distance.")
    # A user can drag a shaft or double back to draw the arrowhead.
    start = points[0]
    far = max(range(len(points)), key=lambda i: math.dist(start, points[i]))
    length = math.dist(start, points[far])
    if length < 1e-5:
        raise ValueError("Draw a longer arrow.")
    return points[far] if math.dist(start, points[-1]) < 0.94 * length else points[-1]


def preview(s, rows, cmd):
    pick = s.get("pick")
    camera = basis(cmd)
    if (
        not pick
        or cmd.token != pick["token"]
        or (not cmd.reproject and (cmd.view != pick["view"] or cmd.plane != pick.get("plane")))
    ):
        raise ValueError("The view or selection changed. Circle again.")
    choice = next((r for r in pick["candidates"] if r["id"] == cmd.target), None)
    if not choice:
        raise ValueError("Select a part or group from the circle.")
    point = tip(cmd.stroke)
    # Translate only within the current screen plane. Keep depth exactly as selected.
    shift = [coord - dot(axis, choice["center"]) for coord, axis in zip(point, camera, strict=True)]
    delta = [
        round(sum(axis[i] * d for axis, d in zip(camera, shift, strict=True)), 6) for i in range(3)
    ]
    length = math.hypot(*delta)
    if not 1e-4 <= length <= 1e7:
        raise ValueError("Draw the arrow to a different point.")
    chosen = group(rows, choice["id"])
    return {
        "id": uuid.uuid4().hex,
        "target": choice["id"],
        "name": choice["name"],
        "view": cmd.view,
        "members": [row["id"] for row in chosen],
        "from": choice["center"],
        "delta": delta,
        "distance": round(length, 5),
        "to": [x + y for x, y in zip(choice["center"], delta, strict=True)],
        "circle": pick["circle"],
        "plane": cmd.plane,
        "selection_view": pick["view"],
        "selection_plane": pick.get("plane"),
        "arrow": cmd.stroke,
        "parent": s["revision"],
    }


def updated(offsets, edit, sign=1):
    next_offsets = dict(offsets)
    for key in edit["members"]:
        shift = [
            round(v + sign * d, 6)
            for v, d in zip(offsets.get(key, [0.0, 0.0, 0.0]), edit["delta"], strict=True)
        ]
        if any(shift):
            next_offsets[key] = shift
        else:
            next_offsets.pop(key, None)
    return next_offsets


PENDING = {"checking", "exporting", "reading"}


def edit(thread, directory, s, cmd):
    job = s.get("job") or {}
    # The exact move can finish verification between a key press and the board lock.
    # Never pop a different move, even if another client just changed this file.
    pinned = cmd.op == "undo" and cmd.token
    just_finished = (
        pinned
        and job.get("id") == cmd.token
        and job.get("status") == "ready"
        and s["revision"] == cmd.revision + 1
    )
    if cmd.revision != s["revision"] and not just_finished:
        raise ValueError("This assembly has changed. Reopen it before editing.")
    if pinned and job.get("id") == cmd.token and job.get("status") in PENDING:
        job.update(status="cancelled")
        return snapshot(s)
    if cmd.op == "cancel" and job.get("status") in PENDING and job.get("id") == cmd.token:
        job.update(status="cancelled")
        return snapshot(s)
    if job.get("status") in PENDING:
        raise ValueError("Wait for the current check, or cancel it.")
    if cmd.op == "undo":
        if pinned and (s.get("draft") or {}).get("id") == cmd.token:
            s.pop("draft")
            return snapshot(s)
        if pinned and job.get("id") == cmd.token and job.get("status") in {"failed", "cancelled"}:
            return snapshot(s)
        if pinned and (not s["history"] or s["history"][-1].get("id") != cmd.token):
            raise ValueError("This move is no longer current. Reopen the STEP before undoing.")
        if not s["history"]:
            raise ValueError("Already at the original assembly")
        prior = s["history"].pop()
        s.update(
            offsets=updated(s["offsets"], prior["edit"], -1), job=None, revision=s["revision"] + 1
        )
        s.pop("pick", None)
        s.pop("draft", None)
        return snapshot(s)
    rows = index_at(str(source_cache(s["source"])), s["sha"])["items"]
    if cmd.op == "parts":
        return {
            "revision": s["revision"],
            "wires": s.get("wires", []),
            "parts": [
                {"id": row["id"], "name": row["name"], "box": span([row], s["offsets"])}
                for row in rows
            ],
        }
    if cmd.op in {"wire", "unwire"}:
        from .placement import connect

        connect(s.setdefault("wires", []), {r["id"] for r in rows}, cmd)
        return snapshot(s)
    if cmd.op in {"explore", "sweep"}:
        from .placement import explore, sweep

        draft = s.get("draft")
        if cmd.op == "sweep" and (
            not draft or cmd.token != draft["id"] or draft["parent"] != s["revision"]
        ):
            raise ValueError("Preview a fresh move before checking its path.")
        selected = group(rows, cmd.target if cmd.op == "explore" else draft["target"])
        if not selected:
            raise ValueError("Select an existing part or subgroup.")
        ids = {r["id"] for r in selected}
        moving = span(selected, s["offsets"])
        fixed = {r["id"]: span([r], s["offsets"]) for r in rows if r["id"] not in ids}
        if cmd.op == "explore":
            return explore(moving, fixed, AXES.get(cmd.view), cmd)
        return sweep(moving, fixed, draft)
    if cmd.op in {"select", "click"}:
        s["pick"] = rank(rows, s["offsets"], cmd)
        s.pop("draft", None)
        return s["pick"]
    if cmd.op == "preview":
        s["draft"] = preview(s, rows, cmd)
        return s["draft"]
    draft = s.get("draft")
    if (
        cmd.op != "apply"
        or not draft
        or draft["id"] != cmd.token
        or draft["parent"] != s["revision"]
    ):
        raise ValueError("Preview a fresh arrow first.")
    import subprocess
    import sys
    import threading

    s["job"] = {"id": cmd.token, "status": "checking", "edit": draft, "start": time.time()}
    s.pop("draft")
    dst = directory / cmd.token
    dst.mkdir()
    app = os.environ.get("MCCAD_EXECUTABLE")
    launch = (
        [app, "--studio-assembly"] if app else [sys.executable, "-m", "mccad.studio.assembly_job"]
    )
    with (dst / "check.log").open("ab") as log:
        process = subprocess.Popen(
            [*launch, thread, cmd.token],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            close_fds=True,
        )
    s["job"]["pid"] = process.pid
    threading.Thread(target=process.wait, daemon=True).start()
    return snapshot(s)


class PlacementCommand(Command):
    op: Literal[
        "parts",
        "explore",
        "wire",
        "unwire",
        "sweep",
        "status",
        "click",
        "select",
        "preview",
        "apply",
        "undo",
        "cancel",
    ]


class PlacementRequest(Strict):
    thread: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    command: PlacementCommand


def placement_action(request: PlacementRequest) -> dict[str, object]:
    """Inspect or edit a local STEP board. Read status and parts first. Explore ranks offsets in mm.
    Click and preview before sweep or apply. Wire uses occurrence IDs, not pin assignments.
    """
    if os.environ.get("MCCAD_TEAM") == "1" or os.environ.get("MCCAD_PROJECTS"):
        raise ValueError("STEP boards belong to the local desktop workspace.")
    return handle(request.thread, request.command)
