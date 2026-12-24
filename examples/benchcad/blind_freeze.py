"""Seal both inputs and outputs before opening the grader side of the experiment."""

import json
import time
from collections import Counter
from pathlib import Path

from quality_grade import CASES, PROVIDERS, digest, manifest


def read(file):
    return json.loads(file.read_bytes())


def tool_counts(folder, provider):
    counts = Counter()
    with (folder / "events.jsonl").open() as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if provider == "codex" and row.get("type") == "item.completed":
                item = row["item"]
                if item["type"] == "mcp_tool_call":
                    counts[item["tool"]] += 1
            if provider == "claude" and row.get("type") == "assistant":
                for item in row["message"]["content"]:
                    if item["type"] == "tool_use":
                        counts[item["name"].removeprefix("mcp__outpace__")] += 1
            if provider == "gemini":
                item = row.get("step_update", {})
                if item.get("state") == "DONE" and item.get("step_type") == "tool":
                    if item["tool_name"] == "call_mcp_tool":
                        info = item["tool_info"]["parameters"]
                        assert info["ServerName"] == "outpace"
                        counts[info["ToolName"]] += 1
                    else:
                        counts[item["tool_name"]] += 1
    return dict(counts)


def freeze(folder):
    meta = read(folder / "result.json")
    old = folder / "v00/submission/assembly/instances.json"
    initial = Path("seeds") / folder.parent.name / folder.name
    receipt = {
        "submitted": meta["answer"],
        "model": meta["model"],
        "effort": meta["effort"],
        "tools": tool_counts(folder, folder.name),
        "events": digest(folder / "events.jsonl"),
    }
    assert meta["drawing"] and receipt["tools"].get("source_drawing")
    if old.exists():
        assert digest(old) == (initial / "sha256").read_text() == digest(initial / "proposal.json")
        receipt["seed"] = digest(old)
        receipt["verification"] = digest(folder / "v00/verification.json")
    else:
        assert (initial / "retry").exists()
    if meta["answer"]:
        saved = folder / meta["answer"]
        if saved.name != "v00":
            assert float((saved / "elapsed").read_text()) <= 900
        receipt["final"] = digest(saved / "submission/assembly/instances.json")
    frozen = manifest(folder)
    path = folder / "frozen.json"
    if path.exists():
        assert read(path) == frozen
    else:
        path.write_text(json.dumps(frozen, indent=2))
    receipt["manifest"] = digest(path)
    return receipt


def seal(wait=False):
    audit = {}
    paths = [Path("runs") / case / p for case in CASES for p in PROVIDERS]
    while len(audit) < len(paths):
        for folder in paths:
            if str(folder) in audit:
                continue
            if not (folder / "chat.json").exists():
                if not wait:
                    raise ValueError(f"Finish {folder} before grading")
                continue
            audit[str(folder)] = freeze(folder)
            print("Frozen", folder, flush=True)
        if len(audit) < len(paths):
            time.sleep(3)
    path = Path("sealed.json")
    if path.exists():
        assert read(path) == audit
    else:
        path.write_text(json.dumps(audit, indent=2))


if __name__ == "__main__":
    import sys

    seal("--wait" in sys.argv)
