"""Read native project and revision history consistently within the ledger scope."""

from pydantic import Field

from .revisions import Missing, Project, Read, Sha, checked, head, ledger, load
from .validation import Strict


class ProjectList(Strict):
    after: Project | None = None
    limit: int = Field(default=24, ge=1, le=100)


class RevisionList(Read):
    before: Sha | None = None
    limit: int = Field(default=24, ge=1, le=100)


class RevisionDiff(Strict):
    project: Project
    first: Sha
    second: Sha


def pinned_row(db, project, revision):
    row = (
        db.execute(
            "SELECT * FROM revisions WHERE project=? AND revision=?", (project, revision)
        ).fetchone()
        if revision
        else head(db, project)
    )
    if row is None:
        raise Missing("unknown project or revision")
    return row


def summary(record):
    return {
        "project": record["project"],
        "revision": record["revision"],
        "parent": record["parent"],
        "model_sha256": record["model_sha256"],
        "kind": record["source"]["kind"],
        "title": record.get("metadata", {}).get("title"),
    }


def project_open(request: Read):
    record = load(request)
    return summary(record) | {"metadata": record.get("metadata")}


def projects(request: ProjectList):
    with ledger() as db:
        rows = db.execute(
            """
            SELECT * FROM revisions WHERE seq IN (
                SELECT max(seq) FROM revisions WHERE project > ?
                GROUP BY project ORDER BY project LIMIT ?
            ) ORDER BY project
            """,
            (request.after or "", request.limit + 1),
        ).fetchall()
    return {
        "projects": [summary(checked(row)) for row in rows[: request.limit]],
        "next_after": rows[request.limit - 1]["project"] if len(rows) > request.limit else None,
    }


def history(request: RevisionList):
    with ledger() as db:
        pinned = pinned_row(db, request.project, request.revision)
        if request.before and not request.revision:
            raise ValueError("Pin the returned revision when requesting another history page")
        before = pinned_row(db, request.project, request.before) if request.before else None
        if before and before["seq"] > pinned["seq"]:
            raise ValueError("History cursor falls outside the pinned revision")
        rows = db.execute(
            """
            SELECT * FROM revisions
            WHERE project=? AND seq<=? AND seq<?
            ORDER BY seq DESC LIMIT ?
            """,
            (
                request.project,
                pinned["seq"],
                before["seq"] if before else pinned["seq"] + 1,
                request.limit + 1,
            ),
        ).fetchall()
    return {
        "project": request.project,
        "revision": pinned["revision"],
        "history": [summary(checked(row)) for row in rows[: request.limit]],
        "next_before": rows[request.limit - 1]["revision"] if len(rows) > request.limit else None,
    }


def difference(request: RevisionDiff):
    first, second = (
        load(Read(project=request.project, revision=revision))
        for revision in (request.first, request.second)
    )
    before = first["plan"]["fingerprints"]
    after = second["plan"]["fingerprints"]
    return {
        "project": request.project,
        "first": first["revision"],
        "second": second["revision"],
        "model_changed": first["model_sha256"] != second["model_sha256"],
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(key for key in before.keys() & after.keys() if before[key] != after[key]),
        "metadata_changed": first.get("metadata") != second.get("metadata"),
    }
