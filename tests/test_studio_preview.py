"""Offline contract tests for fast views, queueing, review and replay."""

import json
from pathlib import Path

import pytest

from mccad.studio import early, preview, providers, session, turn


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    monkeypatch.setattr(turn, "start", lambda *_: None)
    return "qa"


def send(chat, text, **kwargs):
    return session.studio_chat(session.Message(thread=chat, text=text, background=True, **kwargs))


def test_tentative_preview_only(chat):
    def fail(*args):
        pytest.fail("Preview cannot depend on a cold STEP import")

    from mccad.studio import design

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(design, "source", fail)
        send(chat, "Switch our 2026 KitBot to WCP X2i swerve.", provider="gpt")
    data = session.studio_history(chat)
    assert data["active"] is None and not data["revisions"]
    quick = data["turns"][0]["preview"]
    assert quick["parent"] == 0 and quick["provisional"]
    assert len(quick["plan"]["holes"]) == 40
    gap = next(c for c in quick["plan"]["checks"] if c["name"] == "Battery service corridor")
    assert gap["value"] < 0
    assert quick["module_span"] == data["catalog"]["x2i"]
    assert quick["key"] not in session.brief(data)
    assert not data["turns"][0]["calls"]


@pytest.mark.parametrize(
    "text",
    [
        "Compare X2 to X2i",
        "Do not switch to REV",
        "Should we use X2?",
        "Use rev 4",
        "Check the current assembly",
        "Switch to a different vendor",
        "Try X2 or REV",
    ],
)
def test_no_guessing(text):
    assert preview.vendor_change(text) is None


def test_catalog_views():
    assets = Path(preview.__file__).parent / "assets"
    for name, count in zip(["kitbot", "rev", "x2", "x2i"], [40, 72, 80, 87], strict=True):
        spec = preview.catalog(name)
        assert len(spec["items"]) == count and len(spec["sha256"]) == 64
        assert (assets / (name + ".png")).read_bytes().startswith(b"\x89PNG")


def test_queued_change_and_ink_keep_their_origin(chat, monkeypatch):
    first = send(chat, "Switch to WCP X2i", provider="gpt")
    q = session.state(chat)["turns"][0]["preview"]
    mark = {
        "revision": 0,
        "preview": q["key"],
        "view": "top",
        "targets": ["battery case"],
        "points": [[0.6, 0.25], [0.65, 0.23]],
    }
    with pytest.raises(ValueError, match="parent"):
        send(chat, "Move it", provider="claude", queue=True, ink=[dict(mark, revision=7)])
    with pytest.raises(ValueError, match="not found"):
        send(chat, "Move it", provider="claude", queue=True, ink=[dict(mark, preview="0" * 32)])
    params = dict(q["parameters"], battery_x=33, battery_y=180, battery_yaw=90)
    session.change(
        chat,
        lambda s: s.update(
            active=2, revisions=[{"id": 2, "parameters": params, "turn": first["id"]}]
        ),
    )
    result = send(
        chat,
        "Now switch to REV MAXSwerve. Give me the STEP if it passes.",
        provider="claude",
        queue=True,
        ink=[mark],
    )
    assert result["status"] == "queued"
    swap = session.state(chat)["queued"]["preview"]
    assert len(swap["plan"]["holes"]) == 24 and swap["parent"] == 2
    assert swap["parameters"]["battery_x"] == 33
    assert swap["parameters"]["corner_cutback"] == 88.9
    routed = []

    def fixture(thread, token, provider, prompt):
        routed.append(provider)
        if provider == "claude":
            assert "marked_parameters" in prompt and "battery case" in prompt
        return {"status": "answered", "reply": "fixture"}

    monkeypatch.setattr(providers, "dispatch", fixture)
    turn.main(chat, first["id"])
    turn.main(chat, first["id"])
    assert routed == ["gpt", "claude"]
    t = session.state(chat)["turns"][-1]
    assert t["preview"] == swap
    assert t["marked_parameters"] == q["parameters"]


def test_cancel_and_missing_asset(chat, monkeypatch):
    def missing(name):
        raise FileNotFoundError

    monkeypatch.setattr(preview, "catalog", missing)
    first = send(chat, "Use X2", provider="gpt")
    assert first["status"] == "started"
    assert "preview" not in session.studio_history(chat)["turns"][0]
    session.studio_control(chat, "cancel")
    turn.main(chat, first["id"])
    assert session.state(chat)["turns"][0]["status"] == "cancelled"


def test_no_replay_from_mismatched_annotation(tmp_path):
    event = {"visibleAt": 100, "inkAt": 200, "key": "other"}
    with pytest.raises(ValueError, match="Cannot verify"):
        early.capture(tmp_path, 0, {"at": 0}, {"ink": [], "preview": {"key": "one"}}, event)


def test_bundled_first_five():
    page = Path(preview.__file__).with_name("first5-recorded.html").read_text()
    lanes = json.loads(page.split("const lanes=", 1)[1].split(";\n", 1)[0])
    assert len(lanes) == 2
    for pair in lanes:
        assert len(pair) == 2
        for index, t in enumerate(pair):
            assert 0 < t["preview"] <= t["ink"] <= t["stroke"] < 5000
            assert t["through_queue"] == bool(index)
            assert t["revisions"][-1]["pass"] and t["attempts"] >= len(t["revisions"])
            assert t["first"] <= t["pass"] <= t["ready"]
            assert all(frame[1].startswith("data:image/jpeg;base64,") for frame in t["frames"])
            assert t["frames"][0][0] == t["preview"]
