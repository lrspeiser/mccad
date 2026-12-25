"""Two isolated clients, one conditional object store, no real account or network."""

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from starlette.testclient import TestClient

from mccad.chat_tools import Plate, plate_source
from mccad.design_workflow import (
    AttachmentName,
    WorkflowNotes,
    WorkflowProject,
    upload_attachment,
    workflow_read,
    workflow_save_notes,
)
from mccad.revisions import Write, commit
from mccad.sharing import crypto, github, link, network, service, snapshot

project = "fixture"
repo = "alice/outpace-0123456789abcdef"


class Store:
    number = 483
    owner = 1
    uid = 1
    online = True

    def __init__(self):
        self.files = {}
        self.users = {1: "alice", 2: "bob"}
        self.comments = []
        self.boxes = {}
        self.lock = threading.Lock()

    def close(self):
        pass

    def identity(self):
        if not self.online:
            raise github.Offline("offline")
        return {"login": self.users[self.uid], "id": self.uid}

    def check(self):
        assert self.repo == repo

    def create(self, name):
        return repo

    def mailboxes(self):
        return list(self.boxes.values())

    def put_mailbox(self, key, body):
        key = key or len(self.boxes) + 1
        self.boxes[key] = {"id": key, "body": body, "user": {"id": self.uid}}
        return key

    def members(self):
        return self.users.copy()

    def requests(self):
        return self.comments

    def enroll(self, data):
        self.comments.append((self.uid, data))

    def remove(self, name, uid):
        assert self.users[uid] == name
        del self.users[uid]

    def read(self, file):
        data = self.files.get(file)
        return (json.loads(data), crypto.sha(data)) if data else (None, None)

    def write(self, file, data, old=None):
        with self.lock:
            existing = self.files.get(file)
            if (crypto.sha(existing) if existing else None) != old:
                raise github.Changed("race")
            self.files[file] = data
            return crypto.sha(data)

    def download(self, digest):
        return self.files["objects/" + digest]


def edit(width):
    base = snapshot.current(project, "main", True)[0]
    plate = Plate(width_mm=width, depth_mm=45, thickness_mm=8, hole_mm=6)
    return commit(
        Write(project=project, key=f"width-{width}", base=base, source=plate_source(plate))
    )["revision"]


@pytest.fixture
def pair(tmp_path, monkeypatch):
    store = Store()
    monkeypatch.setattr(service, "GitHub", lambda: store)
    monkeypatch.setattr(network, "GitHub", lambda: store)

    def switch(uid):
        store.uid = uid
        monkeypatch.setenv("MCCAD_OUT", str(tmp_path / str(uid)))

    switch(1)
    rev = edit(80)
    workflow_save_notes(
        WorkflowNotes(project=project, notes="Sensitive fixture note", expected_version=0)
    )
    upload_attachment(
        AttachmentName(project=project, filename="dimensions.md"), b"Sensitive file text"
    )
    call("create", project=project, revision=rev, include_attachments=True)
    switch(2)
    request = call("join")
    assert request["state"] == "pending"
    assert call("join") == request and len(store.comments) == 1
    with pytest.raises(ValueError, match="approve"):
        call("sync")
    with pytest.raises(ValueError, match="original"):
        call("approve", device=request["device"])
    switch(1)
    assert call("status")["requests"][0]["device"] == request["device"]
    assert call("approve", device=request["device"])["state"] == "approved"
    switch(2)
    return store, switch, rev


def call(action, **kwargs):
    return service.project_share(
        service.SharingRequest(
            action=action,
            repo=None if action in ("create", "list") else repo,
            confirm=True,
            **kwargs,
        )
    )


def test_encrypted_sync_conflict_and_rejoin(pair):
    store, switch, rev = pair
    assert not any(
        any(x in data for x in [b"fixture", b"Sensitive", b"dimensions.md"])
        for data in store.files.values()
    )
    result = call("sync")
    assert result["revision"] == rev and result["transport"] == "github"
    state = workflow_read(WorkflowProject(project=project))
    assert state["notes"] == "Sensitive fixture note"
    assert state["attachments"][0]["filename"] == "dimensions.md"
    call("automatic", enabled=True)
    assert call("list")["projects"][0]["auto_sync"]
    store.online = False
    local = edit(92)
    assert call("sync")["state"] == "offline"
    call("automatic", enabled=False)
    assert not call("list")["projects"][0]["auto_sync"]
    store.online = True
    switch(1)
    remote = edit(89)
    assert call("sync")["state"] == "published"
    switch(2)
    branch = call("sync")
    assert branch["state"] == "conflict"
    assert snapshot.current(project, "main", True)[0] == local
    assert snapshot.current(project, branch["branch"], True)[0] == remote
    with pytest.raises(github.Changed):
        call("resolve", choice="remote", revision=remote)
    old = snapshot.current(project, "main", True)[1]
    assert call("resolve", choice="remote", revision=local)["revision"] == remote
    assert snapshot.current(project, "outgoing-" + old[:16], True)[0] == local
    assert call("disconnect")["state"] == "disconnected"
    assert not call("list")["projects"]
    assert call("join")["revision"] == remote
    assert call("sync")["state"] == "current"


def test_local_choice_keeps_other_mac_copy(pair):
    _store, switch, _ = pair
    call("sync")
    local = edit(105)
    switch(1)
    other = edit(86)
    call("sync")
    switch(2)
    assert call("sync")["state"] == "conflict"
    assert call("resolve", choice="local", revision=local)["state"] == "published"
    switch(1)
    assert call("sync")["state"] == "conflict"
    assert snapshot.current(project, "main", True)[0] == other
    assert call("resolve", choice="remote", revision=other)["revision"] == local


def test_failed_direct_never_reports_github_as_wireguard(pair):
    store, _, _ = pair
    with pytest.raises(ValueError, match="WireGuard"):
        call("sync", transport="wireguard")
    index = store.read("outpace.json")[0]
    target = "objects/" + index["body"]["digest"]
    encrypted = store.files[target]
    store.files[target] = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    with pytest.raises(ValueError, match="hash"):
        call("sync")
    assert snapshot.current(project, "main", True) == (None, None)
    store.files[target] = encrypted
    index["body"]["sequence"] += 1
    store.files["outpace.json"] = crypto.encode(index)
    with pytest.raises(ValueError, match="signature"):
        call("sync")


def test_acl_rotation_and_stale_write(pair):
    store, switch, _ = pair
    call("sync")
    stale = service.ProjectSync(store, store.identity(), repo)
    old = store.read("outpace.json")[0]["body"]
    switch(1)
    call("revoke", username="bob", github_id=2)
    new = store.read("outpace.json")[0]["body"]
    assert len(new["envelope"]["keys"]) == 1 and new["digest"] != old["digest"]
    with pytest.raises(ValueError, match="approval"):
        crypto.unwrap(
            new["envelope"], stale.fp, stale.secret, {"repo": store.number, "digest": new["digest"]}
        )
    with pytest.raises(github.Changed):
        store.write("outpace.json", b"{}", stale.etag)


def test_invite_identity_and_visibility(monkeypatch):
    calls = []

    def handle(request):
        path = request.url.path
        calls.append((request.method, path))
        if path == "/users/bob":
            return httpx.Response(200, json={"id": 2, "login": "bob", "type": "User"})
        if path.endswith("/collaborators/bob"):
            assert json.loads(request.content) == {"permission": "push"}
            return httpx.Response(201, json={"invitee": {"id": 2}})
        if path == "/user/repository_invitations":
            return httpx.Response(
                200,
                json=[
                    {
                        "repository": {
                            "full_name": repo,
                            "description": github.MARKER,
                            "private": True,
                        },
                        "id": 77,
                        "inviter": {"login": "alice"},
                    }
                ],
            )
        if path.endswith("/77"):
            return httpx.Response(204)
        return httpx.Response(200, json={"private": False})

    monkeypatch.setattr(github, "credential", lambda: "test-only")
    git = github.GitHub()
    git.close()
    git.http = httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handle)
    )
    git.repo = repo
    git.owner = 1
    with pytest.raises(ValueError, match="private"):
        git.check()
    with pytest.raises(ValueError, match="profile"):
        git.invite("bob", 7)
    with pytest.raises(ValueError, match="No matching"):
        git.accept(99)
    assert all(method == "GET" for method, path in calls)
    assert git.invite("bob", 2)["state"] == "invited"
    git.accept(77)
    assert calls[-1] == ("PATCH", "/user/repository_invitations/77")
    git.close()


def test_http_sharing_requires_auth_and_explicit_scope(tmp_path, monkeypatch):
    from mccad.http import app

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "local")
    url = "/v2/projects/share"
    with TestClient(app) as client:
        assert client.post(url, json={"action": "list"}).status_code == 401
        sdk = "/v2/projects/grotto"
        assert client.post(sdk, json={"action": "account"}).status_code == 401
        client.headers["Authorization"] = "Bearer local"
        assert client.post(sdk, json={"action": "account"}).json() == {"state": "signed_out"}
        assert client.post(sdk, json={"action": "sign_in"}).status_code == 422
        assert (
            client.post(
                sdk, json={"action": "compute_permission", "enabled": True, "repo": repo}
            ).status_code
            == 422
        )
        assert (
            client.post(
                sdk,
                json={
                    "action": "compute_start",
                    "recipe": {"kind": "shell"},
                    "confirm": True,
                    "repo": repo,
                },
            ).status_code
            == 422
        )
        assert client.post(url, json={"action": "list"}).json() == {"projects": []}
        assert client.post(url, json={"action": "join", "repo": repo}).status_code == 422
        monkeypatch.setenv("MCCAD_PROJECTS", '{"one":"local"}')
        assert client.post(url, json={"action": "list"}).status_code == 422


def test_grotto_link_multiblock(tmp_path):
    try:
        link.binary()
    except ValueError:
        pytest.skip("Install Grotto for a live WireGuard test")
    board = Store()
    a, sa, _ = crypto.identity(tmp_path, board.number, 1)
    b, sb, _ = crypto.identity(tmp_path, board.number, 2)
    roster = {crypto.fingerprint(d): d for d in (a, b)}
    data = os.urandom(link.BLOCK + 137)
    key = os.urandom(32)
    scope = {"digest": crypto.sha(data), "repo": board.number}
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(
            link.offer,
            board,
            scope,
            key,
            crypto.fingerprint(a),
            sa,
            roster,
            data,
            seconds=28,
            local=True,
        )
        for _ in range(100):
            if board.read(link.OFFER)[0] or result.done():
                break
            time.sleep(0.1)
        received, info = link.receive(
            board, scope, key, crypto.fingerprint(b), sb, roster, local=True
        )
        assert received == data and info["transport"] == "grotto-wireguard"
        assert result.result()["state"] == "delivered"


def test_remove_one_mac_keeps_github_membership(pair):
    store, switch, _ = pair
    call("sync")
    mac = call("status")["device"]
    switch(1)
    with pytest.raises(ValueError, match="non-owner"):
        call("revoke_device", device=call("status")["device"])
    assert call("revoke_device", device=mac)["state"] == "revoked"
    assert 2 in store.users and not call("status")["requests"]
    switch(2)
    assert not call("status")["approved"]
    with pytest.raises(ValueError, match="approve"):
        call("sync")


def test_scope_and_private_attachments(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    store = Store()
    monkeypatch.setattr(service, "GitHub", lambda: store)
    monkeypatch.setattr(network, "GitHub", lambda: store)
    revision = edit(70)
    upload_attachment(AttachmentName(project=project, filename="personal.md"), b"Private document")
    packed, _, _ = snapshot.export(project, "main", False)
    notes, _, files, include = snapshot.unpack(packed)
    assert notes.project == project and files == [] and not include
    call("create", project=project, revision=revision)
    upload_attachment(AttachmentName(project=project, filename="new.md"), b"Private too")
    assert call("sync")["state"] == "current"
    edit(73)
    assert call("join")["state"] == "linked"
    assert call("status")["local_changes"]
    with pytest.raises(ValueError, match="scope"):
        call("sync", include_attachments=True)


def test_render_failure_retries_without_second_download(pair, monkeypatch):
    store, _, revision = pair
    from mccad import packages

    def interrupted(_):
        raise RuntimeError("component unavailable")

    monkeypatch.setattr(packages, "materialize", interrupted)
    first = call("sync", render=True)
    assert first["state"] == "received" and first["render_error"] == "component unavailable"
    monkeypatch.setattr(store, "download", lambda digest: pytest.fail("second download"))
    monkeypatch.setattr(
        packages,
        "materialize",
        lambda req: (
            {"run": "retried"} if req.revision == revision else pytest.fail("wrong version")
        ),
    )
    assert call("sync", render=True)["run"] == "retried"
    assert "run" not in call("sync", render=True)


def g(action, **kwargs):
    return network.grotto_project(
        network.GrottoRequest(action=action, repo=repo, confirm=True, **kwargs)
    )


def test_grotto_presence_opt_in_and_revoke(pair):
    store, switch, _ = pair
    call("sync")
    assert not g("pulse")["compute_enabled"]
    with pytest.raises(ValueError, match="Enable compute"):
        g("compute_start", recipe={"kind": "carrier.v1"})
    with pytest.raises(ValueError, match="Confirm"):
        network.GrottoRequest(action="compute_permission", repo=repo, enabled=True)
    assert "editing" not in store.boxes[1]["body"]
    switch(1)
    seen = g("pulse")
    assert {p["login"] for p in seen["people"]} == {"alice", "bob"}
    assert not any(p["compute"] for p in seen["people"])
    g("compute_permission", enabled=True)
    with pytest.raises(ValueError, match="second approved"):
        g("compute_start", recipe={"kind": "carrier.v1"})
    switch(2)
    edit(88)
    assert g("pulse")["people"][0]["activity"] == "editing"
    store.boxes[1]["body"] = store.boxes[1]["body"][:-20] + "ab"
    switch(1)
    assert [p["login"] for p in g("presence")["people"]] == ["alice"]
    store.online = False
    assert not g("compute_permission", enabled=False)["compute_enabled"]
    store.online = True
    assert not g("pulse")["compute_enabled"]


def test_grotto_two_workers(pair):
    from mccad.study import Study, screen

    store, switch, _ = pair
    call("sync")
    g("compute_permission", enabled=True)
    switch(1)
    g("compute_permission", enabled=True)
    start = g("compute_start", recipe={"kind": "carrier.v1"})["job"]
    assert start["state"] == "waiting" and start["completed"] == 1
    switch(2)
    g("pulse")
    switch(1)
    job = g("compute_status")["job"]
    assert job["state"] == "completed" and job["devices"] == 2
    assert job["selected"] == screen(Study())[0]["selected"]
    assert g("compute_cancel")["job"]["state"] == "idle"
    assert len(store.boxes) == 2
    start = g(
        "compute_start",
        recipe={
            "kind": "sketch_mass.v1",
            "sweep": {"feature": "outline", "dimension": "width", "values_mm": [80, 90, 100, 110]},
        },
    )["job"]
    switch(2)
    g("pulse")
    switch(1)
    job = g("compute_status")["job"]
    assert job["state"] == "completed" and job["evaluated"] == 4, job
    assert job["lightest"]["mm"] == 80 and job["rows"][-1]["mass_g"] > job["lightest"]["mass_g"]
    assert not g("compute_permission", enabled=False)["compute_enabled"]


def test_failed_registration_stays_disabled_and_signout_revokes(pair, monkeypatch):
    store, switch, _ = pair
    call("sync")
    with monkeypatch.context() as m:

        def interrupted(*args):
            raise github.Offline("connection lost")

        m.setattr(store, "put_mailbox", interrupted)
        with pytest.raises(github.Offline):
            g("compute_permission", enabled=True)
    assert not g("pulse")["compute_enabled"]
    g("compute_permission", enabled=True)
    assert (
        network.grotto_project(network.GrottoRequest(action="sign_out", confirm=True))["state"]
        == "signed_out"
    )
    assert not call("list")["projects"][0]["compute_device"]
    switch(1)
    edit(92)
    call("sync")
    assert g("pulse")["people"][0]["last_edit"]


def test_two_accounts_keep_chat_and_plan_local(pair):
    from pathlib import Path

    _, switch, rev = pair
    for uid, quality in [(1, "economy"), (2, "includedMax")]:
        switch(uid)
        local = Path(os.environ["MCCAD_OUT"]) / "desktop" / "traces"
        local.mkdir(parents=True, exist_ok=True)
        (local / "personal.jsonl").write_text(
            json.dumps({"quality": quality, "summary": "private account meter"})
        )
    assert call("sync")["revision"] == rev
    later = edit(90)
    call("sync")
    switch(1)
    assert call("sync")["revision"] == later
    for uid, quality in [(1, "economy"), (2, "includedMax")]:
        switch(uid)
        local = Path(os.environ["MCCAD_OUT"]) / "desktop" / "traces" / "personal.jsonl"
        assert json.loads(local.read_text())["quality"] == quality
        pack, head, _ = snapshot.export(project, "main", True)
        assert head == later and set(json.loads(pack)) == {
            "version",
            "cad",
            "branch",
            "notes",
            "files",
            "include",
        }
        assert b"private account meter" not in pack
