"""Private team credentials and review state are isolated by project."""

import asyncio
import sqlite3

import pytest
from httpx import ASGITransport, AsyncClient

from examples.project_transfer import fixture
from mccad.http import app
from mccad.team import administrative_actor, database


def headers(credential):
    return {"Authorization": "Bearer " + credential}


async def invite(client, admin, name, role):
    response = await client.post(
        "/v2/team/access",
        headers=headers(admin),
        json={"change": {"action": "invite", "member": name, "role": role}},
    )
    assert response.status_code == 200, response.json()
    return response.json()["invitation"]


async def post(client, token, route, value):
    return await client.post(route, headers=headers(token), json=value)


@pytest.fixture
def team(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TEAM", "1")
    monkeypatch.setenv("MCCAD_TOKEN", "old-local-token")
    owner = administrative_actor(tmp_path, "fixture", "admin", 600)["token"]
    unrelated = administrative_actor(tmp_path, "other-project", "admin", 600)["token"]
    return tmp_path, owner, unrelated


def test_team_members_and_signed_project_access(team):
    root, owner, unrelated = team

    async def exercise():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            legacy = await post(client, "old-local-token", "/v2/team/session", {})
            assert legacy.status_code == 401
            ticket = await invite(client, owner, "viewer", "viewer")
            assert (await post(client, ticket, "/v2/team/session", {})).status_code == 401
            members = await post(client, owner, "/v2/team/members", {})
            assert members.json()["members"][-1]["state"] == "invited"
            a, b = await asyncio.gather(
                *(post(client, ticket, "/v2/team/invitations/redeem", {}) for _ in range(2))
            )
            assert sorted([a.status_code, b.status_code]) == [200, 401]
            viewer = next(r.json()["token"] for r in (a, b) if r.status_code == 200)
            discovery = await post(client, viewer, "/v2/workspace/capabilities", {})
            assert discovery.status_code == 200
            assert discovery.json()["project"] == "fixture"
            assert "requirements_read" in discovery.json()["tools"]
            assert "requirements_update" not in discovery.json()["tools"]
            assert "thermal_result" in discovery.json()["tools"]
            assert "thermal_case_plan" not in discovery.json()["tools"]
            assert "thermal_run" not in discovery.json()["tools"]
            denied = await post(
                client, unrelated, "/v2/projects/create", {"project": "fixture", "key": "start"}
            )
            assert denied.status_code == 403
            blank = await post(
                client, owner, "/v2/projects/create", {"project": "fixture", "key": "start"}
            )
            assert blank.status_code == 200 and blank.json()["geometry"] == "empty"
            created = await post(
                client,
                owner,
                "/v2/changes/preview",
                {
                    "project": "fixture",
                    "key": "initial",
                    "base": blank.json()["revision"],
                    "source": fixture(),
                },
            )
            assert created.status_code == 200, created.json()
            draft = created.json()
            denied = await post(
                client,
                viewer,
                "/v2/changes/commit",
                {
                    "project": "fixture",
                    "preview": draft["handle"],
                    "revision": draft["revision"],
                },
            )
            assert denied.status_code == 403
            approved = await post(
                client,
                owner,
                "/v2/changes/commit",
                {
                    "project": "fixture",
                    "preview": draft["handle"],
                    "revision": draft["revision"],
                },
            )
            assert approved.status_code == 200, approved.json()
            pinned = {"project": "fixture", "revision": draft["revision"]}
            opened = await post(client, viewer, "/v2/projects/open", pinned)
            assert opened.json()["revision"] == draft["revision"]
            assert (await post(client, unrelated, "/v2/projects/open", pinned)).status_code == 403
            archive = (await post(client, viewer, "/v2/projects/bundle", pinned)).json()
            file = {"handle": archive["handle"], "name": "project.mccad", "limit": 32}
            assert (await post(client, viewer, "/v2/artifact", file)).status_code == 200
            assert (await post(client, unrelated, "/v2/artifact", file)).status_code == 404
            assert (await post(client, viewer, "/v2/team/audit", {})).status_code == 403
            invalid_reviewer = await invite(client, owner, "reviewer", "approver")
            approver = (
                await post(client, invalid_reviewer, "/v2/team/invitations/redeem", {})
            ).json()["token"]
            impostor = await post(
                client,
                approver,
                "/v2/release/authorize",
                {
                    "preflight": archive["handle"],
                    "reviewer": "someone_else",
                    "signature": "0" * 128,
                },
            )
            assert impostor.status_code == 403

            review = {
                "review": {
                    "action": "add",
                    "revision": draft["revision"],
                    "anchor": {"kind": "occurrence", "id": "front"},
                    "body": "Review the front holes.",
                }
            }
            assert (await post(client, viewer, "/v2/team/review", review)).status_code == 403
            comment = await post(client, approver, "/v2/team/review", review)
            assert comment.status_code == 200, comment.json()
            key = comment.json()["id"]
            assert (
                await post(
                    client,
                    unrelated,
                    "/v2/team/review",
                    {
                        "review": {"action": "resolve", "comment": key},
                    },
                )
            ).status_code == 404
            page = await post(
                client,
                viewer,
                "/v2/team/review",
                {
                    "review": {"action": "list", "revision": draft["revision"]},
                },
            )
            assert page.json()["comments"][0]["anchor_id"] == "front"
            resolved = await post(
                client,
                owner,
                "/v2/team/review",
                {
                    "review": {"action": "resolve", "comment": key},
                },
            )
            assert resolved.json()["resolved_by"] == "admin"

            revoked = await post(
                client,
                owner,
                "/v2/team/access",
                {
                    "change": {"action": "revoke", "member": "viewer"},
                },
            )
            assert revoked.json()["state"] == "revoked"
            assert (await post(client, viewer, "/v2/artifact", file)).status_code == 401
            audit = await post(client, owner, "/v2/team/audit", {"limit": 100})
            events = audit.json()["events"]
            assert {
                "member.invite",
                "member.join",
                "member.revoke",
                "review.add",
                "review.resolve",
            } <= {event["action"] for event in events}
            assert any(event["details"].get("run") == archive["run"] for event in events)
            for value in (owner, unrelated, ticket, viewer, approver, archive["handle"]):
                assert value not in audit.text

    asyncio.run(exercise())
    with sqlite3.connect(database(root)) as db:
        assert owner not in str(db.execute("SELECT * FROM grants").fetchall())


def test_team_expired_invitation_and_access_are_inactive(team, monkeypatch):
    _, owner, _ = team

    async def exercise():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ticket = await invite(client, owner, "viewer", "viewer")
            from mccad import team as team_state

            original = team_state.now()
            monkeypatch.setattr(team_state, "now", lambda: original + 3601)
            assert (
                await post(client, ticket, "/v2/team/invitations/redeem", {})
            ).status_code == 401
            assert (await post(client, owner, "/v2/team/session", {})).status_code == 401

    asyncio.run(exercise())


def test_team_release_binds_signature_to_active_approver(team):
    import json

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from examples.shop_release import machining, native_fixture, sheets
    from mccad.release import approval_message

    root, owner, _ = team
    workspace = root / ".team" / "projects" / "fixture"
    workspace.mkdir(parents=True)
    signer = Ed25519PrivateKey.generate()
    (workspace / "release-reviewers.json").write_text(
        json.dumps(
            {
                "reviewer": {
                    "public_key": signer.public_key().public_bytes_raw().hex(),
                    "projects": ["fixture"],
                    "profiles": ["mill_review"],
                },
            }
        )
    )

    async def exercise():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ticket = await invite(client, owner, "reviewer", "approver")
            approver = (await post(client, ticket, "/v2/team/invitations/redeem", {})).json()[
                "token"
            ]

            async def succeed(token, route, value):
                result = await post(client, token, route, value)
                assert result.status_code == 200, result.json()
                return result.json()

            draft = await succeed(
                owner,
                "/v2/changes/preview",
                {
                    "project": "fixture",
                    "key": "make",
                    "source": native_fixture(6),
                },
            )
            await succeed(
                owner,
                "/v2/changes/commit",
                {
                    "project": "fixture",
                    "preview": draft["handle"],
                    "revision": draft["revision"],
                },
            )
            source = {"kind": "native", "project": "fixture", "revision": draft["revision"]}
            drawings = await succeed(
                owner, "/v2/drawings/generate", {"source": source, "sheets": sheets()}
            )
            bom = await succeed(
                owner, "/v2/bom/generate", {"source": source, "assignments": machining()}
            )
            packet = await succeed(
                owner,
                "/v2/release/packet",
                {
                    "source": source,
                    "profile": "mill_review",
                    "drawings": drawings["handle"],
                    "bom": bom["handle"],
                },
            )
            preflight = await succeed(
                approver, "/v2/release/preflight", {"handle": packet["handle"]}
            )
            assert preflight["eligible"]
            exceptions = [
                row | {"note": "Check stock and quote evidence before ordering."}
                for row in preflight["challenge"]["required_exceptions"]
            ]
            decision = {
                "preflight": preflight["handle"],
                "reviewer": "reviewer",
                "exceptions": exceptions,
                "signature": signer.sign(
                    approval_message(preflight["challenge"], "reviewer", exceptions)
                ).hex(),
            }
            assert (await post(client, owner, "/v2/release/authorize", decision)).status_code == 403
            approved = await succeed(approver, "/v2/release/authorize", decision)
            released = await succeed(
                approver, "/v2/release/publish", {"handle": approved["handle"]}
            )
            assert released["shop_release"]["reviewer"] == "reviewer"
            assert released["revision"] == draft["revision"]
            report = await succeed(owner, "/v2/team/audit", {})
            routes = {
                entry["details"].get("route")
                for entry in report["events"]
                if entry["actor"] == "reviewer" and entry["action"] == "request.ok"
            }
            assert {"/v2/release/authorize", "/v2/release/publish"} <= routes

    asyncio.run(exercise())


def test_private_tls_and_team_hook_inventory(team):
    import csv
    from pathlib import Path

    from mccad.team_transport import TOOLS

    with Path("contracts/mcp-roadmap.csv").open(newline="") as source:
        inventory = {row["tool"]: row["status"] for row in csv.DictReader(source)}
    team_tools = {tool for role in TOOLS.values() for tool in role} | {"team_checkout"}
    assert {tool for tool in team_tools if inventory[tool] == "team_only"} == {
        tool for tool, state in inventory.items() if state == "team_only"
    }
    _, owner, _ = team

    async def exercise():
        transport = ASGITransport(app=app, client=("192.0.2.1", 21000))
        async with AsyncClient(transport=transport, base_url="http://test") as insecure:
            response = await post(insecure, owner, "/v2/team/session", {})
            assert response.status_code == 403
        async with AsyncClient(transport=transport, base_url="https://test") as secure:
            response = await post(secure, owner, "/v2/team/session", {})
            assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"

    asyncio.run(exercise())


def test_team_comments_follow_history_without_rewriting(team):
    _, owner, _ = team

    async def run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

            async def save_revision(key, source, parent=None):
                response = await post(
                    client,
                    owner,
                    "/v2/changes/preview",
                    {"project": "fixture", "key": key, "source": source, "base": parent},
                )
                data = response.json()
                result = await post(
                    client,
                    owner,
                    "/v2/changes/commit",
                    {"project": "fixture", "revision": data["revision"], "preview": data["handle"]},
                )
                assert result.status_code == 200, result.text
                return data["revision"]

            original = await save_revision("init", fixture())
            for kind, name in [("feature", "pilot"), ("feature", "slot"), ("occurrence", "rear")]:
                comment = {
                    "action": "add",
                    "revision": original,
                    "body": "Review " + name,
                    "anchor": {"kind": kind, "id": name},
                }
                result = await post(client, owner, "/v2/team/review", {"review": comment})
                assert result.status_code == 200, result.text
            revised = fixture()
            revised["graph"]["features"]["pilot"]["radius"] = 3.5
            revised["graph"]["occurrences"].pop("rear")
            accepted = await save_revision("revise", revised, original)
            query = {"action": "list", "revision": accepted}
            direct = await post(client, owner, "/v2/team/review", {"review": query})
            assert direct.json()["comments"] == []
            rows = (
                await post(
                    client,
                    owner,
                    "/v2/team/review",
                    {"review": query | {"include_ancestors": True}},
                )
            ).json()["comments"]
            assert [r["anchor_status"] for r in rows] == ["changed", "unchanged", "missing"]
            assert all(r["revision"] == original for r in rows)

    asyncio.run(run())
