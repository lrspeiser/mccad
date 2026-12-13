import asyncio
import base64
import hashlib
import json
import sys
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import cadquery as cq
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.chatgpt_account import (
    ISSUER,
    JWKS,
    RESOURCE,
    REVOKE,
    SCOPES,
    TOKEN,
    AccountStore,
    active_account,
    authorize,
    callback_result,
    disconnect,
    identity,
    models,
)
from mccad.chatgpt_chat import response, turn
from mccad.desktop_chat import Prompt
from mccad.revisions import Missing, Read, read
from tests.test_desktop_chat import run_chat


def test_chatgpt_actions_require_eligible_pilot(monkeypatch, tmp_path):
    monkeypatch.delenv("MCCAD_CHATGPT_LOCAL_PILOT", raising=False)
    monkeypatch.setenv("MCCAD_CHATGPT_ACCOUNT_DIR", str(tmp_path / "accounts"))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "output"))
    assert "private local pilot" in run_chat({"action": "chatgpt_connect"})[0]["text"]
    assert (
        "private local pilot"
        in run_chat(
            {
                "action": "prompt",
                "provider": "chatgpt",
                "text": "Make a bracket.",
                "turn": uuid4().hex,
                "context": {"project": "pilot-gate"},
            }
        )[0]["text"]
    )
    assert not list(tmp_path.iterdir())


def test_callback_rejects_wrong_state_and_client():
    assert callback_result("/auth/callback?state=wrong&code=code", "expected", "issued") is None
    assert callback_result("/auth/callback?state=s&state=s&code=code", "s", "issued") is None
    assert callback_result("/other?state=s&code=code", "s", "issued") is None
    with pytest.raises(ValueError, match="incomplete"):
        callback_result("/auth/callback?state=s&code=code&client_id=wrong", "s", "issued")
    with pytest.raises(ValueError, match="declined"):
        callback_result("/auth/callback?state=s&error=access_denied", "s", None)


def test_plan_registration_refresh_and_revoke(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True) | {"kid": "test"}
    store = AccountStore(tmp_path / "credentials")
    request_params = {}
    browser = None
    absent_scope = False

    def sign_in(event, **payload):
        nonlocal browser
        assert event == "auth_url"
        endpoint = urlsplit(payload["url"])
        assert endpoint.scheme == "https" and endpoint.hostname == "auth.openai.com"
        assert endpoint.path == "/api/accounts/authorize"
        params = {key: values[0] for key, values in parse_qs(endpoint.query).items()}
        request_params.update(params)
        assert params["resource"] == RESOURCE and params["scope"] == SCOPES
        redirect = urlsplit(params["redirect_uri"])
        assert redirect.hostname == "127.0.0.1" and redirect.path == "/auth/callback"
        assert params["code_challenge_method"] == "S256"
        if params["client_id"] == "dynamic_agent_client":
            assert params["agent_name_hint"] == "McCAD"
        else:
            assert params["client_id"] == "oaiapp_test" and "agent_name_hint" not in params

        async def deliver():
            async with httpx.AsyncClient(trust_env=False) as local:
                bad = await local.get(
                    params["redirect_uri"], params={"state": "wrong", "code": "c"}
                )
                assert bad.status_code == 400
                query = {"state": params["state"], "code": "code", "client_id": "oaiapp_test"}
                if params["client_id"] != "dynamic_agent_client":
                    del query["client_id"]
                assert (await local.get(params["redirect_uri"], params=query)).status_code == 200

        browser = asyncio.create_task(deliver())

    def claims(**overrides):
        return {
            "sub": "test-account",
            "iss": ISSUER,
            "aud": "oaiapp_test",
            "exp": int(time.time()) + 300,
            "email": "cad@example.test",
            "email_verified": True,
            "nonce": request_params["nonce"],
        } | overrides

    def mock(request):
        assert request.url.host in {"auth.openai.com", "api.openai.com"}
        if str(request.url) == JWKS:
            return httpx.Response(200, json={"keys": [jwk]})
        if str(request.url) == f"{RESOURCE}/models":
            assert request.headers["Authorization"] == "Bearer initial"
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"visibility": "list", "slug": "plan-model", "display_name": "Plan Model"},
                        {"visibility": "hidden", "slug": "hidden", "display_name": "Hidden"},
                    ]
                },
            )
        data = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        assert data["client_id"] == "oaiapp_test"
        if str(request.url) == REVOKE:
            assert data == {
                "client_id": "oaiapp_test",
                "token": "rotated",
                "token_type_hint": "refresh_token",
            }
            return httpx.Response(200)
        assert str(request.url) == TOKEN and data["resource"] == RESOURCE
        if data["grant_type"] == "refresh_token":
            assert data["refresh_token"] == "refresh" and "scope" not in data
            return httpx.Response(
                200,
                json={
                    "access_token": "refreshed",
                    "refresh_token": "rotated",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                },
            )
        assert data["grant_type"] == "authorization_code" and data["code"] == "code"
        assert data["redirect_uri"] == request_params["redirect_uri"]
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(data["code_verifier"].encode()).digest()
        )
        assert challenge.decode().rstrip("=") == request_params["code_challenge"]
        token = jwt.encode(claims(), key, algorithm="RS256", headers={"kid": "test"})
        return httpx.Response(
            200,
            json={
                "scope": "openid email" if absent_scope else SCOPES,
                "id_token": token,
                "access_token": "initial",
                "refresh_token": "refresh",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )

    async def exercise():
        nonlocal absent_scope
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            with store.locked():
                account = await authorize(client, store, sign_in)
                await browser
                assert account["email"] == "cad@example.test"
                assert await models(client, account) == [
                    {"id": "plan-model", "title": "Plan Model"}
                ]
                first_host = request_params["ext_agent_host_id"]
                assert (store.directory / "account.json").stat().st_mode & 0o777 == 0o600
                with pytest.raises(ValueError, match="Another McCAD window"), store.locked():
                    pass
                for override in ({"nonce": "wrong"}, {"aud": "wrong"}, {"exp": 0}):
                    bad = jwt.encode(
                        claims(**override), key, algorithm="RS256", headers={"kid": "test"}
                    )
                    with pytest.raises(ValueError, match="Could not verify"):
                        await identity(client, bad, account["client_id"], request_params["nonce"])
                store.write("account.json", account | {"expires_at": 0})
                renewed = await active_account(client, store)
                assert renewed["access_token"] == "refreshed"
                assert store.read("account.json")["refresh_token"] == "rotated"
                assert await disconnect(client, store)
                assert await active_account(client, store) is None
                assert "id_token" not in store.read("account.json")
                absent_scope = True
                request_params.clear()
                with pytest.raises(ValueError, match="permission was not granted"):
                    await authorize(client, store, sign_in)
                await browser
                assert request_params["ext_agent_host_id"] == first_host
                with pytest.raises(ValueError, match="permission was not granted"):
                    await active_account(client, store)

    asyncio.run(exercise())


def stream(*events):
    return httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        text="".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events),
    )


def test_chatgpt_quota_and_early_stream_end():
    examples = [
        (
            stream(
                {
                    "type": "response.failed",
                    "response": {
                        "error": {"code": "subscription_sharing_usage_limit_exceeded"},
                    },
                }
            ),
            "usage limit reached",
        ),
        (stream({"type": "response.output_text.delta", "delta": "unfinished"}), "before the turn"),
        (
            httpx.Response(403, json={"error": {"message": "sensitive fixture"}}),
            "authorization failed",
        ),
        (stream({"type": "response.incomplete"}), "incomplete response"),
    ]

    async def exercise():
        for reply, detail in examples:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _, reply=reply: reply)
            ) as client:
                with pytest.raises(ValueError, match=detail):
                    await response(client, {}, {}, lambda *_, **__: None)

    asyncio.run(exercise())


def test_streamed_plan_tools_create_checked_step(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    prompt = Prompt(
        action="prompt",
        provider="chatgpt",
        turn=uuid4().hex,
        model="plan-model",
        context={"project": "plan-cad"},
        text="Design a bearing plate",
    )
    folder = tmp_path / "desktop" / "chats" / prompt.turn
    folder.mkdir(parents=True)
    (folder / "context.json").write_text(prompt.context.model_dump_json())
    arguments = {
        "width_mm": 80,
        "depth_mm": 45,
        "thickness_mm": 12,
        "hole_mm": 6,
        "label": "Bearing test plate",
    }
    calls = [
        {"type": "function_call", "name": "apply", "call_id": "ungranted", "arguments": "{}"},
        {
            "type": "function_call",
            "name": "plate_preview",
            "call_id": "plate",
            "arguments": json.dumps(arguments),
        },
    ]
    reasoning = {
        "type": "reasoning",
        "id": "rs_example",
        "encrypted_content": "opaque",
        "summary": [],
    }
    requests = 0

    def mock(request):
        nonlocal requests
        assert str(request.url) == f"{RESOURCE}/responses"
        assert request.headers["Authorization"] == "Bearer test-plan-token"
        data = json.loads(request.content)
        assert data["store"] is False and data["stream"] is True
        assert "previous_response_id" not in data
        assert "plan-cad" in data["instructions"] and data["model"] == "plan-model"
        assert {tool["name"] for tool in data["tools"]} == {
            "plate_preview",
            "change_preview",
            "revision_read",
            "design_schema",
            "model_tree",
            "feature_plan",
            "assembly_tree",
            "assembly_solve",
            "sketch_solve",
        }
        requests += 1
        if requests == 1:
            return stream(
                {"type": "response.completed", "response": {"output": [reasoning, *calls]}}
            )
        assert reasoning in data["input"]
        tool_outputs = {
            item["call_id"]: json.loads(item["output"])
            for item in data["input"]
            if item.get("type") == "function_call_output"
        }
        assert "error" in tool_outputs["ungranted"]
        assert tool_outputs["plate"]["ready"] and "handle" not in tool_outputs["plate"]
        return stream(
            {"type": "response.output_text.delta", "delta": "The test plate is ready."},
            {"type": "response.completed", "response": {"output": []}},
        )

    events = []

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "mccad.chat_tools",
                prompt.turn,
            ],
            env={"MCCAD_OUT": str(tmp_path)},
        )
        async with (
            stdio_client(params) as channel,
            ClientSession(*channel) as session,
            httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client,
        ):
            await session.initialize()
            await turn(
                client,
                {"access_token": "test-plan-token"},
                prompt,
                session,
                lambda event, **payload: events.append({"event": event, **payload}),
            )

    asyncio.run(exercise())
    assert requests == 2 and events[-1]["text"] == "The test plate is ready."
    option = next(event["option"] for event in events if event["event"] == "option")
    assert option["ready"]
    with pytest.raises(Missing):
        read(Read(project="plan-cad"))
    applied = run_chat({"action": "apply", "turn": prompt.turn, "option": option["id"]})
    identifier = next(event["run"] for event in applied if event["event"] == "published")
    solid = (
        cq.importers.importStep(str(tmp_path / "v2" / identifier / "assembly.step")).solids().val()
    )
    assert solid.BoundingBox().zlen == pytest.approx(12)
    assert solid.isValid()
