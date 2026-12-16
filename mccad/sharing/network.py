"""Outpace project access to Grotto. Compute is a separate local, per-device consent."""

import fcntl
import json
import os
import time
from typing import Literal

from pydantic import Field, model_validator

from grotto_sdk import Channel, auth, crypto, jobs

from ..validation import Strict
from .github import REPOSITORY, GitHub, Offline, auth_folder
from .service import ProjectSync, listed, workspace
from .solver import Recipe, execute, merge


class GrottoRequest(Strict):
    action: Literal[
        "account",
        "sign_in",
        "sign_out",
        "shared",
        "presence",
        "pulse",
        "compute_permission",
        "compute_start",
        "compute_status",
        "compute_cancel",
    ]
    repo: str | None = Field(default=None, pattern=f"^{REPOSITORY}$")
    confirm: bool = False
    use_existing: bool = False
    enabled: bool | None = None
    recipe: Recipe | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.action not in ("account", "sign_in", "sign_out", "shared") and not self.repo:
            raise ValueError("Choose a shared project")
        if (
            self.action not in ("account", "shared", "presence", "compute_status")
            and not self.confirm
        ):
            raise ValueError("Confirm this specific action first")
        if self.action == "compute_permission" and self.enabled is None:
            raise ValueError("Explicitly enable or disable this computer for this project")
        if self.action == "compute_start" and self.recipe is None:
            raise ValueError("Choose an approved numerical recipe")
        return self


def report(channel, payload):
    job = payload.get("job")
    if not job:
        return {"state": "idle"}
    results = jobs.collect(channel, job)
    status = {
        "id": job["id"],
        "kind": job["request"]["kind"],
        "completed": len(results),
        "devices": len(job["devices"]),
    }
    if len(results) != len(job["devices"]):
        return {**status, "state": "expired" if job["expires"] <= time.time() else "waiting"}
    if any("error" in r for r in results.values()):
        return {**status, "state": "failed"}
    try:
        data = merge(Recipe.model_validate(job["request"]), list(results.values()))
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError):
        return {**status, "state": "failed"}
    return {**status, "state": "completed", **data}


def coordinate(sync, req):
    sync.verify()
    if not sync.local.get("project") or sync.fp not in sync.devices:
        raise ValueError("Join and approve this Mac before using project services")
    if sync.header["marker"] != sync.local["base"] or sync.local.get("conflict"):
        raise ValueError("Sync and resolve pending changes before using project services")
    if any(d["uid"] not in sync.members for d in sync.devices.values()):
        raise ValueError("The owner must refresh access before sharing project activity")
    channel = Channel(
        sync.git, sync.scope, sync.key(), sync.fp, sync.signer, sync.devices
    ).refresh()
    payload = channel.latest(sync.fp).copy()
    allowed = sync.local.get("compute_device") == sync.fp
    if req.action == "compute_permission":
        allowed = req.enabled

    if req.action in ("pulse", "compute_permission", "compute_start", "compute_cancel"):
        from .snapshot import current

        revision, marker = current(
            sync.local["project"], sync.local["branch"], sync.local["include"]
        )
        editing = marker != sync.header["marker"]
        payload.update(
            editing=editing,
            last_edit=sync.local.get("last_edit"),
            compute=bool(allowed and not editing),
        )
        if not allowed or req.action == "compute_cancel":
            payload.pop("job", None)
        if req.action == "compute_start":
            if not allowed:
                raise ValueError("Enable compute for this Mac and project first")
            if editing:
                raise ValueError("Sync edits before starting a distributed study")
            if report(channel, payload)["state"] == "waiting":
                raise ValueError("Finish or cancel the current study first")
            payload["job"] = jobs.submit(channel, req.recipe.model_dump(exclude_none=True))
        if req.action in ("pulse", "compute_start") and allowed and not editing:

            def run(spec, index, total):
                return execute(
                    Recipe.model_validate(spec), sync.local["project"], revision, index, total
                )

            jobs.process(channel, payload, run, consent=allowed)
        if sync.git.read("outpace.json")[1] != sync.etag:
            raise ValueError("Project changed during this operation. Sync and retry.")
        channel.publish(payload)
        if req.action == "compute_permission" and allowed:
            # A failed or stale registration must never activate a local worker.
            sync.save(compute_device=sync.fp)
    return {
        "repo": sync.git.repo,
        "device": sync.fp,
        "compute_enabled": allowed,
        "last_sync": sync.local.get("last_sync"),
        "job": report(channel, payload),
        "people": [{**p, "login": sync.members[p["github_id"]]} for p in channel.presence()],
    }


def grotto_project(request: GrottoRequest) -> dict[str, object]:
    """Sign in via GitHub, list shared projects, inspect presence or publish an idle pulse. Use explicit consent per project to enable bounded peer compute. Never enable compute without user approval. A pulse can process one opted-in numerical task. No paid machines or remote commands."""
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Grotto requires a single local workspace")
    folder = workspace()
    path = folder / (crypto.sha((request.repo or "accounts").lower().encode()) + ".lock")
    with (folder / ".workspace.lock").open("ab") as guard, path.open("ab") as lock:
        try:
            mode = fcntl.LOCK_EX if request.action in ("sign_in", "sign_out") else fcntl.LOCK_SH
            fcntl.flock(guard, mode | fcntl.LOCK_NB)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Project busy. Retry shortly.") from exc
        if request.action == "account":
            return auth.status(auth_folder())
        if request.action == "sign_in":
            return auth.begin(auth_folder(), request.use_existing)
        if request.action == "sign_out":
            for binding in folder.glob("*.json"):
                local = json.loads(binding.read_bytes())
                if local.get("compute_device"):
                    crypto.save(binding, {**local, "compute_device": None})
            return auth.sign_out(auth_folder())
        if request.action == "compute_permission" and not request.enabled:
            # Local revocation must work offline. Never leave an active worker on a failed request.
            file = path.with_suffix(".json")
            if not file.is_file():
                raise ValueError("No local project binding")
            crypto.save(file, {**json.loads(file.read_bytes()), "compute_device": None})
        git = None
        try:
            git = GitHub()
            user = git.identity()
            if request.action == "shared":
                return {
                    "login": user["login"],
                    "invitations": git.invitations(),
                    "projects": git.shared(),
                    "local": listed()["projects"],
                }
            return coordinate(ProjectSync(git, user, request.repo), request)
        except (Offline, ValueError, OSError):
            if request.action == "compute_permission" and not request.enabled:
                return {"compute_enabled": False, "state": "offline"}
            raise
        finally:
            if git is not None:
                git.close()
