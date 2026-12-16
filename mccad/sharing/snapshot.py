"""Checked native history, brief notes and optional attachments. Chats stay local."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from grotto_sdk.crypto import b64, encode, raw, sha

from ..api import outputs
from ..design_workflow import (
    MAX_ATTACHMENT,
    MAX_FILES,
    AttachmentName,
    WorkflowNotes,
    WorkflowProject,
    blob,
    change_brief,
    empty,
    log_step,
    media,
    workflow_read,
)
from ..project_archive import read_archive, write_archive
from ..revisions import Missing, Read, checked, head, ledger, row_at, set_head, write_record
from .github import MAX_BYTES, Changed


class Diverged(Changed):
    """Histories have no fast-forward relationship."""


def brief(state, include):
    return {
        "notes": state["notes"],
        "refs": [[row["filename"], row["id"]] for row in state["attachments"]] if include else [],
    }


def marker(revision, state, include):
    return sha(encode([revision, brief(state, include)])) if revision else None


def tip_or_none(db, project, branch):
    try:
        return head(db, project, branch)
    except Missing:
        return None


def current(project, branch, include):
    with ledger() as db:
        row = tip_or_none(db, project, branch)
        revision = checked(row)["revision"] if row else None
    state = workflow_read(WorkflowProject(project=project, branch=branch))
    return revision, marker(revision, state, include)


def export(project, branch, include):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "project.mccad"
        index = write_archive(Read(project=project, branch=branch), path)
        state = workflow_read(WorkflowProject(project=project, branch=branch))
        files = []
        if include:
            for row in state["attachments"]:
                if row["extension"] != Path(row["filename"]).suffix.lower() or not row[
                    "extension"
                ].startswith("."):
                    raise ValueError("Invalid attachment extension")
                AttachmentName(project=project, filename=row["filename"])
                file = blob(row)
                if (
                    file.is_symlink()
                    or file.resolve().parent != outputs().resolve() / "workflow-files"
                ):
                    raise ValueError("Attachment outside project storage")
                data = file.read_bytes()
                if sha(data) != row["id"]:
                    raise ValueError("Brief attachment changed")
                files.append([row["filename"], b64(data)])
        pack = encode(
            {
                "version": 1,
                "cad": b64(path.read_bytes()),
                "branch": branch,
                "notes": state["notes"],
                "files": files,
                "include": include,
            }
        )
        if len(pack) > MAX_BYTES - 28:
            raise ValueError(
                "Encrypted export would exceed 32 MiB. Reduce the attached files first."
            )
        return pack, index.head, marker(index.head, state, include)


def unpack(data):
    package = json.loads(data)
    if (
        package["version"] != 1
        or type(package["include"]) is not bool
        or len(package["files"]) > MAX_FILES
        or (not package["include"] and package["files"])
    ):
        raise ValueError("Unsupported shared project format")
    with ZipFile(io.BytesIO(raw(package["cad"]))) as archive:
        index, project, rows, mapping = read_archive(archive, None)
    if mapping[index.head] != index.head:
        raise ValueError("Cannot reproduce the signed revision with this engine")
    notes = WorkflowNotes(
        project=project, branch=package["branch"], notes=package["notes"], expected_version=0
    )
    files = []
    for name, body in package["files"]:
        AttachmentName(project=project, filename=name)
        content = raw(body)
        if not 0 < len(content) <= MAX_ATTACHMENT:
            raise ValueError("Invalid shared attachment size")
        mime, text, size, truncated = media(name, content)
        files.append(
            (
                {
                    "id": sha(content),
                    "filename": name,
                    "extension": Path(name).suffix.lower(),
                    "media_type": mime,
                    "text": text,
                    "bytes": len(content),
                    "image_size": size,
                    "truncated": truncated,
                },
                content,
            )
        )
    return notes, rows, files, package["include"]


def apply(data, destination, expected, *, fork=None, expected_marker=None, allow_divergence=False):
    notes, rows, files, include = unpack(data)
    project, branch = notes.project, fork or notes.branch
    if destination and (project, notes.branch, include) != destination:
        raise ValueError("The remote snapshot belongs to a different project or scope")
    incoming = {"notes": notes.notes, "attachments": [row for row, _ in files]}
    if expected_marker != marker(rows[-1]["revision"], incoming, include):
        raise ValueError("Project contents do not match the signed snapshot")
    from .service import hidden

    if not destination:
        from .service import bindings

        if any(b.get("project") == project and b.get("branch") == branch for b in bindings()):
            raise Changed("This design is already linked to another project")
    if hidden(project, branch):
        raise Changed("Restore the local project from Trash before syncing")
    if notes.branch != "main":
        raise Changed("The shared project must track the main branch")
    request = WorkflowProject(project=project, branch=branch)
    workflow_read(request)  # initialize the existing workflow schema
    with ledger() as db:
        db.execute("ATTACH DATABASE ? AS flow", (str(outputs() / "workflows.sqlite"),))
        db.execute("BEGIN IMMEDIATE")
        main = head(db, project)
        tip = tip_or_none(db, project, branch)
        revision = checked(tip)["revision"] if tip else None
        current_state = db.execute(
            "SELECT body FROM flow.workflow WHERE project=? AND branch=?", (project, branch)
        ).fetchone()
        state = json.loads(current_state[0]) if current_state else empty(request)
        if revision and marker(revision, state, include) == expected_marker and expected is None:
            # Rejoining or reopening an already preserved incoming branch is idempotent.
            return project, branch, revision, expected_marker, include
        if marker(revision, state, include) != expected or (
            not revision and current_state and state["version"]
        ):
            raise Changed("Local design or brief changed. Sync again to review the two versions.")
        if revision and not allow_divergence and revision not in {r["revision"] for r in rows}:
            raise Diverged("The shared history diverged. Preserve it as a separate branch.")
        if fork and (main is None or not row_at(db, project, rows[0]["revision"])):
            raise Changed("Unrelated histories. Open the incoming project in a separate workspace.")
        if branch != "main" and main:
            set_head(db, project, "main", checked(main)["revision"])
        for item in rows:
            record = item.copy()
            digest = record.pop("revision")
            actual = write_record(db, record, "share." + digest, digest)
            if actual["revision"] != digest:
                raise ValueError("Imported revision failed verification")
        set_head(db, project, branch, rows[-1]["revision"])
        if include:
            state["attachments"] = []
            for row, content in files:
                path = blob(row)
                path.parent.mkdir(mode=0o700, exist_ok=True)
                if (
                    path.is_symlink()
                    or path.resolve().parent != outputs().resolve() / "workflow-files"
                ):
                    raise ValueError("Invalid attachment destination")
                if path.exists():
                    if sha(path.read_bytes()) != row["id"]:
                        raise ValueError("An existing reference is damaged")
                else:
                    with path.open("xb") as f:
                        f.write(content)
                state["attachments"].append(row)
        state["notes"] = notes.notes
        change_brief(state)
        log_step(state, "brief", "Received shared design", rows[-1]["revision"])
        db.execute(
            "INSERT OR REPLACE INTO flow.workflow VALUES (?,?,?)",
            (project, branch, encode(state).decode()),
        )
    return (
        project,
        branch,
        rows[-1]["revision"],
        marker(rows[-1]["revision"], state, include),
        include,
    )


def preserve(project, branch, revision, expected, include):
    plain, rev, fmt = export(project, branch, include)
    if rev != revision or fmt != expected:
        raise Changed("Local data changed before resolution")
    name = "outgoing-" + expected[:16]
    if current(project, name, include)[1] != expected:
        apply(plain, (project, branch, include), None, fork=name, expected_marker=expected)
