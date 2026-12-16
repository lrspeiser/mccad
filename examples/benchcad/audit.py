"""Check paired input hashes, effort, usage, tool logs and delivered STEP files."""

import hashlib
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(case, arm):
    p = case / arm
    src = Path("staged") / case.name
    spec = read(src / "inputs.json")
    assert {
        str(f.relative_to(p / "source")): sha(f) for f in (p / "source").rglob("*") if f.is_file()
    } == spec["sha256"], p
    assert not any("gt" in Path(k).parts for k in spec["sha256"])
    command = read(p / "command.json")
    start = read(p / "start.json")
    result = read(p / "result.json")
    answer = result["answer"]
    assert command[command.index("-m") + 1] == start["model"] == "gpt-6.3-astra"
    assert 'model_reasoning_effort="xhigh"' in command and start["effort"] == "xhigh"
    assert [Path(command[i + 1]).name for i, v in enumerate(command) if v == "--image"] == spec[
        "images"
    ]
    assert answer == (p / "latest").read_text()
    assert result["seconds"] <= 901 and not result["timeout"] and result["returncode"] == 0
    assert float((p / answer / "elapsed").read_text()) <= 900
    events = [json.loads(line) for line in (p / "events.jsonl").read_text().splitlines()]
    assert [e["usage"] for e in events if e["type"] == "turn.completed"] == [result["usage"]]
    tools = [
        e["item"]
        for e in events
        if e["type"] == "item.completed" and e["item"]["type"] == "mcp_tool_call"
    ]
    assert all(t["server"] == ("mccad" if arm == "outpace" else "cadquery") for t in tools)
    assert not any(e.get("item", {}).get("type") == "command_execution" for e in events)
    calls = read(p / "calls.json")
    assert len(calls) <= 24 and max(c["at"] for c in calls) <= 900
    geo = read(p / "geometry.json")
    assert geo["valid"]
    if case.name.startswith("T2"):
        assert (
            geo["same_files"]
            and len(geo["offsets"]) == read(case / "reference" / "geometry.json")["instances"]
        )
    return {
        "case": case.name,
        "arm": arm,
        "model": start["model"],
        "effort": start["effort"],
        "inputs": sha(src / "inputs.json"),
        "revision": answer,
        "admitted_calls": len(calls),
        "completed_mcp_events": len(tools),
        "tool_errors": sum(t["status"] != "completed" for t in tools),
        "server": tools[0]["server"],
        "step_sha256": sha(p / "evaluation/model.step"),
        "grade_sha256": sha(p / "evaluation/grade.json"),
        "usage": result["usage"],
    }


def main():
    rows = []
    for task in (1, 2):
        for n in range(1, 6):
            case = Path("runs") / f"T{task}-case{n:03}"
            stock, op = case / "stock", case / "outpace"
            assert read(stock / "chat.json")["text"] == read(op / "chat.json")["text"]
            assert (
                (op / "prompt.txt")
                .read_text()
                .startswith((stock / "prompt.txt").read_text() + "\nOutpace will check")
            )
            rows.extend(audit(case, a) for a in ["stock", "outpace"])
    Path("audit.json").write_text(json.dumps(rows, indent=2))
    print(len(rows), "turns verified. See audit.json for hashes, usage and calls.")


if __name__ == "__main__":
    main()
