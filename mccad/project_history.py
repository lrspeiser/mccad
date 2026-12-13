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


def pinned_row(db, project, revision, branch="main"):
    row = (
        db.execute(
            "SELECT * FROM revisions WHERE project=? AND revision=?", (project, revision)
        ).fetchone()
        if revision
        else head(db, project, branch)
    )
    if row is None:
        raise Missing("unknown project or revision")
    return row


def summary(record):
    return {
        "project": record["project"],
        "revision": record["revision"],
        "parent": record["parent"],
        **{key: record[key] for key in ("merge_parent", "restored_from") if key in record},
        "model_sha256": record["model_sha256"],
        "kind": record["source"]["kind"],
        "title": record.get("metadata", {}).get("title"),
    }


def project_open(request: Read):
    record = load(request)
    result = summary(record) | {
        "metadata": record.get("metadata"),
        "geometry": "solid_model" if record["plan"]["placements"] else "empty",
    }
    if request.branch != "main":
        result["branch"] = request.branch
    return result


def projects(request: ProjectList):
    with ledger() as db:
        names = db.execute(
            """
            SELECT DISTINCT project FROM revisions WHERE project > ? ORDER BY project LIMIT ?
            """,
            (request.after or "", request.limit + 1),
        ).fetchall()
        selected = names[: request.limit]
        records = [summary(checked(head(db, row["project"]))) for row in selected]
    return {
        "projects": records,
        "next_after": selected[-1]["project"] if len(names) > request.limit else None,
    }


def history(request: RevisionList):
    with ledger() as db:
        pinned = pinned_row(db, request.project, request.revision, request.branch)
        if request.before and not request.revision:
            raise ValueError("Pin the returned revision when requesting another history page")
        records = []
        key = pinned["revision"]
        collecting = request.before is None
        while key and len(records) <= request.limit:
            record = checked(pinned_row(db, request.project, key))
            if collecting:
                records.append(summary(record))
            elif key == request.before:
                collecting = True
            key = record["parent"]
        if not collecting:
            raise ValueError("History cursor is outside the pinned first-parent chain")
    return {
        "project": request.project,
        "revision": pinned["revision"],
        **({"branch": request.branch} if request.branch != "main" else {}),
        "history": records[: request.limit],
        "next_before": records[request.limit - 1]["revision"]
        if len(records) > request.limit
        else None,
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
