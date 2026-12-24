"""Quality choices must reach both the guided CLI and the persistent Agent."""

import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from mccad import client_chat
from mccad.codex_chat import cli_arguments
from mccad.desktop_chat import Prompt
from mccad.model_quality import configured, selection


def request(provider="codex", text="Make that scoop deeper", **kwargs):
    return configured(
        Prompt(
            action="prompt",
            provider=provider,
            text=text,
            turn=uuid4().hex,
            context=kwargs.pop("context", {"project": "desk"}),
            **kwargs,
        )
    )


@pytest.mark.parametrize(
    "provider,model,level",
    [
        ("codex", "gpt-6.3-astra", "max"),
        ("claude", "claude-fable-5-2", "max"),
        ("gemini", "gemini-4-neon-xhigh", "xhigh"),
    ],
)
def test_default_design_and_frozen_override(provider, model, level):
    for req in [
        request(provider),
        request(provider, quality="auto"),
        request(provider, text="Open settings", quality="best"),
    ]:
        assert req.model == model
        assert req.quality == "best" and selection(provider, req.quality).effort == level
    assert request(provider, quality="fast").quality == "fast"
    assert request(provider, quality="balanced").quality == "balanced"
    assert request(provider, quality="client").quality is None
    assert request(provider, quality="client").model is None


def test_stage_defaults_prioritize_cad_and_mixed_requests():
    assert request(text="Where are my files?").quality == "fast"
    assert request(text="Look up a few examples").quality == "balanced"
    assert request(text="Research hinges and build a lid").quality == "best"
    assert (
        request(text="Compare this", context={"project": "demo", "goal_task": "test"}).quality
        == "best"
    )
    assert request(text="Look up a design", quality="balanced").quality == "balanced"
    assert request(text="Make it wider", model="gpt-6-luna").model == "gpt-6-luna"
    assert request("demo").model is None
    with pytest.raises(ValidationError):
        request(quality="unrecognized")


@pytest.mark.parametrize("quality", ["fast", "balanced", "best"])
def test_quality_on_both_codex_routes(tmp_path, quality):
    req = request(quality=quality)
    args = (tmp_path, req.turn, "/test/Outpace", tmp_path)
    expected = selection("codex", quality)
    agent = cli_arguments(*args, quality=quality, session=True)
    guided = cli_arguments(*args, quality=quality)
    assert agent["model_reasoning_effort"] == expected.effort
    assert "model_reasoning_effort=" + json.dumps(expected.effort) in guided
    assert guided[guided.index("--model") + 1] == expected.model


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize("quality", ["fast", "balanced", "best"])
def test_quality_on_resumed_clients(tmp_path, provider, quality, monkeypatch):
    monkeypatch.setattr(client_chat, "locate", lambda name: name)
    session = {"thread": str(uuid4())}
    args = client_chat.command(provider, tmp_path, {}, [], session=session, quality=quality)
    expected = selection(provider, quality)
    assert args[args.index("--model") + 1] == expected.model
    assert args[args.index("--effort") + 1] == expected.effort
    assert session["thread"] in args
    assert "--model" not in client_chat.command(provider, tmp_path, {}, [])
