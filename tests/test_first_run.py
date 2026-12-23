import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from desktop.transfer_preview import workspace
from mccad import first_run


def check(folder, name, code="123456abcdef"):
    params = SimpleNamespace(clientInfo=SimpleNamespace(name=name))
    ctx = SimpleNamespace(session=SimpleNamespace(client_params=params))
    with workspace(folder):
        return asyncio.run(first_run.outpace_connect(code, ctx))


def prepare(folder, client, seconds=120):
    desktop = folder / "desktop"
    desktop.mkdir(exist_ok=True)
    request = {"code": "123456abcdef", "client": client, "expires": time.time() + seconds}
    (desktop / "connection-request.json").write_text(json.dumps(request))
    return desktop / "connection-123456abcdef.json"


@pytest.mark.parametrize(
    "client,name",
    [("codex", "codex-mcp-client"), ("claude", "claude-code"), ("gemini", "antigravity-client")],
)
def test_answer_from_chosen_client_only(tmp_path, client, name):
    proof = prepare(tmp_path, client)
    with pytest.raises(ValueError, match="selected"):
        check(tmp_path, "unrelated")
    with pytest.raises(ValueError, match="latest"):
        check(tmp_path, name, "abcdefabcdef")
    assert not proof.exists()
    assert check(tmp_path, name)["connected"]
    assert json.loads(proof.read_text()) == {"client": client, "code": "123456abcdef"}
    (proof.parent / "connection-request.json").unlink()
    with pytest.raises(ValueError, match="latest"):
        check(tmp_path, name)


@pytest.mark.parametrize("seconds", [-1, 10000])
def test_expired_or_invalid(tmp_path, seconds):
    proof = prepare(tmp_path, "claude", seconds)
    with pytest.raises(ValueError):
        check(tmp_path, "claude-code")
    assert not proof.exists()


def test_native_requires_sign_in_and_rechecks_selection(tmp_path, monkeypatch):
    proof = prepare(tmp_path, "native")

    async def signed_out():
        raise ValueError("Sign in")

    monkeypatch.setattr(first_run, "signed_in_cli", signed_out)
    with pytest.raises(ValueError, match="Sign in"):
        check(tmp_path, "Outpace Desktop")
    assert not proof.exists()

    async def changed():
        prepare(tmp_path, "claude")

    monkeypatch.setattr(first_run, "signed_in_cli", changed)
    with pytest.raises(ValueError, match="changed"):
        check(tmp_path, "Outpace Desktop")
    assert not proof.exists()

    async def success():
        return "codex", {}

    prepare(tmp_path, "native")
    monkeypatch.setattr(first_run, "signed_in_cli", success)
    assert check(tmp_path, "Outpace Desktop")["connected"]
    assert proof.exists()
