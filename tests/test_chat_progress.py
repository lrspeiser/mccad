import json

import pytest
from pydantic import ValidationError

from mccad.chat_progress import read_progress
from mccad.chat_trace import ChatTrace
from mccad.design_workflow import DesignDecision, WorkflowProject
from mccad.use_scene import UseScene


@pytest.fixture
def trace(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    trace = ChatTrace(tmp_path, "turn")
    directory = tmp_path / "desktop" / "conversations" / "handle"
    directory.mkdir(parents=True)
    (directory / "main.json").write_text(json.dumps({"turn": "turn", "traceID": trace.id}))
    return trace


def test_parallel_activity_and_replay(trace):
    project = WorkflowProject(project="handle")
    trace.write("request", project="handle", branch="main")
    trace.write("status", text="private model detail")
    trace.write("status", text="Waiting for model response")
    assert read_progress(project)["activity"]["phase"] == "Waiting for model"
    for call in ("a", "b"):
        trace.write("tool_start", tool="geometry_measure", call_id=call)
    trace.write("tool_finish", tool="geometry_measure", call_id="b", outcome="failed")
    trace.write("provider_error", text="private error")
    current = read_progress(project)["activity"]
    assert [s["state"] for s in current["steps"]] == ["running", "failed"]
    trace.write("tool_finish", tool="geometry_measure", call_id="a", outcome="completed")
    trace.write("done")
    with trace.path.open("ab") as stream:
        stream.write(b'{"partial"')
    result = read_progress(project)["activity"]
    assert result == trace.activity.snapshot
    assert result["state"] == "done" and result["count"] == 2
    assert result["steps"][0]["state"] == "done"
    assert "private" not in json.dumps(result)


@pytest.mark.parametrize(
    ("event", "state"), [("cancelled", "stopped"), ("error", "failed"), ("done", "interrupted")]
)
def test_unfinished_tools(trace, event, state):
    trace.write("request", project="handle", branch="main")
    trace.write("tool_start", tool="untrusted user data")
    trace.write(event)
    trace.write("done")
    activity = read_progress(WorkflowProject(project="handle"))["activity"]
    assert activity["steps"][0]["state"] == activity["state"] == state
    assert "untrusted" not in str(activity)


def test_progress_scope(trace):
    trace.write("request", project="somewhere-else", branch="main")
    assert read_progress(WorkflowProject(project="handle")) == {"found": False}


def test_use_scene_validation():
    shape = {"shape": "ring", "center": [0, 0, 0], "size": [30, 4, 30], "finish": "contact"}
    scene = {
        "caption": "Check where the seal meets the lip.",
        "parts": [shape, dict(shape, shape="cylinder", finish="steel")],
    }
    assert UseScene.model_validate(scene).model_dump() == scene
    with pytest.raises(ValidationError):
        UseScene.model_validate(dict(scene, parts=[shape, dict(shape, shape="external")]))
    with pytest.raises(ValidationError):
        UseScene.model_validate(dict(scene, parts=[shape] * 25))
    with pytest.raises(ValidationError):
        DesignDecision(prompt="Choose", suggestion="A", alternatives=["B"], views=[scene])
