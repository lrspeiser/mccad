"""Stream an installed local model and dispatch its calls to the scoped MCP session."""

import json

import httpx

STEPS = 8
LABELS = {
    "design_schema": "Reading CAD feature types",
    "sketch_solve": "Solving the sketch",
    "revision_read": "Reading the attached revision",
    "plate_preview": "Building and checking a plate option",
    "change_preview": "Building and checking a design option",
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
    context = request.context.model_dump_json()
    instructions = (
        "You are McCAD's local CAD agent. Use millimetres. Only tool results establish geometry "
        "or engineering checks. For a rectangular aluminum plate with a centered through hole, "
        "use plate_preview. For other parts use design_schema, sketch_solve and change_preview. "
        "The user chooses and applies the signed preview in the app. "
        "Summarize the options and measured results briefly. The app displays revision IDs and checks. "
        f"Current project, pinned native revision and selection: {context}"
    )
    messages = [
        {"role": "system", "content": instructions},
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
                raise ValueError("The selected model is not installed locally in Ollama.")
            for _ in range(STEPS):
                emit("status", text=f"Waiting for {model}")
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
                if len(calls) > 8:
                    raise ValueError("The local model requested too many simultaneous tools.")
                for call in calls:
                    function = call["function"]
                    name = function["name"]
                    arguments = function["arguments"]
                    if name not in LABELS or not isinstance(arguments, dict):
                        result = {"error": "This chat exposes only the scoped CAD tools."}
                    else:
                        emit("status", text=LABELS[name])
                        answer = await session.call_tool(name, arguments)
                        result = answer.structuredContent or {
                            "error": next(
                                (part.text for part in answer.content if part.type == "text"),
                                "CAD tool failed",
                            )
                        }
                        if not answer.isError and name in {"change_preview", "plate_preview"}:
                            emit("option", option=result)
                    messages.append(
                        {"role": "tool", "tool_name": name, "content": json.dumps(result)}
                    )
        except httpx.RequestError as exc:
            raise ValueError("Could not reach Ollama on this Mac.") from exc
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"Ollama returned HTTP {exc.response.status_code}.") from exc
    raise ValueError("The local model reached the CAD tool limit for this turn.")
