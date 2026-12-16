"""State-machine tests use temporary fixtures only. Live trials go through the app and MCP."""

import time

import pytest

from mccad.studio import exports, providers, session


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    t = "qa"
    token = "a1234567"
    revision = {
        "id": 1,
        "turn": token,
        "passed": True,
        "parameters": {"width": 600},
        "path": "r1-" + token,
    }
    path = session.folder(t) / revision["path"]
    path.mkdir()

    def init(s):
        s["active"] = 1
        s["turns"].append(
            {
                "id": token,
                "started": time.time(),
                "status": "running",
                "calls": [],
                "text": "Check fit",
                "ink": [],
            }
        )
        s["revisions"].append(revision)

    session.change(t, init)
    return t, token, path


def claim(job):
    thread, token, _ = job
    result = exports.request(thread, token)
    assert result["status"] == "queued" and "file" not in result
    key = session.state(thread)["revisions"][0]["export"]["id"]
    assert exports.request(thread, token) == result
    session.change(thread, lambda s: s["revisions"][0]["export"].update(status="starting"))
    return key


def test_late_delivery_to_originating_revision(job, monkeypatch):
    t, _, path = job
    key = claim(job)

    def write(item, scratch, checking):
        assert item["id"] == 1
        (scratch / "frame.step").write_bytes(b"fixture")
        (scratch / "drivebase.step").write_bytes(b"fixture")
        assert not (path / "drivebase.step").exists()

        def move(s):
            s["active"] = 2
            s["turns"][-1]["status"] = "answered"
            s["revisions"].append({"id": 2, "turn": "other", "parameters": {"width": 616}})

        session.change(t, move)
        checking()
        return {"revision": 1}

    monkeypatch.setattr(exports, "build", write)
    exports.run(t, 1, key)
    state = session.state(t)
    first, second = state["revisions"]
    assert state["active"] == 2 and "receipt" not in second
    assert first["receipt"]["revision"] == 1 and first["export"]["status"] == "ready"
    assert (path / "drivebase.step").read_bytes() == b"fixture"


def test_no_publish_after_cancel(job, monkeypatch):
    t, _, path = job
    key = claim(job)

    def write(item, scratch, checking):
        checking()
        session.studio_control(t, "cancel")
        return {}

    monkeypatch.setattr(exports, "build", write)
    exports.run(t, 1, key)
    r = session.state(t)["revisions"][0]
    assert r["export"]["status"] == "cancelled"
    assert "receipt" not in r and not (path / "drivebase.step").exists()


def test_corruption_and_retry(job, monkeypatch):
    t, _, path = job
    key = claim(job)

    def write(item, scratch, checking):
        (scratch / "drivebase.step").write_bytes(b"truncated")
        checking()
        raise ValueError("readback failed")

    monkeypatch.setattr(exports, "build", write)
    exports.run(t, 1, key)
    r = session.state(t)["revisions"][0]
    assert r["export"]["status"] == "failed" and "receipt" not in r
    assert list(path.iterdir()) == []
    monkeypatch.setattr(exports, "launch", lambda thread: None)
    assert session.studio_control(t, "retry", 1)["status"] == "queued"
    exports.fail(t, 1, key, ValueError("old failure"))
    after = session.state(t)["revisions"][0]["export"]
    assert after["id"] != key and after["status"] == "queued"


def test_reject_invalid_export(job):
    t, token, _ = job
    session.change(t, lambda s: s["revisions"][0].update(passed=False))
    with pytest.raises(ValueError, match="failed checks"):
        exports.request(t, token)
    with pytest.raises(ValueError, match="Expired"):
        exports.request(t, "other")


def test_queue_withdraw_and_cancel(job):
    t, _, _ = job
    msg = session.Message(thread=t, provider="gpt", text="Move inward", queue=True)
    assert session.studio_chat(msg)["status"] == "queued"
    with pytest.raises(ValueError, match="already queued"):
        session.studio_chat(msg)
    assert session.studio_control(t, "unqueue")["removed"]
    session.studio_chat(msg)
    session.studio_control(t, "cancel")
    assert "queued" not in session.state(t)


def test_feedback_preserves_marked_revision(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    calls = []

    def local(thread, token, provider, prompt):
        calls.append(provider)
        if len(calls) == 1:
            session.change(
                thread,
                lambda s: s.update(
                    active=2,
                    revisions=[
                        {"id": 1, "turn": token, "parameters": {"width": 600}},
                        {"id": 2, "turn": token, "parameters": {"width": 605}},
                    ],
                ),
            )
            ink = session.Stroke(
                view="top", revision=1, targets=["rail"], points=[[0.1, 0.3], [0.2, 0.4]]
            )
            session.studio_chat(
                session.Message(
                    thread=thread, provider="claude", text="Move this", ink=[ink], queue=True
                )
            )
        else:
            assert '"marked_parameters": {"width": 600}' in prompt
            assert '"width": 605' in prompt
        return {"status": "answered", "reply": "test fixture"}

    monkeypatch.setattr(providers, "dispatch", local)
    session.studio_chat(session.Message(thread="qa", provider="gpt", text="Inspect"))
    assert calls == ["gpt", "claude"]
    s = session.state("qa")
    assert s["turns"][-1]["parent"] == 2 and "queued" not in s
