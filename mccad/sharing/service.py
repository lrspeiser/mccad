"""Device approvals and compare-and-swap synchronization of a single Outpace branch."""

import fcntl
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

import httpx
from pydantic import Field, model_validator

from ..api import outputs
from ..revisions import Branch, Project, Sha
from ..validation import Strict
from . import crypto as c
from . import link, snapshot
from .github import LOGIN, REPOSITORY, Changed, GitHub, Offline

INDEX = "outpace.json"


class SharingRequest(Strict):
    action: Literal[
        "list",
        "identity",
        "lookup",
        "create",
        "invite",
        "inbox",
        "join",
        "status",
        "approve",
        "revoke",
        "revoke_device",
        "sync",
        "offer",
        "resolve",
        "automatic",
        "disconnect",
    ]
    project: Project | None = None
    branch: Branch = "main"
    repo: str | None = Field(default=None, pattern=f"^{REPOSITORY}$")
    username: str | None = Field(default=None, pattern=f"^{LOGIN}$")
    github_id: int | None = Field(default=None, gt=0)
    invitation: int | None = Field(default=None, gt=0)
    device: Sha | None = None
    revision: Sha | None = None
    enabled: bool | None = None
    auto_sync: bool = False
    include_attachments: bool = False
    confirm: bool = False
    transport: Literal["auto", "github", "wireguard"] = "auto"
    seconds: int = Field(default=90, ge=15, le=240)
    choice: Literal["local", "remote"] | None = None
    render: bool = False

    @model_validator(mode="after")
    def validate_scope(self):
        if (
            self.action
            in (
                "create",
                "invite",
                "join",
                "approve",
                "revoke",
                "revoke_device",
                "sync",
                "offer",
                "resolve",
                "automatic",
                "disconnect",
            )
            and not self.confirm
        ):
            raise ValueError("Confirm this project sharing action after reviewing its scope")
        if self.action in ("lookup", "invite", "revoke") and not self.username:
            raise ValueError("Choose a GitHub username")
        if self.action in ("invite", "revoke") and not self.github_id:
            raise ValueError("Look up and confirm the numeric GitHub account ID")
        if self.action not in ("join", "create") and self.auto_sync:
            raise ValueError("Set automatic sync when joining or creating a project")
        if self.action != "create" and self.include_attachments:
            raise ValueError("Only the owner can set document scope when creating the share")
        if self.action == "create" and (not self.project or not self.revision):
            raise ValueError("Choose a saved native project and its current revision")
        if self.action not in ("list", "identity", "lookup", "inbox", "create") and not self.repo:
            raise ValueError("Choose a shared project repository")
        if self.action == "automatic" and self.enabled is None:
            raise ValueError("Choose whether to sync automatically")
        if self.action in ("approve", "revoke_device") and not self.device:
            raise ValueError("Confirm the entire device fingerprint")
        if self.action == "resolve" and not (self.choice and self.revision):
            raise ValueError(
                "Review both versions, choose local or remote and pin the local revision"
            )
        return self


def workspace():
    folder = outputs() / "sharing"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink():
        raise ValueError("Choose a local sharing directory")
    return folder


def bindings():
    return [
        json.loads(p.read_bytes()) for p in sorted(workspace().glob("*.json")) if not p.is_symlink()
    ]


def listed():
    return {
        "projects": [
            {
                k: v
                for k, v in b.items()
                if k
                in (
                    "repo",
                    "project",
                    "branch",
                    "revision",
                    "state",
                    "include",
                    "updated",
                    "auto_sync",
                    "last_sync",
                    "compute_device",
                    "conflict",
                    "transport",
                    "device",
                    "owner_device",
                )
            }
            for b in bindings()
        ]
    }


def hidden(project, branch):
    file = outputs() / "desktop/file-trash.json"
    return file.exists() and any(
        i["id"] == f"design/{project}/{branch}" for i in json.loads(file.read_bytes())["entries"]
    )


def device_ok(d, number, uid):
    try:
        return (
            set(d) == {"repo", "uid", "box", "sign"}
            and d["uid"] == uid
            and d["repo"] == number
            and len(c.raw(d["box"])) == len(c.raw(d["sign"])) == 32
        )
    except (KeyError, TypeError, ValueError):
        return False


class ProjectSync:
    def __init__(self, git, user, repo):
        self.git = git
        self.uid = user["id"]
        git.repo = repo
        git.check()
        self.path = workspace() / (c.sha(repo.lower().encode()) + ".json")
        self.local = json.loads(self.path.read_bytes()) if self.path.exists() else {}
        if self.local and (self.local["number"] != git.number or self.local["uid"] != self.uid):
            raise ValueError("The repository or signed-in GitHub account has changed")
        self.device, self.signer, self.secret = c.identity(workspace(), git.number, self.uid)
        self.fp = c.fingerprint(self.device)
        self.members = git.members()
        if self.uid not in self.members:
            raise ValueError("This GitHub account does not have project access")
        self.index, self.etag = git.read(INDEX)

    def save(self, **values):
        self.local.update(
            repo=self.git.repo,
            number=self.git.number,
            uid=self.uid,
            device=self.fp,
            updated=int(time.time()),
            **values,
        )
        c.save(self.path, self.local)

    def signed_team(self, devices, epoch):
        return c.signed(
            {"repo": self.git.number, "root": self.fp, "devices": devices, "epoch": epoch},
            self.signer,
        )

    def verify(self):
        if not self.index:
            raise ValueError("This repository has no published project")
        header = self.index["body"]
        team = header["team"]["body"]
        root = team["root"]
        devices = team["devices"]
        if len(devices) > 64 or any(
            not device_ok(d, self.git.number, d["uid"]) or c.fingerprint(d) != fp
            for fp, d in devices.items()
        ):
            raise ValueError("Invalid project devices")
        if (
            team["repo"] != self.git.number
            or devices[root]["uid"] != self.git.owner
            or self.local.get("owner_device", root) != root
        ):
            raise ValueError("Project owner or device identity changed")
        c.verify(header["team"], devices[root])
        c.verify(self.index, devices[header["author"]])
        if set(header["envelope"]["keys"]) != set(devices):
            raise ValueError("Invalid recipient list")
        if team["epoch"] < self.local.get("epoch", 0) or header["sequence"] < self.local.get(
            "sequence", 0
        ):
            raise Changed("GitHub returned an older snapshot. Local history retained.")
        if self.local.get("epoch") == team["epoch"] and self.local.get(
            "team_digest", c.sha(c.encode(team))
        ) != c.sha(c.encode(team)):
            raise Changed("The approved device list changed unexpectedly")
        if self.local.get("sequence") == header["sequence"] and self.local.get("etag") != self.etag:
            raise Changed("Conflicting GitHub indexes. Check the repository history.")
        self.team = team
        self.devices = devices
        self.header = header
        self.root = root
        self.scope = {"repo": self.git.number, "digest": header["digest"]}
        if self.local.get("project") and hidden(self.local["project"], self.local["branch"]):
            raise ValueError("Restore this project from Outpace Trash before syncing")

    def key(self):
        return c.unwrap(self.header["envelope"], self.fp, self.secret, self.scope)

    def owner(self):
        if (
            self.uid != self.git.owner
            or self.fp != self.root
            or self.local.get("owner_device") != self.root
        ):
            raise ValueError("Use the original project owner's Mac to manage access")

    def requests(self):
        result = {}
        for uid, payload in self.git.requests():
            if uid not in self.members or not isinstance(payload, dict):
                continue
            try:
                device = payload["body"]
                if not device_ok(device, self.git.number, uid):
                    continue
                c.verify(payload, device)
                fp = c.fingerprint(device)
                if fp not in self.devices and fp not in self.local.get("denied", []):
                    result[fp] = device
            except (ValueError, TypeError, KeyError):
                continue
        return result

    def summary(self):
        owner = self.root == self.fp
        result = {
            "repo": self.git.repo,
            "device": self.fp,
            "owner_device": self.root,
            "administrator": owner,
            "members": [{"login": login, "id": uid} for uid, login in self.members.items()],
            "auto_sync": self.local.get("auto_sync", False),
            "last_sync": self.local.get("last_sync"),
            "compute_enabled": self.local.get("compute_device") == self.fp,
            "include": self.local.get("include", False),
            "approved": self.fp in self.devices,
            "sequence": self.header["sequence"],
            "state": self.local.get("state", "unlinked"),
            "transport": self.local.get("transport"),
            "devices": [
                {
                    "device": fp,
                    "github_id": d["uid"],
                    "login": self.members.get(d["uid"], "removed"),
                }
                for fp, d in self.devices.items()
            ],
        }
        if owner:
            result["requests"] = [
                {"device": fp, "github_id": d["uid"], "login": self.members[d["uid"]]}
                for fp, d in self.requests().items()
            ]
        if self.local.get("project"):
            p, b = self.local["project"], self.local["branch"]
            rev, marker = snapshot.current(p, b, self.local["include"])
            result.update(
                project=p,
                branch=b,
                revision=rev,
                local_changes=marker != self.local["base"],
                remote_changes=self.header["marker"] != self.local["base"],
                conflict=self.local.get("conflict"),
            )
        return result

    def publish(self, plain, marker, revision, project, branch, include, team):
        devices = team["body"]["devices"]
        if any(d["uid"] not in self.members for d in devices.values()):
            raise ValueError("Remove revoked devices before publishing new versions")
        key = os.urandom(32)
        encrypted = c.encrypt(key, plain, ["outpace-v1", self.git.number])
        digest = c.sha(encrypted)
        scope = {"digest": digest, "repo": self.git.number}
        body = {
            "team": team,
            "sequence": (self.index["body"]["sequence"] + 1 if self.index else 1),
            "author": self.fp,
            "envelope": c.wrap(key, devices, scope),
            "digest": digest,
            "marker": marker,
        }
        self.git.write("objects/" + digest, encrypted)
        index = c.signed(body, self.signer)
        self.etag = self.git.write(INDEX, c.encode(index), self.etag)
        self.index = index
        self.cache(encrypted)
        self.save(
            last_sync=int(time.time()),
            last_edit=int(time.time())
            if self.local.get("base") != marker
            else self.local.get("last_edit"),
            pending_render=None,
            team_digest=c.sha(c.encode(team["body"])),
            owner_device=team["body"]["root"],
            project=project,
            branch=branch,
            revision=revision,
            include=include,
            base=marker,
            state="synced",
            epoch=team["body"]["epoch"],
            sequence=body["sequence"],
            etag=self.etag,
            transport="github",
            conflict=None,
        )
        return {
            "state": "published",
            "repo": self.git.repo,
            "revision": revision,
            "device": self.fp,
            "bytes": len(encrypted),
            "transport": "github",
            "sha256": digest,
        }

    def create(self, request, exported):
        if self.index or self.git.owner != self.uid:
            raise ValueError("Create a new private repository for this project")
        plain, revision, marker = exported
        team = self.signed_team({self.fp: self.device}, 1)
        self.local["auto_sync"] = request.auto_sync
        return self.publish(
            plain,
            marker,
            revision,
            request.project,
            request.branch,
            request.include_attachments,
            team,
        )

    def cache(self, data):
        from tempfile import NamedTemporaryFile

        with NamedTemporaryFile(dir=workspace(), delete=False) as file:
            file.write(data)
        Path(file.name).replace(self.path.with_suffix(".snapshot"))

    def fetch(self, transport):
        key = self.key()
        data = None
        details = {}
        if transport != "github":
            try:
                data, details = link.receive(
                    self.git, self.scope, key, self.fp, self.signer, self.devices
                )
            except (ValueError, OSError, httpx.HTTPError, KeyError, TypeError, Changed) as error:
                if transport == "wireguard":
                    raise ValueError(
                        "No verified WireGuard transfer. Start Offer on the other Mac and retry."
                    ) from error
                details["fallback"] = "No verified live Grotto Link"
        if data is None:
            data = self.git.download(self.scope["digest"])
            details.update(transport="github", bytes=len(data), sha256=self.scope["digest"])
        if c.sha(data) != self.scope["digest"]:
            raise ValueError("Downloaded project hash does not match its signed index")
        plain = c.decrypt(key, data, ["outpace-v1", self.git.number])
        self.cache(data)
        return plain, details

    def change_team(self, request):
        self.owner()
        devices = self.devices.copy()
        if request.action == "approve":
            eligible = self.requests()
            if request.device not in eligible:
                raise ValueError("Request is missing, revoked or already approved")
            devices[request.device] = eligible[request.device]
        else:
            if request.action == "revoke_device":
                if request.device == self.root or request.device not in devices:
                    raise ValueError("Choose a currently approved non-owner device")
                revoked = {request.device}
            else:
                self.git.remove(request.username, request.github_id)
                revoked = {fp for fp, d in devices.items() if d["uid"] == request.github_id}
            self.save(denied=sorted(set(self.local.get("denied", [])) | revoked))
            for fp in revoked:
                del devices[fp]
        if len(devices) > 64:
            raise ValueError("A project supports up to 64 devices")
        self.members = self.git.members()
        # Re-encrypt the *published* version. An approval never publishes local drafts.
        plain, _ = self.fetch("github")
        notes, rows, _, include = snapshot.unpack(plain)
        old = dict(self.local)
        result = self.publish(
            plain,
            self.header["marker"],
            rows[-1]["revision"],
            notes.project,
            notes.branch,
            include,
            self.signed_team(devices, self.team["epoch"] + 1),
        )
        self.save(
            **{k: old.get(k) for k in ("revision", "base", "conflict", "state", "pending_render")}
        )
        result["state"] = "approved" if request.action == "approve" else "revoked"
        return result

    def synced(self, **kwargs):
        self.save(
            last_sync=int(time.time()),
            team_digest=c.sha(c.encode(self.team)),
            sequence=self.header["sequence"],
            epoch=self.team["epoch"],
            etag=self.etag,
            owner_device=self.root,
            base=self.header["marker"],
            state="synced",
            conflict=None,
            **kwargs,
        )

    def sync(self, req):
        if self.fp not in self.devices:
            raise ValueError("Ask the owner to approve this Mac's fingerprint first")
        if not self.local:
            raise ValueError("Join this project first")
        self.key()
        p = self.local.get("project")
        destination = None
        expected = None
        fork = None
        if p:
            b, include = self.local["branch"], self.local["include"]
            destination = p, b, include
            revision, expected = snapshot.current(*destination)
            if not revision:
                raise ValueError("Local project is missing. Rejoin explicitly to restore it.")
            local_changed = expected != self.local["base"]
            other_changed = self.local["base"] != self.header["marker"]
            if expected == self.header["marker"]:
                if self.local.get("etag") != self.etag:
                    self.fetch("github")
                self.synced(revision=revision)
                return {
                    "state": "current",
                    "project": p,
                    "branch": b,
                    "revision": revision,
                    "transport": "none",
                }
            if req.action == "resolve":
                conflict = self.local.get("conflict")
                if (
                    not conflict
                    or conflict["remote"] != self.header["marker"]
                    or revision != req.revision
                    or expected != conflict["local"]
                ):
                    raise Changed("Both versions must be reviewed again before resolving")
                if req.choice == "local":
                    # The incoming branch remains available in the local revision ledger.
                    other_changed = False
                else:
                    # Keep the outgoing branch intact too.
                    snapshot.preserve(p, b, revision, expected, include)
                    local_changed = False
            if local_changed and not other_changed:
                if req.transport == "wireguard":
                    raise ValueError(
                        "Publish the new master with Sync before offering a direct copy"
                    )
                if self.devices[self.fp].get("uid") != self.uid:
                    raise ValueError("A different GitHub account owns this device")
                plain, revision, marker = snapshot.export(*destination)
                if marker != expected:
                    raise Changed("Project changed while preparing the snapshot")
                return self.publish(plain, marker, revision, p, b, include, self.header["team"])
            if local_changed:
                fork = "incoming-" + self.header["marker"][:16]
                conflict = self.local.get("conflict") or {}
                if (
                    conflict.get("remote") == self.header["marker"]
                    and conflict.get("local") == expected
                ):
                    return {
                        "state": "conflict",
                        "project": p,
                        "branch": fork,
                        "revision": conflict["revision"],
                    }
        plain, details = self.fetch(req.transport)
        try:
            project, branch, rev, marker, include = snapshot.apply(
                plain,
                destination,
                None if fork else expected,
                fork=fork,
                expected_marker=self.header["marker"],
                allow_divergence=req.action == "resolve" and req.choice == "remote",
            )
        except snapshot.Diverged:
            if not p or fork:
                raise
            fork = "incoming-" + self.header["marker"][:16]
            project, branch, rev, marker, include = snapshot.apply(
                plain, destination, None, fork=fork, expected_marker=self.header["marker"]
            )
        if fork:
            self.save(
                state="conflict",
                pending_render=rev,
                conflict={"branch": branch, "revision": rev, "remote": marker, "local": expected},
            )
            state = "conflict"
        else:
            self.synced(
                project=project,
                branch=branch,
                revision=rev,
                include=include,
                transport=details["transport"],
                pending_render=rev,
            )
            state = "received"
        return {"state": state, "project": project, "branch": branch, "revision": rev, **details}

    def run(self, req):
        self.verify()
        if req.action == "join":
            if self.local.get("project") and self.fp in self.devices:
                return {"state": "linked", "repo": self.git.repo, "device": self.fp}
            if self.fp not in self.devices and self.fp not in self.requests():
                self.git.enroll(c.signed(self.device, self.signer))
            if not self.local:
                self.save(state="pending", owner_device=self.root, auto_sync=req.auto_sync)
            if self.fp not in self.devices:
                return {
                    "state": "pending",
                    "repo": self.git.repo,
                    "device": self.fp,
                    "owner_device": self.root,
                }
            return self.sync(req)
        if req.action == "status":
            return self.summary()
        if req.action == "automatic":
            if not self.local.get("project") or self.fp not in self.devices:
                raise ValueError("Sync this Mac before enabling automatic updates")
            self.save(auto_sync=req.enabled)
            return {"state": "automatic" if req.enabled else "manual"}
        if req.action == "invite":
            self.owner()
            return self.git.invite(req.username, req.github_id)
        if req.action in ("approve", "revoke", "revoke_device"):
            return self.change_team(req)
        if req.action == "offer":
            if any(d["uid"] not in self.members for d in self.devices.values()):
                raise Changed("Refresh project access before offering a transfer")
            if not self.local.get("project") or self.local["base"] != self.header["marker"]:
                raise Changed("Sync before starting a direct transfer")
            plain, _, marker = snapshot.export(
                self.local["project"], self.local["branch"], self.local["include"]
            )
            if marker != self.local["base"]:
                raise Changed("Sync local changes before starting a direct transfer")
            key = self.key()
            file = self.path.with_suffix(".snapshot")
            if not file.is_file() or c.sha(file.read_bytes()) != self.scope["digest"]:
                self.fetch("github")
            data = file.read_bytes()
            if c.decrypt(key, data, ["outpace-v1", self.git.number]) != plain:
                raise ValueError("Local project and remote snapshot differ")
            return link.offer(
                self.git,
                self.scope,
                key,
                self.fp,
                self.signer,
                self.devices,
                data,
                seconds=req.seconds,
                still_current=lambda: self.path.is_file() and self.git.read(INDEX)[1] == self.etag,
            )
        return self.sync(req)


def disconnect(repo):
    filename = c.sha(repo.lower().encode())
    folder = workspace()
    path = folder / (filename + ".json")
    if path.exists():
        path.unlink()
    path.with_suffix(".snapshot").unlink(missing_ok=True)
    return {"state": "disconnected", "repo": repo}


def execute(request, git):
    if request.action == "list":
        return listed()
    if request.action == "disconnect":
        return disconnect(request.repo)
    if request.action == "lookup":
        return git.resolve(request.username)
    if request.action == "inbox":
        return {"invitations": git.invitations()}
    user = git.identity()
    if request.action == "identity":
        return {"login": user["login"], "id": user["id"]}
    if request.action == "create":
        if request.repo:
            raise ValueError("Create always provisions a new private repository")
        if request.branch != "main":
            raise ValueError("Share the main design. Other branches can be merged before sharing.")
        if hidden(request.project, request.branch):
            raise ValueError("Restore the project before sharing")
        if any(
            b.get("project") == request.project and b.get("branch") == request.branch
            for b in bindings()
        ):
            raise ValueError("This project is already linked")
        exported = snapshot.export(request.project, request.branch, request.include_attachments)
        if exported[1] != request.revision:
            raise Changed("The active revision changed. Review it before sharing.")
        repo = git.create("outpace-" + secrets.token_hex(8))
        return ProjectSync(git, user, repo).create(request, exported)
    if request.action == "join" and request.invitation:
        git.repo = request.repo
        git.accept(request.invitation)
    return ProjectSync(git, user, request.repo).run(request)


def project_share(request: SharingRequest) -> dict[str, object]:
    """Share accepted native CAD and brief notes. List local bindings, look up a GitHub username, create a private project, invite by confirmed numeric ID, join and approve each Mac. Sync publishes pending local edits or receives newer CAD. Offer opens one short Grotto WireGuard session. Confirm all changes with the user. Never share credentials or chat logs."""
    if os.getenv("MCCAD_PROJECTS") or os.getenv("MCCAD_TEAM") == "1":
        raise ValueError("Project sharing requires a single local workspace")
    folder = workspace()
    if request.action == "list":
        return listed()
    lock = folder / (
        c.sha((request.repo or request.project or "accounts").lower().encode()) + ".lock"
    )
    if request.action == "offer":
        # A live offer reads only its pinned ciphertext. Keep normal edits and revocation available.
        lock = lock.with_suffix(".offer.lock")
    with (folder / ".workspace.lock").open("ab") as guard, lock.open("ab") as f:
        try:
            fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("A sharing action is already running for this project") from error
        if request.action == "disconnect":
            return disconnect(request.repo)
        if request.action == "automatic" and not request.enabled:
            path = lock.with_suffix(".json")
            if not path.is_file():
                raise ValueError("This project is not linked")
            c.save(path, {**json.loads(path.read_bytes()), "auto_sync": False})
            return {"state": "manual"}
        git = GitHub()
        try:
            result = execute(request, git)
        except Offline as error:
            if request.action != "sync":
                raise
            return {"state": "offline", "message": str(error), "repo": request.repo}
        except (sqlite3.Error, KeyError, TypeError, BadZipFile, IndexError) as error:
            raise ValueError(
                "Invalid shared project or device record. Check the project and retry."
            ) from error
        finally:
            git.close()
        if request.render and result.get("state") in ("current", "received", "conflict"):
            render_received(lock.with_suffix(".json"), result)
    return result


def render_received(path, result):
    """Retry a failed render without transferring the design or advancing the branch again."""
    from ..packages import materialize
    from ..revisions import Materialize

    record = json.loads(path.read_bytes())
    if result["state"] == "current" and record.get("pending_render") != result["revision"]:
        return
    if (
        result["state"] == "conflict"
        and record.get("pending_render") is None
        and (run := record.get("conflict", {}).get("run"))
        and (outputs() / "v2" / run / "manifest.json").is_file()
    ):
        result["run"] = run
        return
    try:
        view = materialize(
            Materialize(**{name: result[name] for name in ("project", "branch", "revision")})
        )
        result["run"] = view["run"]
    except (ValueError, RuntimeError, OSError) as error:
        result["render_error"] = str(error)
        return
    if result["state"] == "conflict":
        record["conflict"]["run"] = result["run"]
    record.pop("pending_render", None)
    c.save(path, record)
