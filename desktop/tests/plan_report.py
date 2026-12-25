"""Write a local, offline comparison of native plan_trial_mcp runs. Never uploads results."""

import argparse
import json
import math
import os
from datetime import datetime
from pathlib import Path

# USD / 1M tokens at standard API rates. Kept separate from account telemetry.
# For Claude we use a one-hour cache-write proxy, as in the historical workload.
PRICES = {
    "gpt-6.3-astra": (8, 0.4, 10, 40),
    "gpt-6.2-sol": (2, 0.1, 2.5, 10),
    "claude-opus-5-6": (4, 0.2, 8, 20),
    "claude-sonnet-5-6": (2, 0.1, 4, 10),
    "gemini-4-neon-": (3, 0.15, 0, 15),
    "gemini-helium-": (1.5, 0.075, 0, 7.5),
}
# Mean of 5 build + independent review pairs, repricing Claude counts at Opus.
ROUND = {"codex": 3.510484, "claude": 4.04489884, "gemini": 4.842252}
PHASES = ("Strategy", "Build", "Verify & guide")


def price(model, counts):
    rates = next((r for k, r in PRICES.items() if model.startswith(k)), None)
    if not rates or not counts:
        return None
    cached, written = counts.get("cached", 0), counts.get("write", 0)
    fresh = counts["input"] - cached - written
    values = fresh, cached, written, counts["output"]
    if any(type(n) is not int or n < 0 for n in values):
        return None
    return sum(n * r for n, r in zip(values, rates, strict=True)) / 1_000_000


def read(p, default=None):
    return json.loads(p.read_bytes()) if p.is_file() else default


def lines(p):
    return [json.loads(line) for line in p.read_text().splitlines() if line.endswith("}")]


def gemini_turn(events, previous, linked):
    """agy reports per-turn progress but a thread total in the terminal event.

    An interrupted turn need not leave a session receipt. Subtract only when
    the session matches or the exact preceding counter appears in the total.
    Keep raw input immutable. Do not include provider session IDs in the report.
    """
    usage = [x for x in events if x["event"] == "model_usage" and x.get("name") == "Lead"]
    if not usage:
        return events, None, False
    final = usage[-1]["counts"]
    if not previous:
        return events, final, False
    before = usage[-2]["counts"] if len(usage) > 1 else {}
    fields = ("input", "cached", "output")
    adjusted = {k: v - previous.get(k, 0) for k, v in final.items()}
    adjusted.setdefault("cached", 0)
    exact = bool(before) and all(adjusted[k] == before.get(k, 0) for k in fields)
    consistent = (
        all(adjusted[k] >= before.get(k, 0) for k in fields)
        and adjusted["input"] >= adjusted["cached"]
    )
    if consistent and (linked or exact):
        revised = [{**row, "counts": adjusted} if row is usage[-1] else row for row in events]
        return revised, final, True
    return events, final, False


def gemini_thread(root, events):
    turn = events[0].get("turn", "")
    if len(turn) != 32 or not turn.isalnum():
        return None
    path = root / "workspace" / "desktop" / "chats" / turn / "client-session.json"
    return read(path, {}).get("thread")


def phase(events, index, start, step):
    request = events[0]
    model = next((x["model"] for x in events if x["event"] == "provider_model"), request["model"])
    usage = [x for x in events if x["event"] == "model_usage" and x.get("name") == "Lead"]
    readings = [x for x in events if x["event"] == "plan_usage" and x.get("windows")]
    tools = [x for x in events if x["event"] == "tool_finish"]
    counts = usage[-1]["counts"] if usage else None

    def timestamp(x):
        return round(datetime.fromisoformat(x["time"]).timestamp() - start, 2)

    def meter(x):
        return {"summary": x["summary"], "windows": x["windows"]}

    complete = bool(step) and not step.get("error")
    return {
        "name": PHASES[index],
        "model": model,
        "effort": request.get("effort"),
        "start": round(step["started"] - start, 2) if step else timestamp(request),
        "duration": step.get("seconds"),
        "complete": complete,
        "error": step.get("error"),
        "attempted": len(tools),
        "failed": sum(x["outcome"] != "completed" for x in tools),
        "iterations": [
            {"time": timestamp(x), "overlaps": x.get("interference_count")}
            for x in events
            if x["event"] == "iteration"
        ],
        "sweeps": sum(x["tool"] == "preview_sweep" and x["outcome"] == "completed" for x in tools),
        "lookups": sum(x["tool"] == "search_project_pdf" for x in tools),
        "before": meter(readings[0]) if readings else None,
        "after": meter(readings[-1]) if readings else None,
        "counts": counts,
        "usd": price(model, counts),
        "checkpoints": [[timestamp(x), price(model, x["counts"])] for x in usage],
    }


def one(root):
    src = read(root / "source.json")
    t0 = read(root / "start.json")["start"]
    timeline = lines(root / "timeline.jsonl")
    history = read(root / "progress.json", [])
    traces = sorted(
        (lines(p) for p in root.glob("workspace/desktop/traces/*.jsonl") if p.stat().st_size),
        key=lambda t: t[0]["time"],
    )
    if len(traces) > 3 or any(
        t[0]["project"] != src["project"] or t[0]["provider"] != src["provider"] for t in traces
    ):
        raise ValueError(f"Mixed test projects in {root.name}")
    # Preserve wall-clock readings separately. Exclude waiting to restart the test
    # after an error from active times, while charging the entire failed turn.
    stages = []
    pauses = []
    pause = 0
    previous = thread = None
    for i, t in enumerate(traces):
        step = history[i] if i < len(history) else {}
        if i and i <= len(history) and history[i - 1]["error"]:
            prior = history[i - 1]
            resumed = step.get("started", datetime.fromisoformat(t[0]["time"]).timestamp())
            pause += max(0, resumed - prior["started"] - prior["seconds"])
        pauses.append(pause)
        adjusted = False
        if src["provider"] == "gemini" and step:
            current = gemini_thread(root, t)
            linked = bool(current and current == thread)
            t, previous, adjusted = gemini_turn(t, previous, linked)
            thread = current or (thread if adjusted else None)
        stages.append({**phase(t, i, t0 + pause, step), "subtracted_prior": adjusted})
    total = (
        sum(p["usd"] for p in stages)
        if stages and all(p["usd"] is not None for p in stages)
        else None
    )
    cad = next((x for x in timeline if x["visibleCAD"]), None)
    end = read(root / "finish.json")
    wall = round(end[-1]["started"] - t0 + end[-1]["seconds"], 2) if end else None
    return {
        "id": root.name,
        "provider": src["provider"],
        "mode": src["quality"],
        "phases": stages,
        "cad": round(cad["seconds"] - pauses[cad["phase"] - 1], 2) if cad else None,
        "wall_cad": cad["seconds"] if cad else None,
        "wall": wall,
        "paused": round(pause, 2),
        "versions": timeline[-1]["versions"],
        "files": [p.name for p in root.glob("*.png") if p.name.startswith(("phase-", "first-"))],
        "chats": [p.name for p in root.glob("chat-*.json")],
        "finished": bool(end),
        "seconds": round(wall - pause, 2) if wall is not None else None,
        "known": sum(p["usd"] or 0 for p in stages),
        "spent": total,
        "round": ROUND[src["provider"]],
        "sha": src["sha256"],
    }


def report(parent, notes):
    runs = [
        one(folder)
        for folder in sorted(parent.iterdir())
        if folder.name in {f"{k}-{m}" for k in ROUND for m in ("economy", "includedMax")}
        and (folder / "timeline.jsonl").is_file()
    ]
    if not runs:
        raise ValueError("No native trial timelines")
    prompts = [read(parent / r["id"] / "start.json")["prompts"] for r in runs]
    if any(p != prompts[0] for p in prompts) or len({r["sha"] for r in runs}) != 1:
        raise ValueError("Do not compare different sources or prompts")
    data = {"runs": runs, "prompts": prompts[0], "notes": notes, "prices": PRICES}
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
    (parent / "measurements.json").write_text(payload)
    html = Path(__file__).with_suffix(".html").read_text()
    (parent / "Comparison.html").write_text(
        html.replace("__TRIAL_JSON__", payload.replace("<", r"\u003c"))
    )
    for r in runs:
        spent = r["spent"]
        print(
            r["id"],
            r["cad"],
            r["seconds"],
            round(spent, 2) if spent is not None else "unknown",
            f"{math.ceil(40 * spent / r['round'])}%" if spent is not None else "unknown",
        )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path)
    parser.add_argument(
        "--notes", type=Path, help="Optional private review comments indexed by run folder"
    )
    args = parser.parse_args()
    report(args.parent, read(args.notes) if args.notes else {})
