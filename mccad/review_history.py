"""Revision-scoped references to original review receipts. Never re-sign old artifacts."""

from pydantic import Field

from .packages import verified_manifest
from .revisions import Missing, Read, Sha, ledger, load


class ReviewHistory(Read):
    revision: Sha
    before: int | None = Field(default=None, ge=1, le=2**63 - 1)
    limit: int = Field(default=20, ge=1, le=50)


def identity(manifest, revision=None):
    kind = manifest.get("status")
    if kind == "robot_comparison" and revision in manifest.get("revisions", []):
        return manifest["project"], manifest["branch"], revision
    if kind == "cam_sequence":
        source = manifest.get("source", {})
        if source.get("kind") != "native":
            return None
        return source["project"], source["branch"], source["revision"]
    if kind in ("branch_harness_review", "revision_review"):
        return manifest["project"], manifest.get("branch", "main"), manifest["revision"]
    if (
        kind == "preview"
        and manifest.get("base")
        and (manifest.get("design_checks") or manifest.get("image_check"))
    ):
        return manifest["project"], manifest.get("branch", "main"), manifest["base"]
    return None


def remember(manifest, handle):
    revisions = (
        manifest.get("revisions", []) if manifest.get("status") == "robot_comparison" else [None]
    )
    rows = [(*key, handle) for revision in revisions if (key := identity(manifest, revision))]
    if rows:
        with ledger() as db:
            db.executemany(
                "INSERT OR IGNORE INTO review_receipts(project,branch,revision,handle) VALUES(?,?,?,?)",
                rows[:1],
            )
            # Keep one immutable receipt. Index any additional native inputs
            # against the same sequence number so existing page cursors survive.
            db.executemany(
                """INSERT OR IGNORE INTO review_sources(project,branch,revision,seq)
                   SELECT ?,?,?,seq FROM review_receipts WHERE handle=?""",
                rows[1:],
            )


def review_history(request: ReviewHistory) -> dict[str, object]:
    """Page stored signed review handles for one revision. Includes indexed CAM, assembly wiring, revision rechecks and checked edits based on this revision. Use issue_list, artifact_read or desktop_present to inspect a result."""
    load(request)
    key = request.project, request.branch, request.revision
    with ledger() as db:
        records = db.execute(
            """
        SELECT seq,handle FROM review_receipts WHERE seq IN (
            SELECT seq FROM review_receipts WHERE project=? AND branch=? AND revision=?
            UNION
            SELECT seq FROM review_sources WHERE project=? AND branch=? AND revision=?
        ) AND seq<? ORDER BY seq DESC LIMIT ?
        """,
            (*key, *key, request.before or 2**63 - 1, request.limit + 1),
        ).fetchall()
    rows = []
    unavailable = 0
    for row in records[: request.limit]:
        try:
            _, manifest, _, _ = verified_manifest(row["handle"])
        except Missing:
            unavailable += 1
            continue
        if identity(manifest, request.revision) != key:
            raise ValueError("Review receipt belongs to a different revision")
        kind = manifest["status"]
        result = {"kind": kind, "run": manifest["run"], "handle": row["handle"]}
        if kind == "cam_sequence":
            report = manifest["report"]
            result.update(
                part=report["part"],
                machining=report["status"],
                issues=[r["code"] for r in report["issues"]],
            )
        elif kind == "branch_harness_review":
            result["wiring"] = manifest["branch_harness"]
        elif kind == "robot_comparison":
            result["recommendation"] = manifest["comparison"]["recommendation"]
        elif kind == "preview":
            if "image_check" in manifest:
                result["picture"] = manifest["image_check"]["status"]
            result.update(
                candidate=manifest["revision"],
                can_commit=manifest["can_commit"],
                failed=[
                    c["code"]
                    for c in manifest.get("design_checks", {}).get("checks", [])
                    if not c["passed"]
                ],
            )
        else:
            result["evidence"] = manifest["recheck"]["evidence"]
        rows.append(result)
    return {
        "revision": request.revision,
        "reviews": rows,
        "unavailable": unavailable,
        "next_before": records[request.limit - 1]["seq"] if len(records) > request.limit else None,
    }
