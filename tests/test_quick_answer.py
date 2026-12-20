"""Exercise the optional first response without network or account access."""

import asyncio
import json
from uuid import uuid4

import pytest

from mccad import codex_chat, codex_session, quick_answer
from mccad.desktop_chat import Prompt


def request(**data):
    options = {
        "action": "prompt",
        "provider": "codex",
        "turn": uuid4().hex,
        "agent_mode": True,
        "text": "how should i test this? heat or sun?",
        "quick_subject": "Housing · V3",
        "context": {"project": "fixture", "discussion_topic": "design"},
    }
    return Prompt(**(options | data))


@pytest.mark.parametrize(
    "question",
    [
        "How do I put this together?",
        "What do I need to buy?",
        "How should we test this?",
        "Which design options should I compare?",
    ],
)
def test_advice(question):
    assert quick_answer.eligible(request(text=question))


@pytest.mark.parametrize(
    "options",
    [
        {"agent_mode": False},
        {"model": "gpt-6.2-sol"},
        {"quick_subject": None},
        {"provider": "demo"},
        {"workflow_review": True},
        {"answer_question": "Which test?"},
        {"context": {"project": "fixture", "goal_task": "make"}},
        {"text": "How should I test this? No quick answer."},
        {"text": "How should we test the circled part?"},
        {"text": "Move the part 2 mm"},
        {"text": "Generate and save a visual Assembly guide showing what to buy."},
        {"text": "How should I test this? One sentence."},
    ],
)
def test_skip(options):
    assert not quick_answer.eligible(request(**options))


def test_only_current_text():
    req = request(
        context={"project": "fixture", "sketch": "a" * 32 + "." + "b" * 64},
        brief="x" * 500,
        history=[{"role": "assistant", "content": "Old recommendation"}],
    )
    assert quick_answer.eligible(req)
    text = quick_answer.prompt(req)
    assert req.text in text and req.quick_subject in text
    assert "Old recommendation" not in text and req.context.sketch not in text
    assert len(json.loads(text.split("\n")[-1])["brief"]) == 450


@pytest.mark.parametrize(
    "answer", ["SKIP", "I'll check that.", "See https://invalid.example", "x" * 361, None]
)
def test_skip_empty_or_unhelpful(monkeypatch, tmp_path, answer):
    async def stub(*args):
        return answer

    monkeypatch.setattr(quick_answer, "generate", stub)
    asyncio.run(quick_answer.first_answer(request(), tmp_path, "fake", {}, pytest.fail))


@pytest.mark.parametrize("case", ["answer", "timeout", "missing", "stop", "main_finishes"])
def test_parallel(monkeypatch, tmp_path, case):
    req = request()
    events = []
    started = asyncio.Event()
    ended = asyncio.Event()

    class SignedIn:
        returncode = 0

        async def communicate(self):
            return b"Logged in using ChatGPT", None

    async def child(*args, **kw):
        return SignedIn()

    async def small(binary, env, path, text):
        started.set()
        try:
            if case in ("stop", "timeout", "main_finishes"):
                await asyncio.Event().wait()
            if case == "missing":
                raise FileNotFoundError()
            return "Compare a reference dimension before and after exposure."
        finally:
            ended.set()

    def emit(event, **kw):
        events.append((event, kw))

    async def detailed(*args):
        await asyncio.wait_for(started.wait(), 1)
        if case == "stop":
            raise asyncio.CancelledError()
        if case != "main_finishes":
            await asyncio.wait_for(ended.wait(), 1)
        emit("delta", text="Final reply")

    monkeypatch.setattr(codex_chat, "codex_binary", lambda: "codex")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", child)
    monkeypatch.setattr(codex_session, "run_session", detailed)
    monkeypatch.setattr(quick_answer, "generate", small)
    monkeypatch.setattr(quick_answer, "BUDGET", 0.03 if case == "timeout" else 2)
    task = codex_chat.codex_turn(req, tmp_path, "app", emit)
    if case == "stop":
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(task)
    else:
        asyncio.run(task)
        assert events[-1] == ("delta", {"text": "Final reply"})
    assert ended.is_set()
    if case == "answer":
        assert events[-2][0] == "quick_answer"
        assert events[-2][1]["turn"] == req.turn and events[-2][1]["model"] == quick_answer.MODEL
    else:
        assert all(name != "quick_answer" for name, _ in events)


def test_native_scope_and_cleanup(tmp_path, monkeypatch):
    question = quick_answer.ShortQuestion(
        turn=uuid4().hex,
        quick_subject="Mount",
        text="How should I test it?",
        brief="single piece",
        selection="clip",
    )
    with pytest.raises(ValueError):
        quick_answer.ShortQuestion(**question.model_dump(), history=["excluded"])
    seen = []
    events = []

    async def login():
        return "codex", {}

    async def small(binary, env, path, text):
        from pathlib import Path

        assert Path(path).is_dir()
        assert "clip" in text and "Mount" in text and "single piece" in text
        seen.append(Path(path))
        return "Inspect the clip for movement after fitting."

    monkeypatch.setattr(quick_answer, "signed_in_cli", login)
    monkeypatch.setattr(quick_answer, "generate", small)

    def receive(kind, **payload):
        events.append((kind, payload))

    asyncio.run(quick_answer.native(question, receive))
    assert len(seen) == 1 and not seen[0].exists()
    assert events[0][0] == "quick_answer" and events[0][1]["turn"] == question.turn
    asyncio.run(quick_answer.native(question.model_copy(update={"text": "Move it"}), receive))
    assert len(seen) == len(events) == 1
