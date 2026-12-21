"""Revision-bound subsystem reviews. A vote only applies to the exact checked assembly."""

import hashlib
import json
import time
from contextlib import contextmanager
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .api import outputs
from .change import placement_changes
from .delivery import signed_bytes
from .native_assembly import Pair
from .project_chat import read_saved
from .project_parts import stored_result
from .revisions import (
    Branch,
    Conflict,
    FeatureID,
    Missing,
    Project,
    Sha,
    ledger,
    require_head,
    set_head,
)
from .team import CURRENT, Forbidden, ReviewID
from .validation import Strict


class Target(Strict):
    occurrence: FeatureID
    axis: Literal["x", "y", "z"]
    target_mm: float
    tolerance_mm: float = Field(default=0, ge=0)


class Goals(Strict):
    goal: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    interfaces: list[FeatureID] = Field(default_factory=list, max_length=32)
    targets: list[Target] = Field(default_factory=list, max_length=16)
    clearances: list[Pair] = Field(default_factory=list, max_length=48)


class Board(Strict):
    project: Project
    branch: Branch = "main"
    candidate: ReviewID | None = None


class Pinned(Strict):
    project: Project
    candidate: ReviewID
    revision: Sha
    version: int = Field(ge=1)


class Decision(Pinned):
    subsystem: str = Field(min_length=1, max_length=120)
    decision: Literal["accept", "hold"]
    reason: str = Field(min_length=1, max_length=1000, pattern=r"\S")


@contextmanager
def transaction():
    with ledger() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS integration_drafts (
          id TEXT PRIMARY KEY,project TEXT,owner TEXT,subsystem TEXT,base TEXT,document TEXT,
          state TEXT,created INTEGER);
        CREATE TABLE IF NOT EXISTS integration_candidates (
          id TEXT PRIMARY KEY,project TEXT,branch TEXT,document TEXT,approved INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS integration_by_project ON integration_candidates(project,branch);
        """)
        db.execute("BEGIN IMMEDIATE")
        yield db


def identity():
    actor = CURRENT.get()
    return actor.member if actor else "local"


def published(db, project, base):
    return sorted(
        r[0]
        for r in db.execute(
            "SELECT id FROM integration_drafts WHERE project=? AND base=? AND state='submitted'",
            (project, base),
        )
    )


def checked_pairs(rows):
    # The strictest requirement wins when two people specify the same clearance.
    result = {}
    for rule in rows:
        pair = Pair.model_validate(rule)
        k = tuple(sorted((pair.first, pair.second)))
        result[k] = max(result.get(k, 0), pair.minimum_mm)
    if len(result) > 128:
        raise ValueError("Use at most 128 unique clearance pairs per assembly check.")
    return [{"first": a, "second": b, "minimum_mm": minimum} for (a, b), minimum in result.items()]


def impacts(before, after, role):
    """Measure against each contributor's proposed world pose, including mate-driven moves."""
    role = dict(role)
    spec = Goals.model_validate(role.pop("goals"))
    proposed = role.pop("placements")
    final = after["placements"]
    graph = after["model"]
    watch = set(spec.interfaces) | {t.occurrence for t in spec.targets}
    for p in spec.clearances:
        watch.update((p.first, p.second))
    missing = watch - final.keys()
    if missing:
        raise ValueError("Missing interface " + ", ".join(sorted(missing)))
    changes = []
    for t in spec.targets:
        value = final[t.occurrence]["origin"]["xyz".index(t.axis)]
        if abs(value - t.target_mm) > t.tolerance_mm + 1e-7:
            changes.append(
                f"{t.occurrence} {t.axis.upper()} target {t.target_mm:g} ± {t.tolerance_mm:g} mm, now {value:g} mm"
            )
    for title, old in [("From draft", proposed), ("From assembly", before["placements"])]:
        keys = watch or old.keys()
        for move in placement_changes({k: old[k] for k in keys if k in old}, final):
            k = move["occurrence"]
            if watch:
                start = ", ".join(f"{x:g}" for x in old[k]["origin"])
                end = ", ".join(f"{x:g}" for x in final[k]["origin"])
                changes.append(
                    f"{title} · {k} ({start}) → ({end}) mm"
                    + (" · rotated" if move["rotated"] else "")
                )
                continue
            delta = " / ".join(f"{d:+g}" for d in move["translation_mm"])
            changes.append(
                f"{title} · {move['occurrence']} ΔXYZ {delta} mm"
                + (" · rotated" if move["rotated"] else "")
            )
    prior = before["model"]
    for name in sorted(watch):

        def connectors(g, name=name):
            part = g["occurrences"].get(name, {}).get("part")
            return g["parts"].get(part, {}).get("connectors", {})

        old, new = connectors(prior), connectors(graph)
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                changes.append(f"Connector changed · {name} / {key}")

    for table in ("mates", "parts", "occurrences", "frames", "features"):
        old = prior.get(table, {})
        new = graph.get(table, {})
        names = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
        if names:
            changes.append(
                "Changed "
                + table
                + " · "
                + ", ".join(names[:6])
                + (f" +{len(names) - 6}" if len(names) > 6 else "")
            )
    return {**role, "goal": spec.goal, "changes": changes, "decision": "pending", "reason": ""}


def latest(db, project, branch):
    row = db.execute(
        "SELECT id FROM integration_candidates WHERE project=? AND branch=? AND approved=1 ORDER BY rowid DESC LIMIT 1",
        (project, branch),
    ).fetchone()
    return row[0] if row else None


def fresh(db, doc):
    project = doc["project"]
    if latest(db, project, doc["branch"]) != doc["previous"]:
        raise Conflict("Another assembly was approved. Check a fresh candidate.")
    if doc["kind"] == "native":
        require_head(db, project, "main", doc["base"])
        require_head(db, project, doc["reviewBranch"], doc["revision"])
        if published(db, project, doc["base"]) != doc["submissions"]:
            raise Conflict("The submitted versions changed. Check the assembly again.")
    else:
        from .assembly_choice import projects

        index = projects()
        hidden = {
            r.get("id")
            for r in (read_saved(outputs() / "desktop" / "file-trash.json") or {}).get(
                "entries", []
            )
            if isinstance(r, dict)
        }
        for pin in doc["pins"]:
            key = (pin["project"], pin["branch"])
            row = index.get(key)
            if (
                row is None
                or "review/" + pin["run"] in hidden
                or row.get("revision") != pin["head"]
            ):
                raise Conflict("A source design changed or was removed. Check the assembly again.")
            if row.get("designLink") != pin.get("link"):
                raise Conflict("Subsystem goals changed. Recheck the assembly.")
        if "review/" + doc["run"] in hidden:
            raise Conflict("Restore the candidate before approval.")
        for run, sha in doc["manifests"].items():
            root = outputs() / "v2" / run
            try:
                raw = (root / "manifest.json").read_bytes()
            except OSError as exc:
                raise Conflict("A reviewed CAD file is unavailable.") from exc
            if hashlib.sha256(raw).hexdigest() != sha:
                raise Conflict("The reviewed CAD changed.")
            signed_bytes(root, json.loads(raw), "source.json")


def manifest_hashes(runs):
    return {
        r: hashlib.sha256((stored_result(r)[0] / "manifest.json").read_bytes()).hexdigest()
        for r in runs
    }


def visible(db, doc):
    doc = dict(doc)
    if doc["status"] == "approved":
        if latest(db, doc["project"], doc["branch"]) != doc["candidate"]:
            doc["status"] = "superseded"
    else:
        try:
            fresh(db, doc)
        except (ValueError, RuntimeError) as e:
            doc.update(status="stale", problem=str(e))
    who = identity()
    doc["canApprove"] = doc["status"] == "ready" and (
        not CURRENT.get() or CURRENT.get().role == "approver"
    )
    doc["roles"] = [
        dict(r, canDecide=(who == r["owner"] and doc["status"] in ("pending", "held", "ready")))
        for r in doc["roles"]
    ]
    return {k: v for k, v in doc.items() if k not in {"pins", "submissions", "manifests"}}


def register(
    *, project, branch, base, revision, run, summary, roles, clearances, kind, previous, **extra
):
    if not roles or len({r["subsystem"] for r in roles}) != len(roles):
        raise ValueError("Select one draft per subsystem for review.")
    doc = dict(
        project=project,
        branch=branch,
        candidate=uuid4().hex,
        revision=revision,
        run=run,
        base=base,
        summary=summary,
        roles=roles,
        kind=kind,
        previous=previous,
        created=int(time.time()),
        author=identity(),
        version=1,
        status="pending",
        clearances=clearances,
        history=[],
        **extra,
    )
    with transaction() as db:
        fresh(db, doc)
        db.execute(
            "INSERT INTO integration_candidates(id,project,branch,document) VALUES (?,?,?,?)",
            (doc["candidate"], project, branch, json.dumps(doc)),
        )
        return visible(db, doc)


def get(db, request):
    row = db.execute(
        "SELECT document FROM integration_candidates WHERE project=? AND id=?",
        (request.project, request.candidate),
    ).fetchone()
    if not row:
        raise Missing("Unknown assembly review.")
    return json.loads(row[0])


def board(request: Board):
    """Read one review or list recent assembly candidates and the approved snapshot."""
    with transaction() as db:
        if request.candidate:
            return visible(db, get(db, request))
        rows = db.execute(
            "SELECT document FROM integration_candidates WHERE project=? AND branch=? ORDER BY rowid DESC LIMIT 32",
            (request.project, request.branch),
        )
        approved = latest(db, request.project, request.branch)

        def summary(doc):
            return {
                k: doc[k]
                for k in ("candidate", "revision", "run", "summary", "version", "status", "created")
            }

        items = []
        for row in rows:
            doc = json.loads(row[0])
            if doc["status"] == "approved" and doc["candidate"] != approved:
                doc["status"] = "superseded"
            items.append(summary(doc))
        current = (
            summary(get(db, request.model_copy(update={"candidate": approved})))
            if approved
            else None
        )
        return {"candidates": items, "approved": current}


def change(request):
    """Write a version-checked owner decision or promote the reviewed immutable snapshot."""
    with transaction() as db:
        doc = get(db, request)
        if (
            request.version != doc["version"]
            or request.revision != doc["revision"]
            or doc["status"] == "approved"
        ):
            raise Conflict("Review changed or closed. Refresh before acting.")
        fresh(db, doc)
        who = identity()
        event = {"actor": who, "at": int(time.time()), "version": doc["version"]}
        approve = not isinstance(request, Decision)
        if not approve:
            role = next((r for r in doc["roles"] if r["subsystem"] == request.subsystem), None)
            if not role or who != role["owner"]:
                raise Forbidden("Only the subsystem owner can record this decision.")
            role.update(decision=request.decision, reason=request.reason)
            event.update(
                subsystem=request.subsystem, decision=request.decision, reason=request.reason
            )
            votes = {r["decision"] for r in doc["roles"]}
            doc["status"] = (
                "held" if "hold" in votes else "ready" if votes == {"accept"} else "pending"
            )
        else:
            if CURRENT.get() and CURRENT.get().role != "approver":
                raise Forbidden("Requires an assembly approver.")
            if doc["status"] != "ready" or any(r["decision"] != "accept" for r in doc["roles"]):
                raise Conflict(
                    "Every subsystem owner must accept this version. Resolve holds first."
                )
            if doc["kind"] == "native":
                set_head(db, request.project, "main", doc["revision"], reviewed=True)
            doc.update(status="approved", approvedBy=who)
            event.update(decision="approve")
        doc["history"].append(event)
        doc["version"] += 1
        db.execute(
            "UPDATE integration_candidates SET document=?,approved=? WHERE id=?",
            (json.dumps(doc), int(approve), request.candidate),
        )
        return visible(db, doc)
