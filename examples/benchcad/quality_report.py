"""Private review of fresh Outpace MCP attempts. Build from the private lab directory."""

import base64
import csv
import json
from pathlib import Path
from statistics import mean

from quality_grade import CASES, PROVIDERS, digest, manifest

HERE = Path(__file__).parent
NAMES = {"codex": "Astra 6.3", "claude": "Fable 5.2", "gemini": "Gemini Neon"}
TITLES = {"codex": "ChatGPT", "claude": "Claude", "gemini": "Gemini"}


def read(file, default=None):
    return json.loads(file.read_bytes()) if file.exists() else default


def estimate(provider, u):
    """Normalize final provider counters. Return US dollars at standard API rates."""
    if not u or "input_tokens" not in u or "output_tokens" not in u:
        return None
    inp, out = u["input_tokens"], u["output_tokens"]
    if provider == "codex":
        hit = u.get("cached_input_tokens", 0)
        write = u.get("cache_write_input_tokens", 0)
        total = 8 * (inp - hit - write) + 0.40 * hit + 40 * out + 10 * write
    elif provider == "claude":
        hit = u.get("cache_read_input_tokens", 0)
        write = u.get("cache_creation_input_tokens", 0)
        hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)
        total = 8 * inp + 40 * out + 0.20 * hit + 10 * (write - hour) + 16 * hour
    elif provider == "gemini":
        # Antigravity separates read hits from ordinary input. Thinking is
        # included in the output counter and must not be charged a second time.
        total = 3 * inp + 15 * out + 0.15 * u.get("cache_read_tokens", 0)
    else:
        raise ValueError(provider)
    return round(total / 1e6, 5)


def completed_usage(d):
    """Count only completed Gemini steps, even when the client emitted no final bill."""
    from collections import Counter

    by_step = {}
    with (d / "events.jsonl").open() as lines:
        for line in lines:
            try:
                step = json.loads(line).get("step_update", {})
            except ValueError:
                continue
            if step.get("state") == "DONE" and step.get("usage"):
                key = (step["conversation_id"], step["step_index"])
                by_step[key] = step["usage"]
    total = Counter()
    for usage in by_step.values():
        total.update({key: val for key, val in usage.items() if isinstance(val, int)})
    return dict(total) or None


def metrics(d, provider):
    meta = read(d / "result.json")
    assert (
        meta["model"]
        == {
            "codex": "gpt-6.3-astra",
            "claude": "claude-fable-5-2",
            "gemini": "gemini-4-neon-xhigh",
        }[provider]
    )
    assert meta["effort"] == ("xhigh" if provider == "gemini" else "max")
    assert meta["drawing"] and (d / "judged").exists()
    assert read(d / "frozen.json") == manifest(d)
    cmd = read(d / "command.json")
    if provider == "codex":
        assert 'model_reasoning_effort="max"' in cmd and cmd[cmd.index("-m") + 1] == meta["model"]
    else:
        assert (
            cmd[cmd.index("--model") + 1] == meta["model"]
            and cmd[cmd.index("--effort") + 1] == meta["effort"]
        )
        with (d / "events.jsonl").open() as log:
            init = next(json.loads(l) for l in log if l.startswith("{") and ('"init"' in l))
        assert (init.get("init") or init)["model"] == meta["model"]
    calls = read(d / "calls.json", [])
    entries = sorted((float(p.read_text()), p.parent.name) for p in d.glob("v*/elapsed"))
    if meta["answer"] == "v00":
        assert (d / "verify").is_file() and not entries
    elif meta["answer"]:
        assert entries and entries[-1][0] <= 900 and entries[-1][1] == meta["answer"]
    info = read(d / "geometry.json", {})
    score = read(d / "evaluation/grade.json", {})
    if meta["answer"]:
        gt = Path("public/task2/cases") / d.parent.name[3:] / "gt/gt.step"
        assert digest(gt) == score["gt_sha256"] and info.get("same_files")
    poses = read(d / "orientation.json", [])
    if meta["answer"]:
        assert len(poses) == len(info["offsets"]) and poses
    wrong = [dict(item) for item in poses if item.get("gap", 0) > 0.1]
    wrong.sort(key=lambda p: -p["gap"])
    worst = wrong[0] if wrong else None
    misses = sorted(
        {m["name"] for m in read(d.parent / "reference/mesh.json")} - {r["ref"] for r in poses}
    )
    added = sorted({m["name"] for m in read(d / "mesh.json", [])} - {r["model"] for r in poses})
    note = "No assembly saved" if score else "Provider failed before scoring"
    if meta["answer"]:
        if worst:
            part = worst["ref"].split("_i")[0].replace("part_", "Part ")
            note = f"{part} · {worst['gap']:.2f} mm surface gap"
        else:
            gap = max(poses, key=lambda p: p["gap"])
            note = (
                gap["ref"].split("_i")[0].replace("part_", "Part ")
                + f" · {gap['gap']:.4f} mm max gap"
                if gap["gap"] >= 0.0001
                else "No sampled shift above 0.0001 mm"
            )
        if misses:
            note += f" · {len(misses)} missing"
        if added:
            note += f" · {len(added)} extra"
    usage = meta.get("usage")
    if not usage and meta["timeout"] and provider in {"gemini", "claude"}:
        # Older clients marked timed-out turns unsuccessful and discarded their bill.
        from quality_trial import read_result

        usage = read_result(provider, d)["usage"]
    partial = completed_usage(d) if provider == "gemini" and not usage else None
    if meta.get("reported_models"):
        assert meta["reported_models"] == [meta["model"]]
    if meta["answer"]:
        supplied = Path("public/task2/cases") / d.parent.name[3:] / "input/step_files"
        parts = d / meta["answer"] / "submission/parts"
        assert all((parts / x.name).read_bytes() == x.read_bytes() for x in supplied.glob("*.step"))

    return {
        "provider": provider,
        "model": meta["model"],
        "effort": meta["effort"],
        "seconds": min(900, meta["seconds"]) if meta["timeout"] else meta["seconds"],
        "process_seconds": meta["seconds"],
        "first": entries[0][0] if entries else None,
        "saved": len(entries),
        "calls": len(calls),
        "attempts": sum(r["name"] == "build" for r in calls),
        "timeout": meta["timeout"],
        "score": score.get("score"),
        "usage": usage,
        "usd": estimate(provider, usage),
        "partial_usage": partial,
        "partial_usd": estimate(provider, partial),
        "client_usd": meta.get("client_cost_usd"),
        "assembled": bool(meta["answer"]),
        "valid": info.get("valid"),
        "count": info.get("instances", 0),
        "overlaps": len(info["overlaps"]) if "overlaps" in info else None,
        "overlap_error": info.get("overlap_error"),
        "max_gap_mm": max((item["gap"] for item in poses), default=None),
        "max_center_mm": max((item["mm"] for item in poses), default=None),
        "flagged": len(wrong),
        "wrong": wrong,
        "note": note,
        "misses": misses if meta["answer"] else [],
        "extra": added,
        "parts": len(poses),
        "path": str(d / "evaluation/model.step") if meta["answer"] else None,
    }


def generate():
    labels = read(Path("labels.json"), {})
    root = Path("runs")
    rows = []
    for name in CASES:
        run = root / name
        identifier = "A" + name[-2:]
        ref = read(run / "reference/geometry.json")
        for seeded in (True, False):
            hashes = {
                digest(run / p / "prompt.txt")
                for p in PROVIDERS
                if (run / p / "v00").exists() == seeded
            }
            assert len(hashes) <= 1
        row = {
            "id": identifier,
            "name": labels.get(identifier, name),
            "count": ref["instances"],
            "spans": ref["dims"],
            "overlaps": len(ref["overlaps"]) if "overlaps" in ref else None,
            "drawing": f"public/task2/cases/{name[3:]}/input/drawing.pdf",
            "path": f"public/task2/cases/{name[3:]}/gt/gt.step",
            "builds": [metrics(run / p, p) for p in PROVIDERS],
        }
        rows.append(row)
    summary = []
    for i, p in enumerate(PROVIDERS):
        allruns = [r["builds"][i] for r in rows]
        grades = [r["score"] for r in allruns if r["score"] is not None]
        priced = [r["usd"] for r in allruns if r["usd"] is not None]
        summary.append(
            {
                "provider": p,
                "title": TITLES[p],
                "name": NAMES[p],
                "count": sum(r["assembled"] for r in allruns),
                "avg": mean(grades) if grades else None,
                "graded": len(grades),
                "seconds": mean(r["seconds"] for r in allruns),
                "cost": sum(priced) if priced else None,
                "priced": len(priced),
                "partial": sum(r.get("partial_usd") or 0 for r in allruns),
            }
        )
    data = {"rows": rows, "summary": summary}
    Path("results.json").write_text(json.dumps(data, indent=2))
    fields = [
        "id",
        "name",
        "provider",
        "model",
        "effort",
        "score",
        "seconds",
        "first",
        "saved",
        "calls",
        "attempts",
        "timeout",
        "usd",
        "partial_usd",
        "client_usd",
        "count",
        "overlaps",
        "overlap_error",
        "max_gap_mm",
        "max_center_mm",
        "flagged",
        "note",
    ]
    with Path("comparison.csv").open("w", newline="") as f:
        csvout = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        csvout.writeheader()
        for row in rows:
            for result in row["builds"]:
                csvout.writerow({**row, **result})
    for row, name in zip(rows, CASES, strict=True):
        row["meshes"] = [read(root / name / p / "mesh.json", []) for p in ("reference", *PROVIDERS)]
        row["posters"] = [
            base64.b64encode(x.read_bytes()).decode() if x.exists() else None
            for x in (root / name / p / "quality.png" for p in ("reference", *PROVIDERS))
        ]
    script = Path("quality.min.js").read_text().replace("</script", "<\\/script")
    canary = Path("public/task2/CANARY.txt").read_text()
    data["canary"] = canary
    Path("CANARY.txt").write_text(canary)
    html = (
        (HERE / "quality.html")
        .read_text()
        .replace("/*DATA*/", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c"))
        .replace("/*SCRIPT*/", script)
    )
    if Path("blind-review").exists():
        html = (
            html.replace(
                "Assembling five mechanisms from drawings",
                "Final assemblies after independent review",
            )
            .replace("15 minutes · 24 CAD calls", "15 extra minutes · 24 CAD calls")
            .replace(
                "One independent attempt per model and case in isolated Outpace MCP chats.",
                "One extra turn per model and case in isolated Outpace MCP chats. "
                "Each model started from its own previous placements when available, "
                "or retried from scratch if the first pass had no export. "
                "Time and cost cover only this additional turn.",
            )
        )
    Path("Assemblies.html").write_text(html)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    generate()
