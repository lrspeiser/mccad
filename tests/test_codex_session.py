"""Exercise the Agent protocol without credentials, network or model requests."""

import asyncio
import json
from uuid import uuid4

import pytest

from mccad import codex_session as agent
from mccad.chat_tools import profile, turn_path
from mccad.codex_chat import cli_arguments
from mccad.desktop_chat import Prompt
from mccad.packages import save


def prompt(**kwargs):
    return Prompt(
        action="prompt",
        text="Revise my idea",
        provider="codex",
        turn=uuid4().hex,
        context={"project": "a-design"},
        agent_mode=True,
        history=[{"role": "user", "content": "Earlier question"}],
        **kwargs,
    )


class Stub:
    """Answer the same JSONL requests as the local app-server."""

    def __init__(self):
        self.stdin = self
        self.stdout = asyncio.StreamReader()
        self.thread = str(uuid4())
        self.packets = []
        self.returncode = None

    def send(self, **value):
        self.stdout.feed_data(json.dumps(value).encode() + b"\n")

    def write(self, packet):
        data = json.loads(packet)
        self.packets.append(data)
        method = data.get("method")
        if not method or method == "initialized":
            return
        params = data["params"]
        result = {}
        if method == "account/read":
            result = {"account": {"email": "test@example.invalid", "type": "chatgpt"}}
        if method == "config/read":
            result = {"config": {"mcp_servers": {"unrelated": {}}}}
        if method.startswith("thread/"):
            self.thread = params.get("threadId", self.thread)
            result = {"thread": {"id": self.thread}}
        if method == "turn/start":
            result = {"turn": {"id": "active"}}
        self.send(id=data["id"], result=result)
        if method == "turn/start":
            self.send(id=501, method="item/commandExecution/requestApproval", params={})
            self.send(id=502, method="item/permissions/requestApproval", params={})
            self.send(id=503, method="mcpServer/elicitation/request", params={})
            for thread, turn, phase, key, text in [
                ("other", "active", "final_answer", "a", "wrong project"),
                (self.thread, "old", "final_answer", "a", "wrong turn"),
                (self.thread, "active", "commentary", "a", "Planning"),
                (self.thread, "active", "commentary", "b", "Checking"),
                (self.thread, "active", "commentary", "a", "Planning"),
                (self.thread, "active", "final_answer", "c", "Done"),
            ]:
                self.send(
                    method="item/completed",
                    params={
                        "threadId": thread,
                        "turnId": turn,
                        "item": {"type": "agentMessage", "id": key, "text": text, "phase": phase},
                    },
                )
            self.send(
                method="turn/completed",
                params={"threadId": self.thread, "turn": {"id": "active", "status": "completed"}},
            )

    async def drain(self):
        pass

    def close(self):
        self.returncode = 0

    async def wait(self):
        return 0


@pytest.mark.parametrize("research", [True, False])
def test_resume_rebinds_mcp_and_filters_events(monkeypatch, tmp_path, research):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("OUTPACE_COMPONENT_CACHE", str(tmp_path / "packs"))
    calls = []
    events = []

    async def start(binary, *flags, **kwargs):
        child = Stub()
        calls.append((child, flags, kwargs))
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)

    def run(req):
        path = turn_path(req.turn)
        path.mkdir(parents=True)
        cfg = cli_arguments(path, req.turn, "example", tmp_path, session=True)
        asyncio.run(
            agent.run_session(
                req,
                path,
                "codex",
                {"MCCAD_OUT": "bogus"},
                cfg,
                None,
                lambda name, **args: events.append((name, args)),
            )
        )
        return path

    one = prompt(research=research)
    path = run(one)
    assert "test@example.invalid" not in (path / "agent-session.json").read_text()
    two = prompt(agent_link=one.turn, continued_turn=True, research=research)
    run(two)
    for index, (child, flags, kwargs) in enumerate(calls):
        req = [one, two][index]
        assert child.returncode == 0 and kwargs["cwd"] == turn_path(req.turn) / "scratch"
        assert kwargs["env"] == {} and "features.apps=false" in flags
        assert "memories.use_memories=false" in flags
        packets = {p.get("method"): p.get("params") for p in child.packets}
        method = "thread/resume" if index else "thread/start"
        servers = packets[method]["config"]["mcp_servers"]
        developer = packets[method]["developerInstructions"]
        assert (agent.design_research.GUIDANCE in developer) == research
        assert ("share_design_finding" in servers["mccad"]["enabled_tools"]) == research
        assert servers["mccad"]["env"]["OUTPACE_COMPONENT_CACHE"] == str(tmp_path / "packs")
        assert req.text not in developer
        assert req.text in packets["turn/start"]["input"][0]["text"]
        assert 'web_search="{}"'.format("live" if research else "disabled") in flags
        assert servers["unrelated"] == {"enabled": False}
        assert servers["mccad"]["args"] == ["--chat-mcp", req.turn]
        assert (
            servers["mccad"]["required"]
            and "show_interactive_view" in servers["mccad"]["enabled_tools"]
        )
        assert ("Earlier question" in packets["turn/start"]["input"][0]["text"]) == (index == 0)
        answers = {p["id"]: p["result"] for p in child.packets if "result" in p}
        assert answers[501]["decision"] == "decline" and not answers[502]["permissions"]
        assert answers[503]["action"] == "decline"
    assert calls[0][0].thread == calls[1][0].thread
    assert [a["resumed"] for e, a in events if e == "agent_session"] == [False, True]
    assert [a["text"] for e, a in events if e == "delta"] == ["Done", "Done"]
    assert [a["text"] for e, a in events if e == "agent_update"] == ["Planning", "Checking"] * 2


def test_only_completed_public_updates_are_forwarded_in_full():
    events = []

    def emit(event, **kw):
        events.append((event, kw))

    text = "Checking dimensions. " * 25 + "\nLast line."
    item = {"type": "agentMessage", "phase": "commentary", "text": text}
    agent.item_event("item/started", item, emit)
    agent.item_event("item/completed", {**item, "type": "reasoning"}, emit)
    agent.item_event("item/completed", item, emit)
    assert events == [("agent_update", {"text": text})]


def test_only_successful_outputs_reach_the_conversation():
    events = []

    def emit(event, **kw):
        if event in {"workflow_review", "brief_checks", "brief"}:
            events.append((event, kw))

    item = {
        "id": "public",
        "type": "mcpToolCall",
        "server": "mccad",
        "tool": "set_workflow_review",
        "result": {"structuredContent": {"version": 2, "directions": ["Fold", "Slide"]}},
    }
    agent.item_event("item/started", item, emit)
    agent.item_event("item/completed", {**item, "status": "failed"}, emit)
    agent.item_event("item/completed", {**item, "tool": "read_project_workflow"}, emit)
    assert not events
    agent.item_event("item/completed", item, emit)
    item.update(tool="set_brief_checks", result={"structuredContent": {"labels": ["Travel"]}})
    agent.item_event("item/completed", item, emit)
    assert events == [
        ("workflow_review", {"version": 2, "directions": ["Fold", "Slide"]}),
        ("brief_checks", {"labels": ["Travel"]}),
    ]


def test_project_and_identity_boundaries(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    with pytest.raises(ValueError, match="Sign in"):
        agent.identity({"account": {"type": "apiKey"}})
    link = uuid4().hex
    path = turn_path(link)
    path.mkdir(parents=True)
    req = prompt(agent_link=link)
    with pytest.raises(ValueError, match="new thread"):
        agent.previous(req, "identity")
    row = {
        "project": req.context.project,
        "branch": "main",
        "account": "identity",
        "personal": False,
        "thread": str(uuid4()),
    }
    save(path, "agent-session.json", row)
    assert agent.previous(req, "identity") == row["thread"]
    assert agent.previous(prompt(agent_link=link, personal_context=True), "identity") is None
    for key in ["project", "branch", "thread", "account"]:
        save(path, "agent-session.json", {**row, key: "invalid"})
        with pytest.raises(ValueError, match="new thread"):
            agent.previous(req, "identity")


def test_illustrations_are_agent_only(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    req = prompt()
    path = turn_path(req.turn)
    path.mkdir(parents=True)
    save(path, "context.json", req.context.model_dump())
    tool = "show_interactive_view"
    assert tool not in {t.name for t in asyncio.run(profile(path).list_tools())}
    save(path, "agent-mode.json", {"version": 1})
    server = profile(path)
    assert tool in {t.name for t in asyncio.run(server.list_tools())}
    view = {"title": "Context", "html": "<svg></svg>"}
    _, result = asyncio.run(server.call_tool(tool, view))
    assert result == view
    with pytest.raises(Exception, match="64 KiB"):
        asyncio.run(server.call_tool(tool, {**view, "html": "日" * 30000}))
    events = []

    def emit(name, **args):
        events.append((name, args))

    item = {
        "type": "mcpToolCall",
        "tool": tool,
        "server": "mccad",
        "id": "1",
        "result": {"structuredContent": result},
        "status": "completed",
    }
    agent.item_event("item/completed", item, emit)
    agent.item_event("item/completed", {**item, "server": "foreign"}, emit)
    agent.item_event("item/completed", {**item, "status": "failed"}, emit)
    assert [a for e, a in events if e == "agent_visual"] == [view]


def test_environment_across_agent_guided_and_resumed_turns():
    from mccad.chat_agent import ENVIRONMENT_GUIDANCE, instructions
    from mccad.chat_tools import Canvas

    assert ENVIRONMENT_GUIDANCE in agent.SYSTEM
    request = prompt(continued_turn=True)
    for task in (None, "discover", "concepts", "draft"):
        request.context = request.context.model_copy(update={"goal_task": task})
        assert ENVIRONMENT_GUIDANCE in instructions(request)
    viewport = {
        "scene_contents": {
            "product_count": 3,
            "elements": [{"name": "rack", "visible_count": 0, "hidden": ["post"]}],
        },
        "placement_preview": {"visual_only": True, "verified": False},
    }
    request.context = request.context.model_copy(
        update={
            "goal_task": None,
            "discussion_topic": "environment",
            "canvas": Canvas(editor="design", panel="environment", visible={"viewport": viewport}),
        }
    )
    text = agent.message(request, None, resuming=True)[0]["text"]
    assert '"hidden": ["post"]' in text and '"verified": false' in text


def test_resumed_project_prioritizes_active_discussion():
    request = prompt(continued_turn=True)
    request.context = request.context.model_copy(update={"discussion_topic": "simulate"})
    text = agent.message(request, None, resuming=True)[0]["text"]
    assert '"discussion_topic": "simulate"' in text
    assert "Earlier question" in text
    assert text.endswith(request.text)


def test_source_review_in_fresh_and_resumed_chats():
    from mccad.chat_agent import SOURCE_GUIDANCE, instructions

    assert SOURCE_GUIDANCE in agent.SYSTEM
    assert "purpose" in SOURCE_GUIDANCE and "first use" in SOURCE_GUIDANCE
    for resume in (True, False):
        request = prompt(continued_turn=resume)
        request.context = request.context.model_copy(update={"source_review": True})
        assert SOURCE_GUIDANCE in instructions(request)
        assert '"source_review": true' in agent.message(request, None, resume)[0]["text"]
