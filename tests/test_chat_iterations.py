import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.change import Accept, accept
from mccad.chat_iterations import Candidate, read_candidate
from mccad.chat_tools import Context, turn_path
from mccad.packages import save
from mccad.revisions import Conflict


def source(x):
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "rail": {"op": "box", "origin": [0, 0, 0], "size": [10, 10, 10]},
                "stock": {"op": "box", "origin": [0, 0, 0], "size": [4, 4, 4]},
            },
            "parts": {
                "rail": {"body": "rail", "density_kg_m3": 2700},
                "carriage": {"body": "stock", "density_kg_m3": 2700},
            },
            "occurrences": {
                "rail": {"part": "rail", "origin": [0, 0, 0]},
                "carriage": {"part": "carriage", "origin": [x, 2, 2]},
            },
        },
    }


def test_visible_iteration_preserves_signed_checks_and_editable_candidate(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    turn = uuid4().hex
    folder = turn_path(turn)
    folder.mkdir(parents=True)
    context = Context(project="iteration-fixture")
    save(folder, "context.json", context.model_dump())
    save(folder, "brief-scope.json", {})

    async def exercise():
        args = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.chat_tools", turn], env=dict(os.environ)
        )
        async with stdio_client(args) as channels, ClientSession(*channels) as session:
            await session.initialize()
            metadata = {
                "project": "iteration-fixture",
                "metadata": {"title": "Iteration fixture"},
            }

            async def call(tool, inputs):
                response = await session.call_tool(tool, inputs)
                assert not response.isError, response.content
                return response.structuredContent

            await call(
                "set_brief_checks",
                {
                    "contract": {
                        "checks": [
                            {
                                "kind": "region",
                                "label": "2 mm clearance corridor",
                                "origin_mm": [10, 2, 2],
                                "size_mm": [2, 4, 4],
                                "minimum": 0,
                                "maximum": 0,
                            }
                        ]
                    }
                },
            )
            first = await call(
                "iteration_preview",
                {
                    "label": "Wireframe with interference",
                    "phase": "wireframe",
                    "request": metadata | {"key": "first", "source": source(9)},
                },
            )
            second = await call(
                "iteration_preview",
                {
                    "label": "Move the carriage",
                    "phase": "placement",
                    "request": metadata | {"key": "second", "source": source(12)},
                },
            )
            final = await call(
                "change_preview",
                {
                    "label": "Staged final",
                    "request": metadata | {"key": "final", "source": source(12)},
                },
            )
            independent=await call("assembly_verify",{"run":final["id"]})
            assert independent["assembly_check"]==final["assembly_check"]
            return first, second, final

    first, second, final = asyncio.run(exercise())
    assert first["interference_count"] == 1
    assert first["highlights"] == ["carriage", "rail"]
    assert first["exact_wireframe"]
    assert second["changes"] == [
        {"occurrence": "carriage", "translation_mm": [3, 0, 0], "rotated": False},
    ]
    assert second["interference_count"] == 0
    assert final["ready"]
    check=final["assembly_check"]
    assert check["status"]=="review" and check["contact_groups"]==2
    assert check["labels"]=="occurrence"
    assert check["small_gaps_mm"][0][2]==pytest.approx(2)
    assert (tmp_path/"v2"/final["id"]/"assembly-verification.json").is_file()
    from mccad.chat_iterations import ChatPreview, project_chat_preview
    from mccad.project_chat import conversation_folder

    ref = ChatPreview(project=context.project, run=first["id"])
    with pytest.raises(ValueError, match="attached"):
        project_chat_preview(ref)
    for project in (context.project, "another"):
        dest = conversation_folder() / project
        dest.mkdir(parents=True)
        save(
            dest,
            "main.json",
            {"project": project, "messages": [{"iteration": first}], "options": [final]},
        )
    assert project_chat_preview(ref)["preview"]["interference_count"] == 1
    selected = project_chat_preview(ref.model_copy(update={"run": final["id"]}))
    assert selected["source"]["graph"]["occurrences"]["carriage"]["origin"][0] == 12
    with pytest.raises(ValueError, match="belong"):
        project_chat_preview(ref.model_copy(update={"project": "another"}))
    for checkpoint in (first, second):
        manifest = json.loads(
            (Path(tmp_path) / "v2" / checkpoint["id"] / "manifest.json").read_text()
        )
        assert not manifest["can_commit"] and manifest["iteration_phase"] == checkpoint["phase"]
        from mccad.packages import sha
        from mccad.revisions import sign

        handle = (
            checkpoint["id"]
            + "."
            + sign(
                checkpoint["id"]
                + ":"
                + sha(Path(tmp_path) / "v2" / checkpoint["id"] / "manifest.json")
            )
        )
        with pytest.raises(Conflict, match="ITERATION_PREVIEW"):
            accept(Accept(preview=handle, project=context.project, revision=manifest["revision"]))

    candidate = Candidate(turn=turn, option=final["id"], revision=final["revision"])
    restored = read_candidate(context, turn_path, candidate)
    assert restored["source"]["graph"]["occurrences"]["carriage"]["origin"][0] == 12
    assert restored["metadata"]["title"] == "Iteration fixture"
    with pytest.raises(ValueError, match="no longer attached"):
        read_candidate(Context(project="different-project"), turn_path, candidate)


def test_headless_workflow_uses_real_review_routes(monkeypatch, tmp_path):
    from starlette.testclient import TestClient

    from mccad.http import app

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "local-test-bearer")
    client = TestClient(app)
    assert client.post("/v2/projects/chat/list", json={}).status_code == 401
    client.headers.update({"Authorization": "Bearer local-test-bearer"})

    def post(route, data):
        result = client.post(route, json=data)
        assert result.status_code == 200, result.text
        return result.json()

    project = "programmatic-fixture"
    created = post("/v2/projects/create", {"project": project, "key": "create"})
    assert post("/v2/projects/open", {"project": project})["revision"] == created["revision"]
    base = {"project": project, "base": created["revision"]}
    checks = {
        "checks": [
            {
                "kind": "region",
                "label": "Clear gap",
                "origin_mm": [10, 2, 2],
                "size_mm": [2, 4, 4],
                "minimum": 0,
                "maximum": 0,
            }
        ]
    }

    first = post(
        "/v2/design/checkpoints/preview",
        {
            "request": base | {"key": "trial", "source": source(9)},
            "label": "Wireframe",
            "phase": "wireframe",
            "checks": checks,
        },
    )
    assert first["checkpoint"]["interference_count"] == 1
    assert "wireframe.json" in first["sha256"]
    assert not first["can_commit"]

    second = post(
        "/v2/design/checkpoints/preview",
        {
            "request": base | {"key": "move", "source": source(12)},
            "label": "Move carriage",
            "phase": "placement",
            "checks": checks,
            "previous": first["handle"],
        },
    )
    assert second["previous_checkpoint"] == first["run"]
    assert second["placement_changes"][0]["translation_mm"] == [3, 0, 0]
    assert second["interference_count"] == 0
    assert not second["can_commit"]

    final = post(
        "/v2/design/review/preview",
        {
            "request": base | {"key": "finish", "source": source(12)},
            "label": "Final review",
            "checks": checks,
            "previous": second["handle"],
        },
    )
    assert final["can_commit"]
    inspected = post("/v2/design/preview/read", {"handle": final["handle"]})
    assert inspected["preview"]["previous_checkpoint"] == second["run"]
    assert inspected["source"]["graph"]["occurrences"]["carriage"]["origin"] == [12, 2, 2]
    assert post("/v2/projects/open", {"project": project})["revision"] == created["revision"]
    assert (
        post("/v2/viewer/open", {"target": {"kind": "bundle", "handle": first["handle"]}})["status"]
        == "queued"
    )
    accepted = post(
        "/v2/changes/commit",
        {"project": project, "preview": final["handle"], "revision": final["revision"]},
    )
    assert accepted["revision"] == final["revision"]

    chat = tmp_path / "desktop" / "conversations" / project
    chat.mkdir(parents=True)
    save(chat, "main.json", {"project": project, "messages": [{"role": "user", "text": "Move it"}]})
    assert post("/v2/projects/chat/list", {})["projects"][0]["project"] == project
    assert post("/v2/projects/chat/read", {"project": project})["messages"][0]["text"] == "Move it"


def test_subsystem_prototype_is_detached_and_can_be_edited(monkeypatch, tmp_path):
    from mccad.chat_tools import profile
    from mccad.design_copy import DesignCopy, copy_design
    from mccad.revisions import Missing, Read, read

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    root = Context(project="main-assembly")
    folder = turn_path(uuid4().hex)
    folder.mkdir(parents=True)
    save(folder, "context.json", root.model_dump())

    async def exercise():
        _, original = await profile(folder).call_tool(
            "change_preview",
            {
                "label": "Main",
                "request": {"project": root.project, "key": "first", "source": source(12)},
            },
        )
        request = DesignCopy(
            project=root.project,
            branch="main",
            run=original["id"],
            revision=original["revision"],
            title="Grip",
        )
        for bad in ({"project": "another"}, {"branch": "earlier"}, {"revision": "0" * 64}):
            with pytest.raises(ValueError, match="different design"):
                await copy_design(request.model_copy(update=bad))
        child = await copy_design(request)
        prototype = await copy_design(
            DesignCopy(
                project=child["project"],
                branch="main",
                run=child["option"]["id"],
                revision=child["option"]["revision"],
                title="Prototype grip",
            )
        )
        assert len({root.project, child["project"], prototype["project"]}) == 3
        copy = prototype["option"]
        ref = Candidate(turn=prototype["turn"], option=copy["id"], revision=copy["revision"])
        draft = read_candidate(Context(project=prototype["project"]), turn_path, ref)
        assert draft["metadata"]["title"] == "Prototype grip"
        assert draft["source"]["graph"]["occurrences"]["carriage"]["origin"][0] == 12
        _, edited = await profile(turn_path(prototype["turn"])).call_tool(
            "change_preview",
            {
                "label": "Longer travel",
                "request": {
                    "project": prototype["project"],
                    "key": "prototype-edit",
                    "source": source(18),
                },
            },
        )
        receipt = json.loads(
            (turn_path(prototype["turn"]) / f"option-{edited['id']}.json").read_text()
        )
        accept(
            Accept(
                preview=receipt["handle"], project=prototype["project"], revision=edited["revision"]
            )
        )
        current = read(Read(project=prototype["project"]))
        assert current["source"]["graph"]["occurrences"]["carriage"]["origin"][0] == 18
        for project in [root.project, child["project"]]:
            with pytest.raises(Missing):
                read(Read(project=project))
        saved = read_candidate(
            root,
            turn_path,
            Candidate(turn=folder.name, option=original["id"], revision=original["revision"]),
        )
        assert saved["source"]["graph"]["occurrences"]["carriage"]["origin"][0] == 12

    asyncio.run(exercise())
