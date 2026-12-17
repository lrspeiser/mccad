import asyncio
import json

import pytest

from mccad.chat_tools import turn_path
from mccad.design_workflow import WorkflowProject, store, workflow_read
from mccad.draft_handoff import local_server, workspace
from mccad.packages import publish_files, save, verified_manifest
from mccad.project_chat import ProjectChatRead, read_project_chat


def test_copy_preview_draft_between_workspaces(tmp_path):
    src, dst = tmp_path / "source", tmp_path / "target"
    src.mkdir()
    dst.mkdir()
    key = WorkflowProject(project="switch")
    turn = "1" * 32
    with workspace(src):
        (src / "v2").mkdir()
        bundle = src / "package"
        bundle.mkdir()
        save(bundle, "command.json", {})
        save(bundle, "source.json", {"kind": "custom.v1"})
        metadata = {"project": "switch", "status": "preview", "revision": "a" * 64, "solids": 1}
        result = publish_files(bundle, metadata)
        run = result["run"]
        base = turn_path(turn)
        base.mkdir(parents=True)
        save(base, "context.json", {"project": key.project})
        receipt = {"id": run, "revision": metadata["revision"], "ready": False}
        save(base, f"option-{run}.json", receipt | {"handle": result["handle"]})
        folder = src / "desktop" / "conversations" / key.project
        folder.mkdir(parents=True)
        save(
            folder,
            "main.json",
            {
                "project": key.project,
                "turn": turn,
                "messages": [{"role": "user", "text": "A switch"}],
                "options": [receipt],
            },
        )
        with store(key, write=True) as doc:
            doc["notes"] = "No fixed dimensions."
            doc["evidence"]["wheel"] = {"run": run, "handle": result["handle"]}

    async def copy():
        server = local_server(src, dst, key)
        call = {"expected_run": run, "expected_version": 0, "expected_messages": 1}
        with pytest.raises(Exception, match="Draft changed"):
            await server.call_tool("add_to_files", call | {"expected_version": 1})
        await server.call_tool("add_to_files", call)
        with pytest.raises(Exception, match="already has"):
            await server.call_tool("add_to_files", call)

    asyncio.run(copy())
    with workspace(dst):
        current = workflow_read(key)
        assert current["notes"] == "No fixed dimensions."
        handle = current["evidence"]["wheel"]["handle"]
        assert handle != result["handle"]
        assert verified_manifest(handle)[1]["run"] == run
        assert read_project_chat(ProjectChatRead(project="switch"))["options"] == [receipt]
        assert (dst / "desktop" / "agent-arrival").is_file()
        assert not (dst / "desktop" / "chat-history.json").exists()
        assert json.loads((turn_path(turn) / f"option-{run}.json").read_text())["handle"] == handle

    with workspace(src):
        verified_manifest(result["handle"])
        (src / "v2" / run / "source.json").write_text("{}")
    other = tmp_path / "another"
    other.mkdir()
    server = local_server(src, other, key)
    with pytest.raises(Exception, match="changed"):
        asyncio.run(
            server.call_tool(
                "add_to_files", {"expected_run": run, "expected_version": 0, "expected_messages": 1}
            )
        )
    assert not (other / "desktop" / "agent-arrival").exists()
