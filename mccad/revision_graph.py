"""Immutable revision ancestry and workspace-local branch pointers."""

from .revisions import (
    Branch,
    Conflict,
    Missing,
    Project,
    Sha,
    checked,
    head,
    ledger,
    row_at,
    set_head,
)
from .validation import Strict


class CreateBranch(Strict):
    project: Project
    name: Branch
    revision: Sha


class BranchList(Strict):
    project: Project


def dependencies(record, *, provenance=False):
    keys = ("parent", "merge_parent", "restored_from") if provenance else ("parent", "merge_parent")
    return tuple(record[key] for key in keys if record.get(key))


def require_record(db, project, revision):
    row = row_at(db, project, revision)
    if row is None:
        raise Missing("unknown project or revision")
    return checked(row)


def ancestry(db, project, tip):
    """Return only actual graph edges. Restore provenance is not a merge parent."""
    seen = {}
    remaining = [tip]
    while remaining:
        key = remaining.pop()
        if key not in seen:
            seen[key] = dependencies(require_record(db, project, key))
            remaining.extend(seen[key])
    return seen


def ordered_ancestry(db, project, tip, limit):
    """Walk both parents and restore references, emitting each revision after its dependencies."""
    pending = [(tip, None)]
    seen = set()
    active = set()
    while pending:
        key, record = pending.pop()
        if record is not None:
            active.remove(key)
            seen.add(key)
            yield record
        elif key not in seen:
            if key in active:
                raise RuntimeError("revision ancestry contains a cycle")
            if len(seen) + len(active) >= limit:
                raise ValueError("Project history exceeds the portable archive limit")
            active.add(key)
            record = require_record(db, project, key)
            pending.append((key, record))
            pending.extend(
                (parent, None) for parent in reversed(dependencies(record, provenance=True))
            )


def create_branch(request: CreateBranch):
    if request.name == "main":
        raise ValueError("Choose a branch name other than main")
    with ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        selected = require_record(db, request.project, request.revision)
        existing = db.execute(
            "SELECT revision,start FROM revision_branches WHERE project=? AND name=?",
            (request.project, request.name),
        ).fetchone()
        if existing:
            if existing["start"] != selected["revision"]:
                raise Conflict(f"BRANCH_EXISTS: {request.name} was created from another revision")
            return {
                "project": request.project,
                "branch": request.name,
                "revision": existing["revision"],
                "start": existing["start"],
                "reused": True,
            }
        main = head(db, request.project)
        set_head(db, request.project, "main", checked(main)["revision"])
        set_head(db, request.project, request.name, selected["revision"])
    return {
        "project": request.project,
        "branch": request.name,
        "revision": selected["revision"],
        "start": selected["revision"],
        "reused": False,
    }


def branches(request: BranchList):
    with ledger() as db:
        main = head(db, request.project)
        if main is None:
            raise Missing("unknown project")
        entries = [{"branch": "main", "revision": checked(main)["revision"]}]
        for row in db.execute(
            """
            SELECT name,revision,start FROM revision_branches
            WHERE project=? AND name<>'main' ORDER BY name
            """,
            (request.project,),
        ):
            entries.append(
                {"branch": row["name"], "revision": row["revision"], "start": row["start"]}
            )
    return {"project": request.project, "branches": entries}
