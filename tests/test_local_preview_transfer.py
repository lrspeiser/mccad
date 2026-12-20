import json

import pytest

from desktop.transfer_preview import Plan, copy_project, workspace
from mccad.design_workflow import WorkflowProject, store
from mccad.packages import publish_files, save, verified_manifest
from mccad.project_chat import ProjectChatLocation, saved_project_chat


def preview(tmp_path):
    source = tmp_path / "scratch"
    target = tmp_path / "destination"
    target.mkdir()
    project = WorkflowProject(project="sample")
    with workspace(source):
        (source / "v2").mkdir(parents=True)
        temp = source / "build"
        temp.mkdir()
        (temp / "assembly.step").write_bytes(b"example")
        receipt = publish_files(
            temp, {"status": "preview", "project": project.project, "branch": "main"}
        )
        run = receipt["run"]
        turn = "9" * 32
        folder = source / "desktop" / "chats" / turn
        folder.mkdir(parents=True)
        save(folder, "context.json", {"project": project.project})
        save(folder, "agent-session.json", {"test": "nontransferable"})
        save(folder, f"option-{run}.json", {"id": run, "handle": receipt["handle"]})
        chat = source / "desktop" / "conversations" / project.project
        chat.mkdir(parents=True)
        save(
            chat,
            "main.json",
            {
                "project": project.project,
                "options": [{"id": run}],
                "turn": turn,
                "agentLink": turn,
                "messages": [{"role": "user", "text": "Sample"}],
                "viewedRun": run,
            },
        )
        with store(project, write=True) as row:
            row["notes"] = "Saved notes"
    return Plan(
        source=source, destination=target, title="Example", selected=run, project=project.project
    )


def test_fixed_scope_local_transfer(tmp_path):
    plan = preview(tmp_path)
    request = ProjectChatLocation(project=plan.project)
    assert not copy_project(plan)["installed"]
    with workspace(plan.destination):
        assert saved_project_chat(request) is None
    assert copy_project(plan, apply=True)["installed"]
    with workspace(plan.destination):
        chat = saved_project_chat(request)
        assert chat["messages"][0]["text"] == "Sample" and "agentLink" not in chat
        folder = plan.destination / "desktop" / "chats" / chat["turn"]
        assert not (folder / "agent-session.json").exists()
        receipt = json.loads((folder / f"option-{plan.selected}.json").read_text())
        assert verified_manifest(receipt["handle"])[1]["run"] == plan.selected
        with store(request) as row:
            assert row["notes"] == "Saved notes"
    with pytest.raises(ValueError, match="already contains"):
        copy_project(plan, apply=True)


def test_reject_changed_preview_without_installing(tmp_path):
    plan = preview(tmp_path)
    (plan.source / "v2" / plan.selected / "assembly.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest mismatch"):
        copy_project(plan, apply=True)
    assert not (plan.destination / "desktop" / "conversations" / plan.project).exists()
