"""No credentials or network required for these installer and Agent checks."""

import asyncio
import io
import json
import subprocess
import tarfile
from uuid import uuid4

import pytest

from desktop.transfer_preview import workspace
from mccad import client_chat
from mccad import provider_setup as setup
from mccad.chat_tools import profile, turn_path
from mccad.desktop_chat import Prompt


@pytest.mark.parametrize("provider", ["codex", "claude", "gemini"])
def test_signed_components_before_install(monkeypatch, tmp_path, provider):
    monkeypatch.setattr(setup.sys, "platform", "darwin")
    monkeypatch.setattr(setup.platform, "machine", lambda: "arm64")
    monkeypatch.setenv("HOME", str(tmp_path))
    client = setup.CLIENTS[provider]
    files = list(setup.components(client))
    if provider == "codex":
        assert {c.program for c in files} == {"codex", "codex-code-mode-host", "codex-exec-server"}

    def fetch(c, destination):
        if not c.member:
            destination.write_bytes(b"binary")
            return
        with tarfile.open(destination, "w:gz") as package:
            for f in files:
                info = tarfile.TarInfo(f.member)
                info.size = 6
                package.addfile(info, io.BytesIO(b"binary"))

    def reject(path, c):
        if c == client:
            raise ValueError("unverified")

    monkeypatch.setattr(setup, "fetch", fetch)
    monkeypatch.setattr(setup, "signature", reject)
    with pytest.raises(ValueError, match="unverified"):
        setup.install(client)
    assert not any(setup.managed(client).parent.iterdir())
    verified = []
    monkeypatch.setattr(setup, "signature", lambda path, c: verified.append(path.name))
    result = setup.install(client)
    assert verified == [c.program for c in files]
    assert result.read_bytes() == b"binary" and setup.find(provider) == result
    assert str(result).startswith(str(tmp_path))


def test_digest_mismatch_aborts_before_extract(tmp_path, monkeypatch):
    from contextlib import contextmanager

    import httpx

    @contextmanager
    def corrupt(method, url, **_):
        yield httpx.Response(200, request=httpx.Request(method, url), content=b"wrong")

    monkeypatch.setattr(setup.httpx, "stream", corrupt)
    with pytest.raises(ValueError, match="match the release"):
        setup.fetch(setup.CLIENTS["codex"], tmp_path / "download")


@pytest.mark.parametrize(
    "provider,output,state",
    [
        ("codex", "Logged in using ChatGPT", "ready"),
        ("codex", "Logged in using an API key", "api"),
        ("claude", '{"loggedIn":true,"email":"design@example.com"}', "ready"),
        ("claude", '{"loggedIn":false}', "signedOut"),
        ("gemini", "Signed in as design@example.com", "ready"),
    ],
)
def test_account_probe_does_not_return_personal_info(monkeypatch, provider, output, state):
    monkeypatch.setattr(setup, "find", lambda _: "/test/client")
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 0, output.encode(), b"")
    )
    assert setup.inspect_client(provider) == {"state": state, "path": "/test/client"}
    status, identity = setup.account(provider, "/test/client")
    assert status == state and (identity is None or len(identity) == 64)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_scoped_resume_and_fresh_tools(tmp_path, monkeypatch, provider):
    turn = uuid4().hex
    req = Prompt(
        action="prompt",
        provider=provider,
        turn=uuid4().hex,
        agent_link=turn,
        agent_mode=True,
        context={"project": "desk"},
        text="Can we make that wider?",
    )
    monkeypatch.setattr(client_chat, "locate", lambda name: name)
    with workspace(tmp_path):
        path = turn_path(turn)
        path.mkdir(parents=True)
        scope = client_chat.project_session(req, "uid")
        assert "thread" not in scope
        saved = {**scope, "thread": str(uuid4())}
        record = path / "client-session.json"
        record.write_text(json.dumps(saved))
        assert client_chat.project_session(req, "uid") == saved
        assert client_chat.project_session(req, None) is None
        assert "thread" not in client_chat.project_session(req, "different")
        for key, value in [
            ("branch", "other"),
            ("project", "other"),
            ("provider", "other"),
            ("research", False),
            ("thread", "latest"),
            ("work", "../other"),
        ]:
            record.write_text(json.dumps({**saved, key: value}))
            assert "thread" not in client_chat.project_session(req, "uid")
        for marker in ["first", "second"]:
            with client_chat.client_workspace(scope, path) as folder:
                config = folder / ".agents/mcp_config.json"
                assert not config.exists()
                args = client_chat.command(
                    provider, folder, {"command": marker}, ["revision_read"], session=saved
                )
                assert saved["thread"] in args and "--continue" not in args
                if provider == "claude":
                    assert "--resume" in args and "--no-session-persistence" not in args
                    assert marker in args[args.index("--mcp-config") + 1]
                    assert args[args.index("--tools") + 1] == ""
                else:
                    assert "--conversation" in args and marker in config.read_text()
                    assert "--dangerously-skip-permissions" not in args
                with (
                    pytest.raises(ValueError, match="already answering"),
                    client_chat.client_workspace(scope, path),
                ):
                    pass
            assert not config.exists()


def test_chat_shows_research_and_illustrations_inline(tmp_path, monkeypatch):
    turn = uuid4().hex
    with workspace(tmp_path):
        path = turn_path(turn)
        path.mkdir(parents=True)
        (path / "context.json").write_text('{"project":"stand"}')
        (path / "agent-mode.json").write_text('{"version":1,"parallel_design":false}')
        monkeypatch.setenv("OUTPACE_CHAT_EVENTS", turn)
        server = profile(path)
        asyncio.run(
            server.call_tool(
                "share_design_finding",
                {
                    "title": "A folding stand",
                    "finding": "Check the hinge.",
                    "source": "https://example.com/stand",
                },
            )
        )
        asyncio.run(server.call_tool("show_interactive_view", {"title": "Hinge", "html": "<svg/>"}))
        rows = [
            json.loads(f.read_bytes())[0] for f in sorted((path / "client-events").glob("*.json"))
        ]
        events = {r["event"]: r for r in rows}
        assert events["agent_visual"]["html"] == "<svg/>"
        assert events["research_finding"]["card"]["title"] == "A folding stand"
        assert events["research_finding"]["key"] == events["result_published"]["call_id"]
