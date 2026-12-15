"""Stream an installed local model and dispatch its calls to the scoped MCP session."""

import json

import httpx

from .chat_agent import MAX_CALLS_PER_ROUND, MAX_ROUNDS, PREVIEW_TOOLS, call_tool, instructions

# These are the schemas a local model needs most often. Avoid repeating the full
# feature-graph schema on every tool that accepts a pinned revision.
FULL_SCHEMAS = {"change_preview", "clarify_design", "sketch_solve"}


def tool_definition(tool):
    schema = tool.inputSchema
    if "$defs" in schema and tool.name not in FULL_SCHEMAS:
        schema = {
            "type": "object",
            "properties": {
                name: (
                    {"type": "object", "description": "Get its schema with cad_tool_schema."}
                    if '"$ref"' in json.dumps(definition)
                    else definition
                )
                for name, definition in schema.get("properties", {}).items()
            },
            "required": schema.get("required", []),
        }
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": schema,
        },
    }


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
            if thought := chunk.get("thinking"):
                message["thinking"] = message.get("thinking", "") + thought
            message["tool_calls"].extend(chunk.get("tool_calls", []))
            if event.get("done"):
                done = True
                emit(
                    "provider_result",
                    outcome=event.get("done_reason"),
                    prompt_tokens=event.get("prompt_eval_count"),
                    output_tokens=event.get("eval_count"),
                    tool_calls=len(message["tool_calls"]),
                )
    if not done:
        raise ValueError("The local model disconnected before finishing.")
    return message


async def ollama_turn(request, session, emit):
    model = request.model
    if not model:
        raise ValueError("Enter the Ollama model installed on this Mac.")
    messages = [
        {
            "role": "system",
            "content": (
                instructions(request)
                + "\nUse cad_tool_schema when a tool requests an object whose fields are not shown. "
                "After a successful checked preview, tell the user what changed and stop. "
                "After clarify_design succeeds, stop and let the user answer."
            ),
        },
        *(item.model_dump() for item in request.history),
        {"role": "user", "content": request.text},
    ]
    available = (await session.list_tools()).tools
    definitions = {tool.name: tool.inputSchema for tool in available}
    tools = [tool_definition(tool) for tool in available]
    tools.append(
        {
            "type": "function",
            "function": {
                "name": "cad_tool_schema",
                "description": "Look up the full parameter schema for one Outpace CAD tool.",
                "parameters": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"],
                },
            },
        }
    )
    results = {}
    staged = False
    retried_without_tools = False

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
                        "options": {"temperature": 0, "num_predict": 2400},
                    },
                    emit,
                )
                messages.append(reply)
                calls = reply["tool_calls"]
                if not calls:
                    if staged:
                        emit(
                            "delta",
                            text=reply["content"].strip()
                            or "The checked CAD preview is ready to review.",
                        )
                        return
                    if results and reply["content"].strip():
                        emit(
                            "delta",
                            text="No CAD preview was generated.\n\n" + reply["content"].strip(),
                        )
                        return
                    if not retried_without_tools:
                        retried_without_tools = True
                        messages = [
                            messages[0],
                            {
                                "role": "user",
                                "content": (
                                    request.text
                                    + "\nStart with a Outpace CAD tool call. Read the pinned "
                                    "revision for an edit or stage a checked preview for a new design. "
                                    "If an engineering decision is missing, call clarify_design."
                                ),
                            },
                        ]
                        continue
                    raise ValueError(f"Ollama model {model} finished without a CAD tool call.")
                if len(calls) > MAX_CALLS_PER_ROUND:
                    raise ValueError("The local model requested too many simultaneous tools.")
                all_repeated = True
                for call in calls:
                    function = call["function"]
                    name, arguments = function["name"], function["arguments"]
                    key = (name, json.dumps(arguments, sort_keys=True))
                    if key in results:
                        result = results[key]
                    else:
                        all_repeated = False
                        if name == "cad_tool_schema":
                            result = definitions.get(
                                arguments.get("name"), {"error": "Unknown CAD tool"}
                            )
                        else:
                            result = await call_tool(session, name, arguments, emit)
                        results[key] = result
                        if name == "clarify_design" and result.get("questions"):
                            return
                        staged |= name in PREVIEW_TOOLS and bool(result.get("id"))
                    messages.append(
                        {"role": "tool", "tool_name": name, "content": json.dumps(result)}
                    )
                if all_repeated and staged:
                    emit("delta", text="The checked CAD preview is ready to review.")
                    return
                if all_repeated and not staged:
                    raise ValueError(
                        f"Ollama model {model} repeated a tool call without finishing the design."
                    )
        except httpx.RequestError as exc:
            raise ValueError(
                "Could not reach Ollama on this Mac. Open Ollama and send again."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"Ollama returned HTTP {exc.response.status_code}.") from exc
    raise ValueError("The local model reached the CAD tool limit for this turn.")
