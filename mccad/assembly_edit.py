"""Immutable assembly revisions for installed STEP, IGES and BREP geometry."""

import json
import os
import subprocess
import sys
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .api import outputs, worker_env
from .imports import home, source_file
from .packages import Artifact, artifact, index_large_files, save, sha
from .revisions import Missing, sign
from .validation import Strict

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Handle = Annotated[str, Field(pattern=r"^[0-9a-f]{32}\.[0-9a-f]{64}$")]
Instance = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,200}$")]
Vector = Annotated[list[float], Field(min_length=3, max_length=3)]
WORKERS = BoundedSemaphore(2)


class Pose(Strict):
    translation_mm: Vector = Field(default_factory=lambda: [0, 0, 0])
    axis: Vector = Field(default_factory=lambda: [0, 0, 1])
    angle_deg: float = Field(default=0, ge=-360, le=360)
    pivot_mm: Vector = Field(default_factory=lambda: [0, 0, 0])

    @model_validator(mode="after")
    def nonzero_axis(self):
        from math import hypot

        if not hypot(*self.axis) > 1e-9:
            raise ValueError("rotation axis must be nonzero")
        return self

    def location(self):
        import cadquery as cq

        return (
            cq.Location(tuple(self.translation_mm))
            * cq.Location(tuple(self.pivot_mm))
            * cq.Location((0, 0, 0), tuple(self.axis), self.angle_deg)
            * cq.Location(tuple(-x for x in self.pivot_mm))
        )


class Suppress(Strict):
    op: Literal["suppress"]
    target: Instance


class Move(Strict):
    op: Literal["move"]
    target: Instance
    pose: Pose


class Insert(Strict):
    op: Literal["insert"]
    donor: Digest
    select: Instance | None = None
    parent: Instance | None = None
    name: str = Field(min_length=1, max_length=100)
    pose: Pose = Field(default_factory=Pose)


class Replace(Strict):
    op: Literal["replace"]
    target: Instance
    donor: Digest
    select: Instance | None = None
    name: str = Field(min_length=1, max_length=100)


Operation = Annotated[Suppress | Move | Insert | Replace, Field(discriminator="op")]


class AssemblyEdit(Strict):
    source: Digest | None = None
    base: Handle | None = None
    operations: list[Operation] = Field(min_length=1, max_length=100)
    require_retained: list[Instance] = Field(default_factory=list, max_length=100)
    preview: bool = True

    @model_validator(mode="after")
    def one_base(self):
        if (self.source is None) == (self.base is None):
            raise ValueError("supply exactly one source digest or signed revision handle")
        return self


class AssemblyRevision(Strict):
    handle: Handle
    target: Instance | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


def installed(source):
    from .step_instances import groups_for, parent_id

    base = home(source)
    if not (base / "source.handle").is_file():
        raise Missing("CAD source is not installed")
    if sha(source_file(base)) != source:
        raise ValueError("installed CAD bytes changed")
    handle = (base / "source.handle").read_text()
    artifact(Artifact(handle=handle, name="tree.json", limit=1))
    path = outputs() / "v2" / handle.split(".", 1)[0] / "tree.json"
    tree = json.loads(path.read_text())
    if tree["source"] != source:
        raise ValueError("installed tree belongs to a different source")
    definitions = {
        source + ":" + ref: meta | {"source": source, "library_ref": ref}
        for ref, meta in tree["definitions"].items()
    }
    return {
        "source": source,
        "groups": groups_for(tree),
        "definitions": definitions,
        "instances": [
            row | {"ref": source + ":" + row["ref"], "parent": parent_id(row)}
            for row in tree["instances"]
        ],
        "next_insert": 0,
    }


def revision(handle):
    artifact(Artifact(handle=handle, name="edit-tree.json", limit=1))
    root = outputs() / "v2" / handle.split(".", 1)[0]
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest.get("variant") != "assembly-edit":
        raise ValueError("bundle is not an assembly revision")
    return manifest, json.loads((root / "edit-tree.json").read_text())


def under(path, group):
    return path == group or path.startswith(group + ".")


def selected(tree, key):
    if key in tree["groups"]:
        rows = [row for row in tree["instances"] if under(row["parent"], key)]
    else:
        rows = [
            row
            for row in tree["instances"]
            if row["id"] == key or row["id"].split(":", 1)[0] == key
        ]
    if not rows:
        raise Missing(f"unknown or empty assembly selection {key}")
    return rows


def read_revision(req):
    manifest, tree = revision(req.handle)
    rows = selected(tree, req.target) if req.target else tree["instances"]
    return {
        "handle": req.handle,
        "source": manifest["source"],
        "base": manifest["base"],
        "status": manifest["status"],
        "summary": manifest["summary"],
        "sha256": manifest["sha256"],
        "matches": len(rows),
        "groups": [
            dict(id=key, **value)
            for key, value in list(tree["groups"].items())[req.offset : req.offset + req.limit]
        ],
        "group_count": len(tree["groups"]),
        "items": [
            row | {"properties": tree["definitions"][row["ref"]]}
            for row in rows[req.offset : req.offset + req.limit]
        ],
    }


def frame(tree, key, rows):
    from .exchange import placement

    if key in tree["groups"]:
        return placement(tree["groups"][key]["matrix"])
    matrix = rows[0]["matrix"]
    if any(row["matrix"] != matrix for row in rows):
        raise ValueError("selection does not have a common placement")
    return placement(matrix)


def graft(tree, donor, rows, donor_group, parent, name, destination):
    import cadquery as cq

    from .exchange import placement, transform

    correction = destination * (
        frame(donor, donor_group, rows).inverse if donor_group else cq.Location()
    )
    tree["next_insert"] += 1
    leaf = f"edit-{tree['next_insert']}"
    key = parent + "." + leaf if parent else leaf
    tree["groups"][key] = {"name": name, "matrix": transform(destination)}
    prefix = donor_group if donor_group in donor["groups"] else None
    mapped = {}

    def mapped_parent(path):
        if not path or path == prefix:
            return key
        if prefix and not under(path, prefix):
            return key
        if path not in mapped:
            previous = mapped_parent(path.rpartition(".")[0])
            identifier = previous + "." + path.rsplit(".", 1)[-1]
            node = donor["groups"][path]
            tree["groups"][identifier] = node | {
                "matrix": transform(correction * placement(node["matrix"]))
            }
            mapped[path] = identifier
        return mapped[path]

    inserted = []
    for idx, row in enumerate(rows):
        tree["definitions"][row["ref"]] = donor["definitions"][row["ref"]]
        result = row | {
            "id": f"{key}:{idx}",
            "parent": mapped_parent(row["parent"]),
            "matrix": transform(correction * placement(row["matrix"])),
        }
        tree["instances"].append(result)
        inserted.append(result)
    return inserted


def apply(tree, operations):
    from .exchange import placement, transform

    records = []
    for operation in operations:
        targets = [] if isinstance(operation, Insert) else selected(tree, operation.target)
        removed = []
        changed = []
        if isinstance(operation, Move):
            delta = operation.pose.location()
            for row in targets:
                row["matrix"] = transform(delta * placement(row["matrix"]))
                row.pop("bounds", None)
            for key, group in tree["groups"].items():
                if under(key, operation.target):
                    group["matrix"] = transform(delta * placement(group["matrix"]))
            changed = targets
        if isinstance(operation, (Suppress, Replace)):
            removed = [row["id"] for row in targets]
            old = set(removed)
            tree["instances"] = [row for row in tree["instances"] if row["id"] not in old]
        if isinstance(operation, (Insert, Replace)):
            if isinstance(operation, Insert):
                parent = operation.parent or ""
                if parent:
                    selected(tree, parent)
                    if parent not in tree["groups"]:
                        raise ValueError("insert parent must be an assembly group")
                destination = operation.pose.location()
            else:
                parent = (
                    operation.target.rpartition(".")[0]
                    if operation.target in tree["groups"]
                    else targets[0]["parent"]
                )
                destination = frame(tree, operation.target, targets)
            donor = installed(operation.donor)
            donor_rows = (
                selected(donor, operation.select) if operation.select else donor["instances"]
            )
            changed = graft(
                tree, donor, donor_rows, operation.select, parent, operation.name, destination
            )
            for row in changed:
                row.pop("bounds", None)
        records.append(
            {"op": operation.op, "removed": removed, "affected": [row["id"] for row in changed]}
        )
    if not tree["instances"] or len(tree["instances"]) > 100000:
        raise ValueError("the final assembly must contain 1 to 100,000 occurrences")
    active = {row["ref"] for row in tree["instances"]}
    tree["definitions"] = {
        key: value for key, value in tree["definitions"].items() if key in active
    }
    used = set()
    for row in tree["instances"]:
        group = row["parent"]
        while group and group not in used:
            used.add(group)
            group = group.rpartition(".")[0]
        labels = [row["names"][-1]]
        group = row["parent"]
        while group:
            labels.insert(0, tree["groups"][group]["name"])
            group = group.rpartition(".")[0]
        row["names"] = labels
    tree["groups"] = {key: value for key, value in tree["groups"].items() if key in used}
    return records


def check_interference(rows, changed, definitions, shape):
    """Screen affected pairs in final poses for solid-on-solid intersection."""
    from .exchange import placement

    def candidates():
        for a in rows:
            if a["id"] not in changed:
                continue
            for b in rows:
                if a is b or (b["id"] in changed and b["id"] < a["id"]):
                    continue
                x, y = a["bounds"], b["bounds"]
                if all(min(x[i + 3], y[i + 3]) - max(x[i], y[i]) > 1e-6 for i in range(3)):
                    yield a, b

    poses = {}

    def world(row):
        key = row["id"]
        if key not in poses:
            poses[key] = shape(row["ref"]).moved(placement(row["matrix"]))
        return poses[key]

    overlaps = []
    unresolved = []
    tested = 0
    pairs = list(islice(candidates(), 501))
    for a, b in pairs[:500]:
        ids = [a["id"], b["id"]]
        if any(
            not definitions[row["ref"]]["valid"] or definitions[row["ref"]]["kind"] != "Solid"
            for row in (a, b)
        ):
            unresolved.append(ids)
            continue
        try:
            volume = abs(world(a).intersect(world(b)).Volume())
        except (RuntimeError, ValueError):
            unresolved.append(ids)
            continue
        tested += 1
        if volume > 1e-4:
            overlaps.append({"ids": ids, "volume_mm3": volume})
    return {
        "tested": tested,
        "overlaps": overlaps,
        "unresolved": unresolved,
        "truncated": len(pairs) > 500,
        "basis": "Nominal final solid placements for affected pairs. Includes pre-existing intersections in those pairs.",
    }


def progress(phase, percent):
    if filename := os.getenv("MCCAD_ASSEMBLY_PROGRESS"):
        path = Path(filename)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"phase": phase, "progress": percent}))
        temp.replace(path)


def build_revision(request):
    import cadquery as cq

    from .assembly_assets import glb
    from .exchange import placement
    from .solids import extents
    from .step_instances import verify_instances, write_instances

    tree = installed(request.source) if request.source else revision(request.base)[1]
    records = apply(tree, request.operations)
    for key in request.require_retained:
        selected(tree, key)
    definitions = tree["definitions"]
    libraries = {meta["source"]: home(meta["source"]) / "library" for meta in definitions.values()}
    rows = tree["instances"]
    shapes = {}

    def shape(ref):
        if ref not in shapes:
            meta = definitions[ref]
            shapes[ref] = cq.Shape.importBin(
                str(libraries[meta["source"]] / (meta["library_ref"] + ".bin"))
            )
        return shapes[ref]

    for row in rows:
        ref = row["ref"]
        if not request.preview:
            shape(ref)
        if "bounds" not in row:
            row["bounds"] = list(extents(shape(ref).moved(placement(row["matrix"]))))
    changed = {target for change in records for target in change["affected"]}
    progress("check placements", 30)
    summary = {
        "occurrences": len(rows),
        "groups": len(tree["groups"]),
        "invalid_ids": [row["id"] for row in rows if not definitions[row["ref"]]["valid"]],
        "unmeshed_ids": [row["id"] for row in rows if not definitions[row["ref"]]["triangles"]],
        "fit": check_interference(rows, changed, definitions, shape),
        "operations": [
            {"op": row["op"], "removed": len(row["removed"]), "affected": len(row["affected"])}
            for row in records
        ],
    }
    if request.preview:
        return {
            "status": "preview",
            "source": tree["source"],
            "base": request.base,
            "summary": summary,
            "items": [row for row in rows if row["id"] in changed][:100],
        }

    directory = outputs() / "v2"
    directory.mkdir(exist_ok=True, parents=True)
    run = uuid4().hex
    stage = os.getenv("MCCAD_ASSEMBLY_STAGING") or directory
    with TemporaryDirectory(dir=stage) as work:
        root = Path(work)
        save(root, "edit-tree.json", tree)
        save(
            root,
            "edit-log.json",
            {"operations": request.model_dump(mode="json")["operations"], "effects": records},
        )
        step = root / "assembly.step"
        progress("write STEP", 45)
        write_instances(step, rows, definitions, shapes, tree["groups"])
        progress("verify STEP", 65)
        report = verify_instances(step, rows, shapes, tree["groups"])
        if report["new_invalid_ids"]:
            raise ValueError(
                f"STEP introduced invalid geometry at {report['new_invalid_ids'][:20]}"
            )
        save(root, "reopened.json", report)
        progress("publish artifacts", 85)
        glb(None, tree, root / "assembly.glb", libraries=libraries)
        manifest = {
            "run": run,
            "status": "review_only",
            "variant": "assembly-edit",
            "source": tree["source"],
            "base": request.base,
            "summary": summary,
            "sha256": {f.name: sha(f) for f in root.iterdir()},
            **index_large_files(root),
        }
        save(root, "manifest.json", manifest)
        handle = run + "." + sign(run + ":" + sha(root / "manifest.json"))
        root.rename(directory / run)
    return read_revision(AssemblyRevision(handle=handle))


def edit(request):
    """Keep CAD kernels and their process-wide state out of the serving process."""
    with WORKERS, TemporaryDirectory() as directory:
        response = Path(directory) / "response.json"
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "mccad.assembly_edit", str(response)],
                input=request.model_dump_json(),
                text=True,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1800,
                env=worker_env(),
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("assembly edit exceeded the worker time limit") from exc
        if completed.returncode or not response.is_file():
            raise RuntimeError(f"assembly edit worker exited with code {completed.returncode}")
        result = json.loads(response.read_text())
        if "missing" in result:
            raise Missing(result["missing"])
        if "invalid" in result:
            raise ValueError(result["invalid"])
        return result["result"]


if __name__ == "__main__":
    try:
        result = {"result": build_revision(AssemblyEdit.model_validate_json(sys.stdin.read()))}
    except Missing as exc:
        result = {"missing": str(exc)}
    except ValueError as exc:
        result = {"invalid": str(exc)}
    Path(sys.argv[1]).write_text(json.dumps(result, allow_nan=False))
