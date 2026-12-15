"""Project membership and revision review for the private team transport."""

import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .api import outputs
from .packages import verified_manifest
from .revisions import Conflict, FeatureID, Missing, Project, Read, Sha, load
from .validation import Strict

Role = Literal["viewer", "editor", "approver"]
UserRole = Literal["admin", "viewer", "editor", "approver"]
ReviewID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
CREDENTIAL = re.compile(r"mc[ai]_[a-zA-Z0-9_-]{43}")
INVITATION_SECONDS = 3600
MAX_TERM = 30 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS grants (
    project TEXT NOT NULL,
    member TEXT NOT NULL,
    role TEXT NOT NULL,
    state TEXT NOT NULL,
    digest TEXT UNIQUE NOT NULL,
    expires INTEGER NOT NULL,
    duration INTEGER NOT NULL,
    PRIMARY KEY (project, member)
);
CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY,
    project TEXT NOT NULL,
    revision TEXT NOT NULL,
    author TEXT NOT NULL,
    anchor_type TEXT,
    anchor_id TEXT,
    body TEXT NOT NULL,
    created INTEGER NOT NULL,
    resolved INTEGER,
    resolved_by TEXT
);
CREATE INDEX IF NOT EXISTS comments_project_revision ON comments(project, revision, created, id);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    project TEXT NOT NULL,
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    at INTEGER NOT NULL,
    details TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_project ON audit(project, id);
"""


class Forbidden(ValueError):
    pass


@dataclass(frozen=True)
class Actor:
    root: Path
    project: str
    member: str
    role: UserRole

    @property
    def workspace(self):
        return self.root / ".team" / "projects" / self.project


CURRENT: ContextVar[Actor | None] = ContextVar("team_actor", default=None)


class TeamEmpty(Strict):
    pass


class TeamPage(Strict):
    after: int = Field(default=0, ge=0)
    limit: int = Field(default=40, ge=1, le=100)


class MemberPage(Strict):
    after: FeatureID | None = None
    limit: int = Field(default=40, ge=1, le=100)


class Invite(Strict):
    action: Literal["invite"]
    member: FeatureID
    role: Role
    duration_s: int = Field(default=7 * 86400, ge=60, le=MAX_TERM)


class Revoke(Strict):
    action: Literal["revoke"]
    member: FeatureID


class AccessUpdate(Strict):
    change: Annotated[Invite | Revoke, Field(discriminator="action")]


class Anchor(Strict):
    kind: Literal["feature", "occurrence"]
    id: FeatureID


class AddComment(Strict):
    action: Literal["add"]
    revision: Sha
    anchor: Anchor | None = None
    body: str = Field(min_length=1, max_length=4000)


class ResolveComment(Strict):
    action: Literal["resolve"]
    comment: ReviewID


class CommentPage(TeamPage):
    include_ancestors: bool = Field(
        default=False,
        description="Include comments on both branch parents. Compare feature and occurrence fingerprints at the requested revision.",
    )
    action: Literal["list"]
    revision: Sha


class Review(Strict):
    review: Annotated[AddComment | ResolveComment | CommentPage, Field(discriminator="action")]


def now():
    return int(time.time())


def database(root):
    return root / ".team" / "access.sqlite3"


@contextmanager
def store(root):
    db = sqlite3.connect(database(root), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def setup(root):
    database(root).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with store(root) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)


def fingerprint(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def credential(prefix):
    return prefix + secrets.token_urlsafe(32)


def header_token(header, prefix):
    scheme, _, token = header.partition(" ")
    if scheme.lower() == "bearer" and token.startswith(prefix) and CREDENTIAL.fullmatch(token):
        return token
    return None


def active(actor):
    if actor is None:
        raise Forbidden("A team project session is required")
    return actor


def event(db, actor, action, **details):
    db.execute(
        "INSERT INTO audit(project, actor, role, action, at, details) VALUES (?, ?, ?, ?, ?, ?)",
        (actor.project, actor.member, actor.role, action, now(), json.dumps(details)),
    )


def audit(actor, action, **details):
    with store(actor.root) as db:
        event(db, actor, action, **details)


def administrative_actor(root, project, member, duration):
    project = TypeAdapter(Project).validate_python(project)
    member = TypeAdapter(FeatureID).validate_python(member)
    if not 60 <= duration <= MAX_TERM:
        raise ValueError("Administrator term must be 60 seconds to 30 days")
    setup(root)
    actor = Actor(root, project, member, "admin")
    token, expires = credential("mca_"), now() + duration
    with store(root) as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute(
            "SELECT role FROM grants WHERE project=? AND member=?", (project, member)
        ).fetchone()
        if current and current["role"] != "admin":
            raise Conflict("A collaborator already uses that member name")
        db.execute(
            """
            INSERT INTO grants VALUES (?, ?, 'admin', 'active', ?, ?, ?)
            ON CONFLICT(project, member) DO UPDATE SET
              digest=excluded.digest, expires=excluded.expires, duration=excluded.duration
            """,
            (project, member, fingerprint(token), expires, duration),
        )
        event(db, actor, "member.bootstrap")
    return {
        "project": project,
        "member": member,
        "role": "admin",
        "expires": expires,
        "token": token,
    }


def authenticate(root, header):
    token = header_token(header, "mca_")
    if not token or not database(root).is_file():
        return None
    with store(root) as db:
        row = db.execute(
            """
            SELECT project, member, role FROM grants
            WHERE digest=? AND state='active' AND expires>?
            """,
            (fingerprint(token), now()),
        ).fetchone()
    if row:
        return Actor(root, row["project"], row["member"], row["role"])
    return None


def redeem(root, header):
    invitation = header_token(header, "mci_")
    if not invitation or not database(root).is_file():
        return None
    token = credential("mca_")
    with store(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM grants WHERE digest=? AND state='invited' AND expires>?",
            (fingerprint(invitation), now()),
        ).fetchone()
        if row is None:
            return None
        actor = Actor(root, row["project"], row["member"], row["role"])
        expires = now() + row["duration"]
        db.execute(
            "UPDATE grants SET digest=?, expires=?, state='active' WHERE project=? AND member=?",
            (fingerprint(token), expires, actor.project, actor.member),
        )
        event(db, actor, "member.join")
    return {
        "project": actor.project,
        "member": actor.member,
        "role": actor.role,
        "expires": expires,
        "token": token,
    }


def access_update(request: AccessUpdate):
    actor, change = active(CURRENT.get()), request.change
    if actor.role != "admin":
        raise Forbidden("Only project administrators can manage membership")
    with store(actor.root) as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute(
            "SELECT role, state, expires FROM grants WHERE project=? AND member=?",
            (actor.project, change.member),
        ).fetchone()
        if current and current["role"] == "admin":
            raise Forbidden("Manage administrator keys on the server")
        if isinstance(change, Revoke):
            if current is None:
                raise Missing("Unknown member")
            if current["state"] != "revoked":
                db.execute(
                    "UPDATE grants SET state='revoked' WHERE project=? AND member=?",
                    (actor.project, change.member),
                )
                event(db, actor, "member.revoke", member=change.member)
            return {"member": change.member, "state": "revoked"}
        if current and current["state"] != "revoked" and current["expires"] > now():
            raise Conflict("This member has a current grant or invitation")
        ticket, expires = credential("mci_"), now() + INVITATION_SECONDS
        db.execute(
            """
            INSERT INTO grants VALUES (?, ?, ?, 'invited', ?, ?, ?)
            ON CONFLICT(project, member) DO UPDATE SET
              role=excluded.role, state=excluded.state, digest=excluded.digest,
              expires=excluded.expires, duration=excluded.duration
            """,
            (
                actor.project,
                change.member,
                change.role,
                fingerprint(ticket),
                expires,
                change.duration_s,
            ),
        )
        event(db, actor, "member.invite", member=change.member, role=change.role)
    return {
        "member": change.member,
        "state": "invited",
        "role": change.role,
        "expires": expires,
        "invitation": ticket,
    }


def members(request: MemberPage):
    actor = active(CURRENT.get())
    with store(actor.root) as db:
        rows = db.execute(
            """
            SELECT member, role, state, expires FROM grants WHERE project=? AND member>?
            ORDER BY member LIMIT ?
            """,
            (actor.project, request.after or "", request.limit + 1),
        ).fetchall()
    page = [dict(row) for row in rows[: request.limit]]
    for row in page:
        if row["state"] != "revoked" and row["expires"] <= now():
            row["state"] = "expired"
    return {
        "project": actor.project,
        "members": page,
        "next_after": page[-1]["member"] if len(rows) > request.limit else None,
    }


def get_comment(db, project, key):
    row = db.execute("SELECT * FROM comments WHERE project=? AND id=?", (project, key)).fetchone()
    if row is None:
        raise Missing("Unknown review comment")
    return dict(row)


def review(request: Review):
    actor, change = active(CURRENT.get()), request.review
    with store(actor.root) as db:
        if isinstance(change, CommentPage):
            current = load(Read(project=actor.project, revision=change.revision))
            revisions = [change.revision]
            if change.include_ancestors:
                from .revision_graph import ancestry
                from .revisions import ledger

                with ledger() as history:
                    revisions = list(ancestry(history, actor.project, change.revision))
            rows = db.execute(
                """
                SELECT rowid AS cursor, * FROM comments WHERE project=? AND revision IN (SELECT value FROM json_each(?)) AND rowid>?
                ORDER BY rowid LIMIT ?
                """,
                (actor.project, json.dumps(revisions), change.after, change.limit + 1),
            ).fetchall()
            page = [dict(row) for row in rows[: change.limit]]
            if change.include_ancestors:
                now_marks = current["plan"]["fingerprints"]
                previous = {change.revision: now_marks}
                for row in page:
                    if not row["anchor_type"]:
                        row["anchor_status"] = "project"
                        continue
                    key = row["anchor_type"] + "." + row["anchor_id"]
                    revision = row["revision"]
                    if revision not in previous:
                        previous[revision] = load(Read(project=actor.project, revision=revision))[
                            "plan"
                        ]["fingerprints"]
                    row["anchor_status"] = (
                        "missing"
                        if key not in now_marks
                        else "unchanged"
                        if now_marks[key] == previous[revision].get(key)
                        else "changed"
                    )
            return {
                "revision": change.revision,
                "comments": page,
                "next_after": page[-1]["cursor"] if len(rows) > change.limit else None,
            }
        if actor.role == "viewer":
            raise Forbidden("Viewers have read-only project access")
        if isinstance(change, ResolveComment):
            db.execute("BEGIN IMMEDIATE")
            comment = get_comment(db, actor.project, change.comment)
            if comment["author"] != actor.member and actor.role not in {"editor", "admin"}:
                raise Forbidden(
                    "Only the author, an editor or an administrator can resolve this comment"
                )
            if comment["resolved"] is None:
                db.execute(
                    "UPDATE comments SET resolved=?, resolved_by=? WHERE project=? AND id=?",
                    (now(), actor.member, actor.project, change.comment),
                )
                event(
                    db,
                    actor,
                    "review.resolve",
                    comment=change.comment,
                    revision=comment["revision"],
                )
            return get_comment(db, actor.project, change.comment)

        record = load(Read(project=actor.project, revision=change.revision))
        kind = identifier = None
        if change.anchor:
            kind, identifier = change.anchor.kind, change.anchor.id
            group = "features" if kind == "feature" else "occurrences"
            if identifier not in record["plan"]["model"][group]:
                raise ValueError("The review anchor is absent from the selected revision")
        body = change.body.strip()
        if not body:
            raise ValueError("Write a review comment")
        key = secrets.token_hex(16)
        db.execute(
            """
            INSERT INTO comments(id, project, revision, author, anchor_type, anchor_id, body, created)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (key, actor.project, change.revision, actor.member, kind, identifier, body, now()),
        )
        event(db, actor, "review.add", comment=key, revision=change.revision)
        return get_comment(db, actor.project, key)


def audit_list(request: TeamPage):
    actor = active(CURRENT.get())
    if actor.role != "admin":
        raise Forbidden("Only project administrators can read the audit log")
    with store(actor.root) as db:
        rows = db.execute(
            "SELECT * FROM audit WHERE project=? AND id>? ORDER BY id LIMIT ?",
            (actor.project, request.after, request.limit + 1),
        ).fetchall()
    page = [dict(row) | {"details": json.loads(row["details"])} for row in rows[: request.limit]]
    return {"events": page, "next_after": page[-1]["id"] if len(rows) > request.limit else None}


def guard_request(actor, route, request):
    if actor is None:
        return
    source = getattr(request, "source", None)
    projects = (
        getattr(request, "project", actor.project),
        getattr(source, "project", actor.project),
    )
    if route == "/v2/robots/compare":
        projects += tuple(getattr(r.source, "project", actor.project) for r in request.robots)
    if any(project != actor.project for project in projects):
        raise Forbidden("This credential is scoped to a different project")
    if route in {"/v2/release/authorize", "/v2/cam/post"} and request.reviewer != actor.member:
        raise Forbidden("The reviewer must match the authenticated member")
    if route == "/v2/release/publish":
        _, manifest, _, _ = verified_manifest(request.handle)
        if manifest.get("reviewer") != actor.member:
            raise Forbidden("The approval must belong to the authenticated member")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["bootstrap"])
    parser.add_argument("project")
    parser.add_argument("member")
    parser.add_argument("--duration", type=int, default=86400, help="Administrator term in seconds")
    parser.add_argument(
        "--token-file", type=Path, help="Write the credential into a new owner-only file"
    )
    args = parser.parse_args()
    if args.token_file:
        fd = os.open(args.token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="ascii") as target:
                result = administrative_actor(outputs(), args.project, args.member, args.duration)
                target.write(result.pop("token") + "\n")
                target.flush()
                os.fsync(target.fileno())
        except (OSError, ValueError, sqlite3.Error):
            args.token_file.unlink(missing_ok=True)
            raise
    else:
        result = administrative_actor(outputs(), args.project, args.member, args.duration)
    print(json.dumps(result))
