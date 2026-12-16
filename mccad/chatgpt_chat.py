"""Stream a plan-authorized Responses turn through the project-pinned MCP profile."""

import json

import httpx

from .chat_agent import MAX_CALLS_PER_ROUND, MAX_ROUNDS, call_tool, instructions
from .chatgpt_account import RESOURCE, AccountStore, active_account, bearer, require_pilot


def inference_error(code, status=None):
    if code == "subscription_sharing_usage_limit_exceeded" or status == 429:
        return ValueError("ChatGPT plan usage limit reached. Review usage in ChatGPT Settings.")
    if code == "subscription_sharing_usage_unavailable":
        return ValueError("ChatGPT plan usage is unavailable. Review access in ChatGPT Settings.")
    if status in {401, 403}:
        return ValueError("ChatGPT plan authorization failed. Reconnect the account in CAD Chat.")
    detail = f" (HTTP {status})" if status else ""
    return ValueError(f"The ChatGPT plan could not complete this turn{detail}.")


async def response(client, headers, payload, emit):
    async with client.stream(
        "POST", f"{RESOURCE}/responses", headers=headers, json=payload
    ) as stream:
        if not stream.is_success:
            try:
                data = json.loads(await stream.aread())
                code = data.get("error", {}).get("code")
            except (ValueError, AttributeError):
                code = None
            raise inference_error(code, stream.status_code)
        lines = []
        async for line in stream.aiter_lines():
            if line.startswith("data:"):
                lines.append(line[5:].removeprefix(" "))
            if line or not lines:
                continue
            data, lines = "\n".join(lines), []
            if data == "[DONE]":
                break
            event = json.loads(data)
            kind = event.get("type")
            if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
                emit("delta", text=event["delta"])
            elif kind == "response.completed":
                return event["response"]["output"]
            elif kind in {"response.failed", "error"}:
                failure = event.get("response", {}).get("error") or event
                raise inference_error(failure.get("code"))
            elif kind == "response.incomplete":
                raise ValueError("ChatGPT returned an incomplete response.")
    raise ValueError("The ChatGPT connection ended before the turn was complete.")


async def turn(client, account, request, session, emit):
    tool_list = (await session.list_tools()).tools
    payload = {
        "model": request.model,
        "instructions": instructions(request),
        "input": [
            *(item.model_dump() for item in request.history),
            {"role": "user", "content": request.text},
        ],
        "tools": [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.inputSchema,
                "strict": False,
            }
            for tool in tool_list
        ],
        "store": False,
        "stream": True,
        "max_output_tokens": 4000,
    }
    if getattr(request.context, "sketch", None):
        import base64

        from .sketch_chat import reference

        ink, image = reference(request.context)
        from .whiteboard import describe

        mode = "Marked model view" if ink["viewed_run"] else "Blank canvas sketch"
        if board := describe(ink):
            mode = json.dumps(board, ensure_ascii=False)
        payload["input"][-1]["content"] = [
            {"type": "input_text", "text": mode + "\n" + request.text},
            {
                "type": "input_image",
                "image_url": "data:image/png;base64,"
                + base64.b64encode(image.read_bytes()).decode("ascii"),
            },
        ]
    for _ in range(MAX_ROUNDS):
        emit("status", text="Waiting for ChatGPT")
        output = await response(client, bearer(account), payload, emit)
        calls = [item for item in output if item.get("type") == "function_call"]
        if not calls:
            return
        if len(calls) > MAX_CALLS_PER_ROUND:
            raise ValueError("ChatGPT requested too many simultaneous CAD tools.")
        payload["input"].extend(output)
        for call in calls:
            try:
                arguments = json.loads(call["arguments"])
            except (TypeError, ValueError):
                arguments = None
            result = await call_tool(session, call["name"], arguments, emit)
            payload["input"].append(
                {
                    "type": "function_call_output",
                    "call_id": call["call_id"],
                    "output": json.dumps(result),
                }
            )
    raise ValueError("ChatGPT reached the CAD tool limit for this turn.")


async def chatgpt_turn(request, session, emit):
    require_pilot()
    if not request.model:
        raise ValueError("Choose a model from your ChatGPT plan.")
    store = AccountStore()
    async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10), trust_env=False) as client:
        try:
            with store.locked():
                account = await active_account(client, store)
            if not account:
                raise ValueError("Continue with ChatGPT before sending a message.")
            await turn(client, account, request, session, emit)
        except httpx.RequestError as exc:
            raise ValueError("Could not reach ChatGPT for this CAD turn.") from exc
        except (TypeError, KeyError, json.JSONDecodeError) as exc:
            raise ValueError("ChatGPT returned an unreadable reply.") from exc
