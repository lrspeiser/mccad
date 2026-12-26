import json
import time
from uuid import uuid4

import pytest
from pydantic import ValidationError

from mccad.desktop_chat import Prompt
from mccad.project_chat import ProjectChatRead, ProjectHandoff, project_handoff, read_project_chat


def test_large_paste():
    args = {"action": "prompt", "turn": uuid4().hex, "context": {"project": "lamp"}}
    text = "é\n" * 5333 + "A"
    assert Prompt(text=text, **args).text == text
    with pytest.raises(ValidationError):
        Prompt(text=text + "A", **args)


@pytest.fixture
def task(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    f = tmp_path / "desktop" / "conversations" / "lamp" / "proto.json"
    f.parent.mkdir(parents=True)
    req = ProjectHandoff(project="lamp", branch="proto", id=uuid4().hex)
    data = {
        "project": req.project,
        "branch": req.branch,
        "handoff": {
            "id": req.id,
            "created": time.time(),
            "topic": "custom-" + "1" * 32,
            "client": "Claude Code",
            "task": "Check the hinge.",
        },
        "messages": [{"role": "user", "text": "unrelated message"}],
        "composerText": "private draft",
    }
    f.write_text(json.dumps(data))
    return f, req


def test_handoff_isolation(task):
    _f, req = task
    info = project_handoff(req)
    assert info["task"] == "Check the hinge."
    assert "private draft" not in str(info) and "unrelated message" not in str(info)
    for change in [{"branch": "main"}, {"project": "other"}, {"id": uuid4().hex}]:
        with pytest.raises(ValueError, match="unavailable"):
            project_handoff(req.model_copy(update=change))
    post = req.model_copy(update={"reply": "Needs a longer screw."})
    assert project_handoff(post)["status"] == "posted"
    assert project_handoff(post)["status"] == "posted"
    assert "task" not in project_handoff(req)
    with pytest.raises(ValueError, match="different"):
        project_handoff(req.model_copy(update={"reply": "Replacement"}))
    rows = read_project_chat(
        ProjectChatRead(project="lamp", branch="proto", topic=info["topic"], include_activity=True)
    )
    assert [row["text"] for row in rows["messages"]] == [post.reply]


@pytest.mark.parametrize("reason", ["expired", "cancelled", "trash"])
def test_closed_handoff(task, reason, tmp_path):
    f, req = task
    data = json.loads(f.read_text())
    if reason == "expired":
        data["handoff"]["created"] -= 86500
    elif reason == "cancelled":
        del data["handoff"]
    else:
        (tmp_path / "desktop" / "file-trash.json").write_text(
            json.dumps({"entries": [{"id": "design/lamp/proto"}]})
        )
    f.write_text(json.dumps(data))
    for reply in [None, "Returned after closing."]:
        with pytest.raises(ValueError):
            project_handoff(req.model_copy(update={"reply": reply}))


def test_step_project_handoff(task, tmp_path):
    f, req = task
    data = json.loads(f.read_text())
    project = "step-" + uuid4().hex
    data.update(project=project, branch="main")
    folder = tmp_path / "placement-chats" / "desktop" / "conversations" / project
    folder.mkdir(parents=True)
    (folder / "main.json").write_text(json.dumps(data))
    handoff = req.model_copy(update={"project": project, "branch": "main"})
    assert project_handoff(handoff)["task"] == "Check the hinge."
    (tmp_path / "desktop" / "file-trash.json").write_text(
        json.dumps({"entries": [{"id": "step/" + project}]})
    )
    with pytest.raises(ValueError, match="Trash"):
        project_handoff(handoff.model_copy(update={"reply": "Result"}))
