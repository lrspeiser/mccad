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
                "messages": [{"role": "user", "text": "A switch", "topic": "parts"}],
                "composerText": "Unsent design",
                "topicDrafts": {"parts": "Unsent parts"},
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
        copied = json.loads((dst / "desktop/conversations/switch/main.json").read_text())
        assert copied["messages"][0]["topic"] == "parts"
        assert "composerText" not in copied and "topicDrafts" not in copied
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


def test_multiple_preview_turns_and_later_guide(tmp_path):
    from mccad.project_chat import saved_project_chat

    source, dest = tmp_path / "a", tmp_path / "b"
    source.mkdir()
    dest.mkdir()
    key = WorkflowProject(project="two")
    turns = [str(i) * 32 for i in (1, 2, 3)]
    with workspace(source):
        (source / "v2").mkdir()
        options = []
        messages = []
        for i, turn in enumerate(turns):
            d = turn_path(turn)
            d.mkdir(parents=True)
            save(d, "context.json", {"project": key.project})
            if i == 2:
                break
            pack = source / "pkg"
            pack.mkdir(exist_ok=True)
            save(pack, "command.json", {})
            save(pack, "source.json", {"kind": "custom.v1"})
            revision = str(i) * 64
            result = publish_files(
                pack,
                {"project": key.project, "status": "preview", "revision": revision, "solids": 1},
            )
            option = {"id": result["run"], "revision": revision, "label": str(i)}
            options.append(option)
            save(d, "option-" + option["id"] + ".json", option | {"handle": result["handle"]})
            messages.append({"role": "assistant", "text": "Preview", "cadRun": option["id"]})
        folder = source / "desktop" / "conversations" / key.project
        folder.mkdir(parents=True)
        save(
            folder,
            "main.json",
            {
                "project": key.project,
                "turn": turns[-1],
                "optionsTurn": turns[1],
                "agentLink": turns[-1],
                "messages": messages,
                "options": options[1:],
            },
        )
        with store(key, write=True) as doc:
            doc["make_guides"] = {options[-1]["id"]: {"step_scope": 1}}

    server = local_server(source, dest, key)
    asyncio.run(
        server.call_tool(
            "add_to_files",
            {"expected_run": options[-1]["id"], "expected_version": 0, "expected_messages": 2},
        )
    )
    with workspace(dest):
        assert workflow_read(key)["make_guides"] == doc["make_guides"]
        chat = saved_project_chat(ProjectChatRead(project=key.project))
        assert chat["messages"] == messages and "agentLink" not in chat
        assert chat["viewedRun"] == options[-1]["id"]
        for i, option in enumerate(options):
            receipt = turn_path(turns[i]) / ("option-" + option["id"] + ".json")
            assert (
                verified_manifest(json.loads(receipt.read_bytes())["handle"])[1]["run"]
                == option["id"]
            )


def test_topic_filter_before_paging_and_legacy_conversation(tmp_path):
    folder = tmp_path / "desktop" / "conversations" / "switch"
    folder.mkdir(parents=True)
    rows = [
        {"role": "user", "text": "Original request"},
        {"role": "user", "text": "Which loads?", "topic": "simulate"},
        {"role": "assistant", "text": "Original design", "topic": "design"},
        {"role": "assistant", "text": "Axial and transverse", "topic": "simulate"},
    ]
    save(folder, "main.json", {"project": "switch", "messages": rows, "brief": "Shared"})
    with workspace(tmp_path):

        def read(**kwargs):
            return read_project_chat(ProjectChatRead(project="switch", **kwargs))

        assert read()["messages"] == rows
        assert read(topic="design")["messages"] == [rows[0], rows[2]]
        assert read(topic="parts")["messages"] == []
        first = read(topic="simulate", limit=1)
        assert first["messages"] == [rows[1]]
        assert first["next_offset"] == 1 and first["brief"] == "Shared"
        assert read(topic="simulate", offset=1)["messages"] == [rows[3]]
        with pytest.raises(ValueError):
            read(topic="files")
