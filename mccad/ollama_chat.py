"""Stream an installed local model and dispatch its calls to the scoped MCP session."""

import json

import httpx

from .chat_agent import MAX_CALLS_PER_ROUND, MAX_ROUNDS, call_tool, instructions


async def response(client, payload, emit):
    message = {"role": "assistant", "content": "", "tool_calls": []}
    done = False
    async with client.stream("POST", "/api/chat", json=payload) as stream:
        stream.raise_for_status()
        async for line in stream.aiter_lines():
            if not line:
                continue
            event = json.loads(line)
            if event.get("error"):
                raise ValueError("The local model could not complete the turn.")
            chunk = event.get("message", {})
            if text := chunk.get("content"):
                message["content"] += text
                emit("delta", text=text)
            if thought := chunk.get("thinking"):
                message["thinking"] = message.get("thinking", "") + thought
            message["tool_calls"].extend(chunk.get("tool_calls", []))
            if event.get("done"):
                done = True
    if not done:
        raise ValueError("The local model disconnected before finishing.")
    return message


async def ollama_turn(request, session, emit):
    model = request.model
    if not model:
        raise ValueError("Enter the Ollama model installed on this Mac.")
    messages = [
        {"role": "system", "content": instructions(request)},
        *(item.model_dump() for item in request.history),
        {"role": "user", "content": request.text},
    ]
    available = (await session.list_tools()).tools
    tools = [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.inputSchema,
            },
        }
        for tool in available
    ]

    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:11434",
        trust_env=False,
        timeout=httpx.Timeout(180.0, connect=3.0),
    ) as client:
        try:
            listed = await client.get("/api/tags")
            listed.raise_for_status()
            local = [
                item.get("name")
                for item in listed.json().get("models", [])
                if item.get("size", 0) > 0
                and not item.get("remote_host")
                and not item.get("remote_model")
            ]
            if model not in local:
                raise ValueError(
                    f"Ollama cannot find {model}. Install it with: ollama pull {model}"
                )
            for _ in range(MAX_ROUNDS):
                emit("status", text=f"Ollama · Waiting for {model}")
                reply = await response(
                    client,
                    {
                        "model": model,
                        "messages": messages,
                        "tools": tools,
                        "stream": True,
                        "think": False,
                        "options": {"temperature": 0, "num_predict": 1400},
                    },
                    emit,
                )
                messages.append(reply)
                calls = reply["tool_calls"]
                if not calls:
                    return
                if len(calls) > MAX_CALLS_PER_ROUND:
                    raise ValueError("The local model requested too many simultaneous tools.")
                for call in calls:
                    function = call["function"]
                    name = function["name"]
                    result = await call_tool(session, name, function["arguments"], emit)
                    messages.append(
                        {"role": "tool", "tool_name": name, "content": json.dumps(result)}
                    )
        except httpx.RequestError as exc:
            raise ValueError(
                "Could not reach Ollama on this Mac. Open Ollama and send again."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"Ollama returned HTTP {exc.response.status_code}.") from exc
    raise ValueError("The local model reached the CAD tool limit for this turn.")
