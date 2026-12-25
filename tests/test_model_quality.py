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


@pytest.mark.parametrize(
    "provider,routine,design,highest",
    [
        ("codex", "gpt-6.2-sol", "gpt-6.3-astra", "gpt-6.3-astra"),
        ("claude", "sonnet", "opus", "opus"),
        ("gemini", "gemini-helium-medium", "gemini-4-neon-high", "gemini-4-neon-xhigh"),
    ],
)
def test_same_project_two_modes(provider, routine, design, highest):
    opts = {"quick_subject": "Project", "parallel_design": True}
    first = request(provider, text="Compare options for our project", quality="economy", **opts)
    assert first.model == routine
    assert (
        request(provider, text="How do I use Outpace?", quality="economy").quality
        == "economy_light"
    )
    mixed = request(
        provider, text="Compare options and check for collisions", quality="economy", **opts
    )
    assert mixed.model == design
    assert request(provider, text="Does it fit?", quality="economy").model == design
    peak = request(provider, text="Show my files", quality="includedMax", **opts)
    assert peak.model == highest
    for turn in (first, mixed, peak):
        assert turn.quick_subject is None and turn.parallel_design is False


def test_claude_pro_and_unavailable_tier(monkeypatch):
    from mccad import plan_usage
    from mccad.model_quality import desktop_selection

    monkeypatch.setattr(client_chat, "locate", lambda name: name)
    prompt = Prompt(
        action="prompt",
        provider="claude",
        context={"project": "desk"},
        text="Design a part",
        turn=uuid4().hex,
    )
    monkeypatch.setattr(plan_usage, "claude_eligible", lambda binary: False)
    assert desktop_selection(prompt).model == "opus"
    assert desktop_selection(prompt.model_copy(update={"quality": "fast"})).model == "sonnet"
    assert desktop_selection(prompt.model_copy(update={"quality": "client"})).model is None
    monkeypatch.setattr(plan_usage, "claude_eligible", lambda binary: True)
    assert desktop_selection(prompt).model == "claude-fable-5-2"
    assert desktop_selection(prompt.model_copy(update={"quality": "includedMax"})).model == "opus"


def test_gemini_subscription_does_not_enable_extra_credits(monkeypatch, tmp_path):
    monkeypatch.setattr(client_chat, "locate", lambda name: name)
    args = client_chat.command("gemini", tmp_path, {}, [], quality="economy_routine")
    assert json.loads(args[args.index("--settings") + 1])["useG1Credits"] is False
