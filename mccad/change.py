"""Preview a CAD command with the exact kernel, then commit its signed result."""

import hashlib
import hmac
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .api import outputs
from .assembly_edit import Handle
from .packages import build_record, publish, save, verified_manifest
from .revisions import Conflict, Project, Sha, Write, checked, commit, head, ledger, proposed_record
from .study import digest
from .validation import Strict


class Accept(Strict):
    preview: Handle
    project: Project
    revision: Sha


def preview(request: Write):
    with ledger() as db:
        row = head(db, request.project)
        record = proposed_record(request, checked(row) if row else None)
    revision = digest(record)
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        result = build_record(root, record)
        props = json.loads((root / "properties.json").read_text())
        issues = [
            {
                "code": "SOLID_INTERFERENCE",
                "occurrences": [clash["a"], clash["b"]],
                "volume_mm3": clash["volume_mm3"],
            }
            for clash in props["interferences"][:40]
        ]
        save(root, "command.json", request.model_dump())
        return publish(
            root,
            record | {"revision": revision},
            result
            | {
                "status": "preview",
                "project": request.project,
                "base": request.base,
                "changed": record["changed"],
                "issues": issues,
                "can_commit": not result["interference_count"],
            },
        )


def accept(request: Accept):
    root, manifest, _, _ = verified_manifest(request.preview)
    if manifest.get("status") != "preview":
        raise Conflict("PREVIEW_REQUIRED: supply the handle of a checked change preview")
    if manifest["project"] != request.project or manifest["revision"] != request.revision:
        raise Conflict("PREVIEW_MISMATCH: project or revision differs from the selected preview")
    if not manifest["can_commit"]:
        raise Conflict("SOLID_INTERFERENCE: resolve the preview interferences before committing")
    command = (root / "command.json").read_bytes()
    if not hmac.compare_digest(
        hashlib.sha256(command).hexdigest(), manifest["sha256"]["command.json"]
    ):
        raise Conflict("PREVIEW_CHANGED: command digest does not match the approved preview")
    return commit(Write.model_validate_json(command), reviewed_revision=request.revision)
