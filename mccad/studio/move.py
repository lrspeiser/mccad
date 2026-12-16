"""Fast, reversible stroke-directed translations on checked KitBot layouts."""

import math
import re
import time

from .ink import rank
from .preview import project

NUMBERS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
]
DIRECT = {"left": (-1, 0), "right": (1, 0), "up": (0, 1), "down": (0, -1)}
DIRECTIONS = ["toward the frame center", *DIRECT]
ORDER = re.compile(
    r"(?:please )?(?:move|slide|shift|translate|nudge) "
    r"(?:(?:the )?(?:it|this|that|(?:circled )?battery(?: tray| assembly| pack)?|circled part) )?"
    r"(?:(left|right|up|down) )?(?:by )?"
    r"(\d{1,4}(?:\.\d{1,3})?|\.\d{1,3}|" + "|".join(NUMBERS) + r")\s*"
    r'(inches|inch|in|"|mm|millimeters?|cm|centimeters?)'
    r"(?: (?:to the )?(left|right|up|down|inward|towards? (?:the )?(?:(?:frame|robot|chassis) )?cent(?:er|re)(?: of the (?:frame|robot|chassis))?))?"
    r"[.!]?"
)


class Clarify(ValueError):
    pass


def parse(text):
    normalized = " ".join(text.casefold().replace("″", '"').split())
    match = ORDER.fullmatch(normalized)
    if not match:
        return None
    a, quantity, unit, b = match.groups()
    if a and b:
        raise Clarify("Choose just one direction for this move.")
    distance = float(NUMBERS.index(quantity) if quantity in NUMBERS else quantity)
    distance *= 25.4 if unit.startswith("in") or unit == '"' else 10 if unit.startswith("c") else 1
    if not 0 < distance <= 350:
        raise Clarify("Use a positive move of at most 350 mm.")
    direction = a or b
    if direction and direction not in DIRECT:
        direction = "center"
    return round(distance, 6), direction


def propose(s, request):
    if not request.ink:
        return None
    parsed = parse(request.text)
    if not parsed:
        return None
    distance, direction = parsed
    head = next((r for r in s["revisions"] if r["id"] == s["active"]), None)
    line = request.ink[0]
    if len(request.ink) != 1 or line.view != "top":
        raise Clarify("Circle one part in Top view for a quick move.")
    if not head or line.preview or line.revision != head["id"]:
        raise Clarify("Circle the battery on the current CAD revision to move it.")
    match = rank(line.points, head["plan"])
    if not match:
        raise Clarify(
            "I couldn't identify a single part. Draw one closed circle around the battery."
        )
    if match["part"] != "battery":
        raise Clarify(
            "That circle selects "
            + match["part"]
            + ". Quick moves currently support the battery assembly."
        )
    if not direction:
        return {
            "directions": DIRECTIONS,
            "message": f"Battery selected · {distance:g} mm. Which way?",
        }
    p = head["parameters"]
    x, y = p["battery_x"], p["battery_y"]
    if direction == "center":
        length = math.hypot(x, y)
        if length < distance:
            raise Clarify(
                "This move would pass the frame center. Choose a shorter distance or a direction."
            )
        u, v = -x / length, -y / length
    else:
        u, v = DIRECT[direction]
    patch = {"battery_x": round(x + u * distance, 8), "battery_y": round(y + v * distance, 8)}
    if max(map(abs, patch.values())) > 350:
        raise Clarify("That move exceeds the battery travel limits.")
    proposal = project(s, p | patch)
    proposal["move"] = {
        **match,
        "from": [x, y],
        "to": list(patch.values()),
        "mm": distance,
        "direction": direction,
        "patch": patch,
        "old_case": head["plan"]["battery"]["case"],
    }
    return proposal


def check_motion(before, after, move):
    """Validate the actual case and each accessory's rigid translation in XYZ."""
    import numpy as np

    from .design import parts, pose, source, subset

    model = parts("kitbot")
    rows = source("kitbot")["items"]
    old = pose(before["plan"]["battery"])
    new = pose(after["plan"]["battery"])
    vector = np.array([*(np.subtract(move["to"], move["from"])), 0])
    errors = []
    delta = None
    for i in subset():
        src = model[i].moved(old).Center()
        dst = model[i].moved(new).Center()
        actual = np.subtract(dst.toTuple(), src.toTuple())
        errors.append(float(np.linalg.norm(actual - vector)))
        if rows[i]["id"] == "1.231.28.20":
            delta = actual
    if delta is None:
        raise ValueError("Battery case missing from the KitBot assembly")
    length = float(np.linalg.norm(delta))
    unchanged = after["parameters"] == before["parameters"] | move["patch"]
    return {
        "name": "Battery translation",
        "value": round(length, 6),
        "ok": unchanged and abs(length - move["mm"]) < 1e-5 and max(errors) < 1e-5,
        "delta_xyz_mm": delta.round(6).tolist(),
        "occurrences": len(errors),
        "max_error_mm": round(max(errors), 9),
        "detail": "Rigid translation of the imported case and tray components, in mm",
    }


def review(thread, token):
    from .design import audit
    from .session import current, state

    deadline = time.monotonic() + 90
    while True:
        s = state(thread)
        turn = current(s, token)
        rev = next((r for r in s["revisions"] if r["turn"] == token), None)
        if rev:
            break
        if turn.get("apply_error") or time.monotonic() > deadline:
            raise ValueError(turn.get("apply_error", "CAD validation timed out"))
        time.sleep(0.15)
    if rev["id"] != s["active"]:
        raise ValueError("Revision changed during review")
    result = audit(thread, token)
    parent = next(r for r in s["revisions"] if r["id"] == rev["parent"])
    return result | {
        "before": parent["parameters"],
        "checks": rev["plan"]["checks"],
        "passed": rev["passed"] and result["check"]["ok"],
        "scope": "Static layout only. No physical removal, supports, wiring, steering sweep or load testing.",
    }


def run_local(thread, token):
    """Ask a restricted MCP server to build only the recorded patch."""
    import asyncio

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from .providers import command_for
    from .session import change, current

    async def run():
        config = command_for(thread, token)
        config["args"].append("apply")
        async with (
            stdio_client(StdioServerParameters(**config)) as streams,
            ClientSession(*streams) as client,
        ):
            await client.initialize()
            response = await client.call_tool("apply_marked_move", {})
            if response.isError or not response.structuredContent:
                raise RuntimeError(response.content[0].text[:300])
            return response.structuredContent

    try:
        result = asyncio.run(asyncio.wait_for(run(), timeout=150))
        if result.get("error"):
            raise ValueError(result["error"])
    except Exception as exc:  # noqa: BLE001 - MCP worker errors must release the reviewer.
        msg = str(exc)[:260] or "Could not finish the local CAD check."

        def report(s):
            current(s, token)["apply_error"] = msg

        try:
            change(thread, report)
        except ValueError:
            pass
        return {"error": msg}
    return result


def orchestrate(thread, token, provider, prompt, dispatch):
    from concurrent.futures import ThreadPoolExecutor

    from .session import current, state

    with ThreadPoolExecutor(max_workers=1) as worker:
        build = worker.submit(run_local, thread, token)
        result = dispatch(thread, token, provider, prompt)
        local = build.result()
    if "error" in local:
        raise ValueError(local["error"])
    turn = current(state(thread), token)
    checked = any(
        c["tool"] == "verify_mounts" and c.get("result", {}).get("revision") == local["revision"]
        for c in turn["calls"]
    )
    return result | {"reviewed": checked}
