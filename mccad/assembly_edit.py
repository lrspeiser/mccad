"""Immutable assembly revisions for installed STEP, IGES and BREP geometry."""

import hashlib
import json
import os
import subprocess
import sys
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker_env
from .imported_bore import Bore, apply_cut, machine
from .imported_pocket import Pocket, cut_pocket
from .imports import home, source_file
from .packages import publish_files, save, sha, verified_manifest
from .revisions import Missing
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


Operation = Annotated[Suppress | Move | Insert | Replace | Bore | Pocket, Field(discriminator="op")]


class AssemblyBase(Strict):
    source: Digest | None = None
    base: Handle | None = None

    @model_validator(mode="after")
    def one_base(self):
        if (self.source is None) == (self.base is None):
            raise ValueError("supply exactly one source digest or signed revision handle")
        return self


class AssemblyEdit(AssemblyBase):
    operations: list[Operation] = Field(min_length=1, max_length=100)
    require_retained: list[Instance] = Field(default_factory=list, max_length=100)
    preview: bool = True


class ExportCAD(AssemblyBase):
    profile: Literal["ap242", "ap214"] = "ap242"


class ValidateExchange(Strict):
    handle: Handle


class AssemblyRevision(Strict):
    handle: Handle
    target: Instance | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


def signed_tree(handle, name):
    root, manifest, _, _ = verified_manifest(handle)
    expected = manifest["sha256"].get(name)
    if not expected:
        raise ValueError("bundle does not contain the requested assembly tree")
    raw = (root / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("signed assembly tree changed")
    return manifest, json.loads(raw)


def installed(source):
    from .step_instances import groups_for, parent_id

    base = home(source)
    if not (base / "source.handle").is_file():
        raise Missing("CAD source is not installed")
    if sha(source_file(base)) != source:
        raise ValueError("installed CAD bytes changed")
    handle = (base / "source.handle").read_text()
    _, tree = signed_tree(handle, "tree.json")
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
    manifest, tree = signed_tree(handle, "edit-tree.json")
    if manifest.get("variant") != "assembly-edit":
        raise ValueError("bundle is not an assembly revision")
    return manifest, tree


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
        if isinstance(operation, Bore | Pocket):
            apply_cut(
                tree,
                targets,
                shape_library(tree["definitions"])[2],
                operation,
                machine if isinstance(operation, Bore) else cut_pocket,
            )
            changed = targets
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


def shape_library(definitions):
    import cadquery as cq

    libraries = {meta["source"]: home(meta["source"]) / "library" for meta in definitions.values()}
    shapes = {}

    def shape(ref):
        if ref not in shapes:
            meta = definitions[ref]
            asset = libraries[meta["source"]] / (meta["library_ref"] + ".bin")
            if meta.get("library_sha256") and sha(asset) != meta["library_sha256"]:
                raise ValueError("Repaired body cache no longer matches its signed revision")
            shapes[ref] = cq.Shape.importBin(str(asset))
        return shapes[ref]

    return libraries, shapes, shape


def build_revision(request):
    from .exchange import placement
    from .solids import extents

    tree = installed(request.source) if request.source else revision(request.base)[1]
    is_edit = isinstance(request, AssemblyEdit)
    operations = request.operations if is_edit else []
    records = apply(tree, operations)
    for key in request.require_retained if is_edit else ():
        selected(tree, key)
    definitions = tree["definitions"]
    rows = tree["instances"]
    libraries, shapes, shape = shape_library(definitions)
    preview = is_edit and request.preview

    for row in rows:
        ref = row["ref"]
        if not preview:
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
    if preview:
        return {
            "status": "preview",
            "source": tree["source"],
            "base": request.base,
            "summary": summary,
            "items": [row for row in rows if row["id"] in changed][:100],
        }
    return publish_revision(
        tree,
        request.base,
        summary,
        libraries,
        shapes,
        profile=None if is_edit else request.profile,
        documents={
            "edit-log.json": {
                "operations": [op.model_dump(mode="json") for op in operations],
                "effects": records,
            }
        },
    )


def publish_revision(tree, base, summary, libraries, shapes, *, profile, documents, healed=()):
    from .assembly_assets import glb
    from .step_instances import verify_instances, write_instances

    directory = outputs() / "v2"
    directory.mkdir(exist_ok=True, parents=True)
    stage = os.getenv("MCCAD_ASSEMBLY_STAGING") or directory
    rows = tree["instances"]
    definitions = tree["definitions"]
    with TemporaryDirectory(dir=stage) as work:
        root = Path(work)
        save(root, "edit-tree.json", tree)
        for name, data in documents.items():
            save(root, name, data)
        wiring = documents.get("wire-review.json", {})
        if "service" in wiring:
            from .wire_service import print_samples

            print_samples(root, wiring, rows, shapes)
        if "schematic" in wiring:
            from .wire_diagram import schedule, svg
            (root / "wire-schematic.svg").write_text(svg(wiring),encoding="utf-8")
            (root / "wire-schedule.csv").write_text(schedule(wiring),encoding="utf-8")
        step = root / "assembly.step"
        progress("write STEP", 45)
        write_instances(step, rows, definitions, shapes, tree["groups"], profile=profile)
        progress("verify STEP", 65)
        report = verify_instances(
            step,
            rows,
            shapes,
            tree["groups"],
            flat_failures=bool(healed),
            finishes=definitions if healed else None,
        )
        if report["new_invalid_ids"]:
            raise ValueError(
                f"STEP introduced invalid geometry at {report['new_invalid_ids'][:20]}"
            )
        if set(healed).intersection(report.get("placed_invalid_after", [])):
            raise ValueError("Repaired body became invalid in its exported world placement")
        if report.get("new_placed_invalid"):
            raise ValueError("STEP introduced invalid geometry in a retained world placement")
        save(root, "reopened.json", report)
        summary["file_schema"] = report["file_schema"]
        if profile:
            summary["step_profile"] = profile
        progress("publish artifacts", 85)
        glb(None, tree, root / "assembly.glb", libraries=libraries)
        bundle = publish_files(
            root,
            {
                "status": "review_only",
                "variant": "assembly-edit",
                "source": tree["source"],
                "base": base,
                "summary": summary,
            },
        )
    return read_revision(AssemblyRevision(handle=bundle["handle"]))


def validate_export(request):
    from .step_instances import verify_instances

    manifest, tree = revision(request.handle)
    root = outputs() / "v2" / manifest["run"]
    step = root / "assembly.step"
    expected = manifest["sha256"].get(step.name)
    if not step.is_file() or sha(step) != expected:
        raise ValueError("signed STEP artifact is missing or changed")
    definitions = tree["definitions"]
    _, shapes, shape = shape_library(definitions)
    for row in tree["instances"]:
        shape(row["ref"])
    contains_repair = any(meta.get("library_sha256") for meta in definitions.values())
    report = verify_instances(
        step,
        tree["instances"],
        shapes,
        tree["groups"],
        flat_failures=contains_repair,
        finishes=definitions if contains_repair else None,
    )
    if report["sha256"] != expected:
        raise ValueError("STEP artifact changed during verification")
    return report | {"source": tree["source"], "handle": request.handle}


def run_exchange(request, action):
    """Keep CAD kernels and their process-wide state out of the serving process."""
    with WORKERS, TemporaryDirectory() as directory:
        response = Path(directory) / "response.json"
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "mccad.assembly_edit", str(response), action],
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


def edit(request):
    return run_exchange(request, "edit")


def export_cad(request):
    return run_exchange(request, "export")


def validate_exchange(request):
    return run_exchange(request, "validate")


if __name__ == "__main__":
    action = sys.argv[2] if len(sys.argv) > 2 else "edit"
    if action == "electrical":
        from .electrical import AssemblyWiring
        from .wire_layout import plan

        schema, worker = AssemblyWiring, plan
    elif action == "heal":
        from .cad_heal import HealCAD, heal_revision

        schema, worker = HealCAD, heal_revision
    else:
        schema, worker = {
            "edit": (AssemblyEdit, build_revision),
            "export": (ExportCAD, build_revision),
            "validate": (ValidateExchange, validate_export),
        }[action]
    try:
        result = {"result": worker(schema.model_validate_json(sys.stdin.read()))}
    except Missing as exc:
        result = {"missing": str(exc)}
    except ValueError as exc:
        result = {"invalid": str(exc)}
    Path(sys.argv[1]).write_text(json.dumps(result, allow_nan=False))
