"""Portable native projects with verified revision ancestry and atomic restore."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Literal
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo
from zlib import error as ZipError

from pydantic import Field, JsonValue

from .api import outputs
from .cad_ingest import PROJECT_UPLOAD_BYTES, UploadSource, upload_path
from .packages import publish_files, sha
from .project_history import pinned_row
from .project_intent import ProjectIntent
from .revision_graph import dependencies, ordered_ancestry
from .revisions import (
    Branch,
    Conflict,
    Missing,
    Project,
    Read,
    Sha,
    Source,
    checked,
    compose_record,
    head,
    ledger,
    prepare,
    row_at,
    set_head,
    write_record,
)
from .study import digest
from .validation import Strict

MAX_RECORDS = 256
MAX_HISTORY = 64 * 1024 * 1024
MAX_RECORD = 4 * 1024 * 1024
BLOCK = 1024 * 1024
MANIFEST = "project.json"
HISTORY = "history.jsonl"
FILE = "project.mccad"


class ArchiveIndex(Strict):
    format: Literal["mccad.project.v1", "mccad.project.v2"]
    project: Project
    head: Sha
    count: int = Field(ge=1, le=MAX_RECORDS)
    history_sha256: Sha


class ArchiveRecord(Strict):
    project: Project
    parent: Sha | None
    merge_parent: Sha | None = None
    restored_from: Sha | None = None
    model_sha256: Sha
    source: Source
    plan: dict[str, JsonValue]
    changed: list[str] = Field(max_length=4096)
    metadata: ProjectIntent | None = None


class ArchiveRow(Strict):
    revision: Sha
    record: dict[str, JsonValue]


class ImportProject(UploadSource):
    format: Literal["mccad"] = "mccad"
    project: Project | None = None
    branch: Branch = "main"


class CloneProject(Read):
    target: Project


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def write_archive(request: Read, destination):
    """Export a stable ledger snapshot. Only revision content is serialized."""
    with ledger() as db, ZipFile(destination, "w") as package:
        db.execute("BEGIN")
        pinned = pinned_row(db, request.project, request.revision, request.branch)
        rows = ordered_ancestry(db, request.project, pinned["revision"], MAX_RECORDS)
        version = "mccad.project.v1"
        checksum = hashlib.sha256()
        member = ZipInfo(HISTORY)
        member.compress_type = ZIP_DEFLATED
        count = size = 0
        previous = None
        with package.open(member, "w") as stream:
            for record in rows:
                revision = record.pop("revision")
                if "merge_parent" in record or "restored_from" in record:
                    version = "mccad.project.v2"
                line = encode({"revision": revision, "record": record}) + b"\n"
                count += 1
                size += len(line)
                if len(line) > MAX_RECORD or count > MAX_RECORDS or size > MAX_HISTORY:
                    raise ValueError("Project history exceeds the portable archive limit")
                checksum.update(line)
                stream.write(line)
                previous = revision
        index = ArchiveIndex(
            format=version,
            project=request.project,
            head=pinned["revision"],
            count=count,
            history_sha256=checksum.hexdigest(),
        )
        if previous != index.head:
            raise RuntimeError("project history does not reach the requested revision")
        package.writestr(ZipInfo(MANIFEST), index.model_dump_json())
    if destination.stat().st_size > PROJECT_UPLOAD_BYTES:
        raise ValueError("Project archive exceeds the 32 MiB portable file limit")
    return index


def project_bundle(request: Read):
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as stage:
        root = Path(stage)
        index = write_archive(request, root / FILE)
        return publish_files(
            root,
            {
                "status": "native_project",
                "project": index.project,
                "revision": index.head,
                **({"branch": request.branch} if request.branch != "main" else {}),
                "revision_count": index.count,
                "name": FILE,
                "size": (root / FILE).stat().st_size,
            },
        )


def validate_members(package):
    limits = {MANIFEST: 4096, HISTORY: MAX_HISTORY}
    members = package.infolist()
    if len(members) != len(limits) or {entry.filename for entry in members} != limits.keys():
        raise ValueError("PROJECT_MEMBERS: require one manifest and one revision stream")
    for entry in members:
        if entry.compress_type not in {ZIP_DEFLATED, ZIP_STORED} or entry.flag_bits & 1:
            raise ValueError("PROJECT_COMPRESSION: unsupported or encrypted archive entry")
        if not 0 < entry.file_size <= limits[entry.filename]:
            raise ValueError("PROJECT_SIZE: archive entry exceeds its size limit")


def rebuild(exported, index, target, restored, previous):
    raw = exported.record
    if digest(raw) != exported.revision:
        raise ValueError("PROJECT_REVISION_DIGEST: archive revision does not match its content")
    record = ArchiveRecord.model_validate(raw)
    edges = dependencies(raw, provenance=True)
    if record.project != index.project or (record.parent is None) != (previous is None):
        raise ValueError("PROJECT_HISTORY: records must belong to the project and have one root")
    if any(key not in restored for key in edges):
        raise ValueError(
            "PROJECT_HISTORY: a parent or restore reference is missing or out of order"
        )
    if index.format == "mccad.project.v1" and (
        record.parent != previous or record.merge_parent or record.restored_from
    ):
        raise ValueError("PROJECT_HISTORY: v1 records must form a linear chain")
    metadata = record.metadata.model_dump() if record.metadata is not None else None
    source, plan = prepare(record.source, metadata=metadata)
    if digest(plan["model"]) != record.model_sha256:
        raise ValueError(f"PROJECT_REBUILD: normalized model changed at {exported.revision[:12]}")
    revised = compose_record(target, restored.get(record.parent), source, plan, metadata)
    for field in ("merge_parent", "restored_from"):
        if key := getattr(record, field):
            revised[field] = restored[key]["revision"]
    return revised | {"revision": digest(revised)}, edges


def read_archive(package, destination):
    validate_members(package)
    index = ArchiveIndex.model_validate_json(package.read(MANIFEST))
    target = destination or index.project
    restored = {}
    graph = {}
    checksum = hashlib.sha256()
    size = 0
    previous = None
    with package.open(HISTORY) as stream:
        for _ in range(index.count):
            line = stream.readline(MAX_RECORD + 1)
            size += len(line)
            if not line.endswith(b"\n") or len(line) > MAX_RECORD or size > MAX_HISTORY:
                raise ValueError("PROJECT_SIZE: missing revision or record exceeds its size limit")
            checksum.update(line)
            exported = ArchiveRow.model_validate_json(line)
            if exported.revision in restored:
                raise ValueError("PROJECT_HISTORY: duplicate revision")
            revised, edges = rebuild(exported, index, target, restored, previous)
            previous = exported.revision
            restored[previous] = revised
            graph[previous] = edges
        if stream.read(1) or checksum.hexdigest() != index.history_sha256 or previous != index.head:
            raise ValueError("PROJECT_HISTORY_DIGEST: revision stream or project head differs")
    reachable = set()
    pending = [index.head]
    while pending:
        key = pending.pop()
        if key not in reachable:
            reachable.add(key)
            pending.extend(graph[key])
    if reachable != graph.keys():
        raise ValueError(
            "PROJECT_HISTORY: archive contains revisions outside the selected ancestry"
        )
    return (
        index,
        target,
        list(restored.values()),
        {original: row["revision"] for original, row in restored.items()},
    )


def save_import(index, target, branch, restored, mapping, checksum):
    imported = restored[-1]["revision"]
    receipt = {
        "project": target,
        "imported_head": imported,
        "source_project": index.project,
        "source_head": index.head,
        "archive_sha256": checksum,
        "revision_count": len(restored),
        "revision_map": mapping,
        **({"branch": branch} if branch != "main" else {}),
    }
    with ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        if branch == "main":
            current = head(db, target)
            prior = db.execute(
                "SELECT receipt FROM project_imports WHERE project=? AND archive_sha=?",
                (target, checksum),
            ).fetchone()
        else:
            main = head(db, target)
            if main is None or row_at(db, target, restored[0]["revision"]) is None:
                raise Conflict(
                    "PROJECT_UNRELATED: restore the common native project before adding a branch"
                )
            pointer = db.execute(
                "SELECT revision FROM revision_branches WHERE project=? AND name=?",
                (target, branch),
            ).fetchone()
            current = row_at(db, target, pointer["revision"]) if pointer else None
            prior = db.execute(
                """
                SELECT receipt FROM branch_imports WHERE project=? AND branch=? AND archive_sha=?
                """,
                (target, branch, checksum),
            ).fetchone()
            # Legacy projects only had an implicit main pointer.
            set_head(db, target, "main", checked(main)["revision"])
        if prior and current is not None:
            return json.loads(prior["receipt"]) | {
                "head": checked(current)["revision"],
                "reused": True,
            }
        if current is not None and checked(current)["revision"] != imported:
            raise Conflict(f"PROJECT_EXISTS: {target}/{branch} already has a different head")
        if current is None:
            for item in restored:
                record = item.copy()
                revision = record.pop("revision")
                write_record(db, record, f"archive.{revision}", digest([checksum, revision]))
            set_head(db, target, branch, imported)
        if branch == "main":
            db.execute(
                "INSERT INTO project_imports VALUES(?,?,?)",
                (target, checksum, encode(receipt).decode()),
            )
        else:
            db.execute(
                "INSERT INTO branch_imports VALUES(?,?,?,?)",
                (target, branch, checksum, encode(receipt).decode()),
            )
    return receipt | {"head": imported, "reused": current is not None}


def restore_file(path, project=None, expected_sha=None, expected_size=None, *, branch="main"):
    # Snapshot the selected bytes once. Reopening a changing file cannot swap the parsed contents.
    with NamedTemporaryFile() as spool, path.open("rb") as source:
        checksum = hashlib.sha256()
        size = 0
        while data := source.read(BLOCK):
            size += len(data)
            if size > PROJECT_UPLOAD_BYTES:
                raise ValueError("Project archive exceeds the 32 MiB portable file limit")
            checksum.update(data)
            spool.write(data)
        if expected_size is not None and size != expected_size:
            raise Conflict("PROJECT_SIZE: registered project upload size changed")
        if expected_sha is not None and checksum.hexdigest() != expected_sha:
            raise Conflict("PROJECT_DIGEST: registered project upload bytes changed")
        spool.flush()
        spool.seek(0)
        try:
            with ZipFile(spool) as package:
                index, target, restored, mapping = read_archive(package, project)
        except (BadZipFile, ZipError, EOFError) as exc:
            raise ValueError("PROJECT_ARCHIVE: invalid or incomplete portable project") from exc
    return save_import(index, target, branch, restored, mapping, checksum.hexdigest())


def import_project(request: ImportProject):
    path = upload_path(request) / "source.mccad"
    if not path.is_file():
        raise Missing("Project upload has not been completed in this workspace")
    return restore_file(path, request.project, request.sha256, request.size, branch=request.branch)


def project_clone(request: CloneProject):
    if request.project == request.target:
        raise ValueError("Choose a different project name for the clone")
    with TemporaryDirectory() as stage:
        path = Path(stage) / FILE
        write_archive(request, path)
        return restore_file(path, request.target, sha(path), path.stat().st_size)
