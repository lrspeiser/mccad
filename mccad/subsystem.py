"""Owner-scoped native drafts stay outside shared revision history until submitted."""

import json
import time
from typing import Literal
from uuid import uuid4

from pydantic import Field

from . import integration
from .assembly_choice import blocked, check_connections, motion, motion_report, overlap, read_plan
from .change import preview
from .native_assembly import Pair
from .project_parts import stored_result
from .revision_graph import CreateBranch, create_branch
from .revision_merge import FieldMerge
from .revisions import (
    Conflict,
    Custom,
    FeatureID,
    Missing,
    Place,
    Project,
    Sha,
    Write,
    edited,
    proposed_record,
    require_head,
)
from .team import ReviewID
from .validation import Strict


class Draft(Strict):
    project: Project
    subsystem: FeatureID
    title: str = Field(min_length=1, max_length=80, pattern=r"\S")
    goals: integration.Goals
    change: Write
    previous: ReviewID | None = None


class DraftQuery(Strict):
    project: Project
    draft: ReviewID | None = None
    base: Sha | None = None


class Submit(Strict):
    project: Project
    draft: ReviewID
    action: Literal["submit", "withdraw"]
    replaces: ReviewID | None = None


class Combine(Strict):
    project: Project
    base: Sha
    drafts: list[ReviewID] = Field(min_length=1, max_length=24)
    positions: list[Place] = Field(default_factory=list, max_length=128)
    clearances: list[Pair] = Field(default_factory=list, max_length=128)


def row(db, project, key, *, private=False):
    result = db.execute(
        "SELECT * FROM integration_drafts WHERE project=? AND id=?", (project, key)
    ).fetchone()
    if not result or (
        result["owner"] != integration.identity() and (private or result["state"] != "submitted")
    ):
        raise Missing("Unknown subsystem draft.")
    return result


def save_draft(request: Draft):
    """Create an immutable private version from main or continue your own draft. Submit separately."""
    edit = request.change
    if edit.project != request.project or edit.branch != "main" or not edit.base or edit.metadata:
        raise ValueError("Pin a main revision of this project and provide only CAD edits.")
    with integration.transaction() as db:
        original = require_head(db, request.project, "main", edit.base)
        if original["source"]["kind"] != "custom.v1":
            raise ValueError("Choose an editable assembly.")
        if request.previous:
            prior = row(db, request.project, request.previous, private=True)
            if prior["subsystem"] != request.subsystem or prior["base"] != edit.base:
                raise Conflict("Start from your own subsystem on this base.")
            original = original | {"source": json.loads(prior["document"])["source"]}
    proposal = proposed_record(edit, original)
    if proposal["source"]["kind"] != "custom.v1":
        raise ValueError("Choose an editable assembly.")
    check_connections(original["source"]["graph"], proposal["source"]["graph"])
    key = uuid4().hex
    doc = {
        "title": request.title,
        "goals": request.goals.model_dump(),
        "previous": request.previous,
        "source": proposal["source"],
        "placements": proposal["plan"]["placements"],
    }
    with integration.transaction() as db:
        require_head(db, request.project, "main", edit.base)
        db.execute(
            "INSERT INTO integration_drafts VALUES(?,?,?,?,?,?,?,?)",
            (
                key,
                request.project,
                integration.identity(),
                request.subsystem,
                edit.base,
                json.dumps(doc),
                "private",
                int(time.time()),
            ),
        )
    return {
        "draft": key,
        "state": "private",
        "subsystem": request.subsystem,
        "base": edit.base,
        "owner": integration.identity(),
        "changed": proposal["changed"],
    }


def describe(r, full=False):
    doc = json.loads(r["document"])
    keys = ("title", "goals", "source", "previous") if full else ("title", "goals")
    return {k: doc[k] for k in keys} | {
        "draft": r["id"],
        "owner": r["owner"],
        "subsystem": r["subsystem"],
        "state": r["state"],
        "base": r["base"],
    }


def drafts(request: DraftQuery):
    """List your own private versions and team submissions or inspect one accessible version."""
    with integration.transaction() as db:
        if request.draft:
            return describe(row(db, request.project, request.draft), True)
        rows = db.execute(
            """SELECT * FROM integration_drafts WHERE project=? AND (owner=? OR state='submitted')
        AND (? IS NULL OR base=?) ORDER BY state='submitted' DESC,rowid DESC LIMIT 100""",
            (request.project, integration.identity(), request.base, request.base),
        )
        return {"drafts": [describe(r) for r in rows]}


def submit(request: Submit):
    """Explicitly share or withdraw your version. A replacement must pin the previous submission."""
    with integration.transaction() as db:
        current = row(db, request.project, request.draft, private=True)
        if request.action == "submit":
            require_head(db, request.project, "main", current["base"])
            old = db.execute(
                "SELECT * FROM integration_drafts WHERE project=? AND base=? AND subsystem=? AND state='submitted'",
                (request.project, current["base"], current["subsystem"]),
            ).fetchone()
            if (
                current["state"] != "private"
                or (old["id"] if old else None) != request.replaces
                or (old and old["owner"] != integration.identity())
            ):
                raise Conflict("The submitted version changed or belongs to another owner.")
            if old:
                db.execute(
                    "UPDATE integration_drafts SET state='replaced' WHERE id=?", (old["id"],)
                )
            state = "submitted"
        else:
            if current["state"] != "submitted":
                raise Conflict("Only a submitted draft can be withdrawn.")
            state = "withdrawn"
        db.execute("UPDATE integration_drafts SET state=? WHERE id=?", (state, current["id"]))
        return {"state": state, "draft": current["id"]}


def integrate(request: Combine):
    """Check all pinned submissions together. Passing creates a separate review branch, never updates main."""
    project = request.project
    with integration.transaction() as db:
        before = require_head(db, project, "main", request.base)
        previous = integration.latest(db, project, "main")
        ids = integration.published(db, project, request.base)
        if ids != sorted(request.drafts):
            raise Conflict("Check all current submissions together. Refresh the versions.")
        rows = [row(db, project, key) for key in request.drafts]
    base = source = before["source"]
    roles = []
    for r in rows:
        proposal = json.loads(r["document"])
        variant = proposal["source"]
        merge = FieldMerge(
            {}, base["graph"]["features"].keys() | variant["graph"]["features"].keys()
        )
        source = merge.merge(("source",), base, source, variant)
        if merge.count:
            return blocked("Conflicting edits", *[i["path"] for i in merge.conflicts])
        roles.append(
            {k: proposal[k] for k in ("title", "goals", "placements")}
            | {"subsystem": r["subsystem"], "owner": r["owner"], "draft": r["id"]}
        )
    check_connections(base["graph"], source["graph"])
    if request.positions:
        edit = Write(project=project, key="place", base=request.base, operations=request.positions)
        source = edited(edit, {"source": source}).model_dump()
    pairs = integration.checked_pairs(
        [p.model_dump() for p in request.clearances]
        + [p for r in roles for p in r["goals"]["clearances"]]
    )
    # The exact preview is detached. Its main-branch command handle is never returned.
    token = uuid4().hex
    command = Write(
        project=project, key=token, base=request.base, source=Custom.model_validate(source)
    )
    draft = preview(command)
    if not draft["can_commit"] or draft["issues"]:
        return blocked(
            "Assembly conflict",
            *[
                overlap(*i["occurrences"], i["volume_mm3"])
                if i["code"] == "SOLID_INTERFERENCE"
                else i["code"]
                for i in draft["issues"]
            ],
        )
    run = draft["run"]
    result = motion(*stored_result(run), pairs)
    report = motion_report(result, draft, [])
    if report["status"] == "blocked":
        return report
    plan = read_plan(run)
    owners = [integration.impacts(before["plan"], plan, r) for r in roles]
    branch = "review-" + token
    create_branch(CreateBranch(project=project, name=branch, revision=request.base))
    # Use the exact checked source and parent. Revisions exclude branch names.
    from .revisions import commit

    accepted = commit(
        command.model_copy(update={"branch": branch}), reviewed_revision=draft["revision"]
    )
    report["review"] = integration.register(
        project=project,
        branch="main",
        base=request.base,
        revision=accepted["revision"],
        run=run,
        summary=report["summary"],
        roles=owners,
        kind="native",
        previous=previous,
        reviewBranch=branch,
        submissions=ids,
        clearances=report["clearances"],
    )
    return report
