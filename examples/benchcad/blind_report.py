"""Join frozen T2 attempts only after independent evaluation of every candidate."""

import base64
import csv
import json
from pathlib import Path
from statistics import mean

from blind_freeze import seal
from quality_grade import CASES, PROVIDERS, digest
from quality_report import HERE, metrics, read


def compare(old, new):
    if old["score"] is None or new["score"] is None:
        return "Incomplete"
    if not old["assembled"]:
        return "Recovered" if new["assembled"] else "No export"
    if not new["assembled"]:
        return "Lost export"
    if old["flagged"] and not new["flagged"] and not new["misses"] and not new["extra"]:
        return "Gap cleared"
    if not old["flagged"] and new["flagged"]:
        return "New gap"
    if new["score"] > old["score"] + 0.001:
        return "Score up"
    if new["score"] < old["score"] - 0.001:
        return "Score down"
    return "Still flagged" if new["flagged"] else "Held"


def poster(path):
    return base64.b64encode(path.read_bytes()).decode() if path.exists() else None


def clean(summary):
    return {
        "valid": summary["valid"],
        "score": summary["score"],
        "saved": summary["assembled"],
        "time": summary["seconds"],
        "usd": summary["usd"],
        "first": summary["first"],
        "partial_usd": summary.get("partial_usd"),
        "calls": summary["calls"],
        "deadline": summary["timeout"],
        "gap": summary["max_gap_mm"],
        "flagged": summary["flagged"],
        "overlaps": summary.get("overlaps"),
        "note": summary["note"],
        "step": summary["path"],
    }


def pair(name, provider, previous):
    prior = previous / "runs" / name / provider
    current = Path("runs") / name / provider
    old_record = read(prior / "result.json")
    new_record = read(current / "result.json")
    old = metrics(prior, provider)
    new = metrics(current, provider)
    assert (old["model"], old["effort"]) == (new["model"], new["effort"])
    assert digest(prior / "source/drawing.png") == digest(current / "source/drawing.png")
    assert digest(prior / "source/bom.json") == digest(current / "source/bom.json")
    if old_record["answer"]:
        start = prior / old_record["answer"] / "submission/assembly/instances.json"
        assert digest(start) == digest(current / "v00/submission/assembly/instances.json")
    for row in (old, new):
        if row["assembled"]:
            assert not row["misses"] and not row["extra"]
    before, after = clean(old), clean(new)
    if before["step"]:
        before["step"] = str(Path("before") / "runs" / name / provider / "evaluation/model.step")
    checks = read(current / "v00/verification.json", {})
    end = (
        read(current / new_record["answer"] / "verification.json", {})
        if new_record["answer"]
        else {}
    )
    if not end and new_record["answer"] and new_record["timeout"]:
        end = read(current / "post-check.json", {})
    decision = (
        "retry" if not old["assembled"] else "kept" if new_record["answer"] == "v00" else "saved"
    )
    if decision == "saved":
        submitted = read(current / new_record["answer"] / "submission/assembly/instances.json")

        def poses(data):
            return sorted(
                (row["part_id"], tuple(round(x, 6) for r in row["transform"] for x in r))
                for row in data
            )

        if poses(submitted) == poses(read(start)):
            decision = "kept"
    target = old["wrong"][0] if old["wrong"] else None
    follow = None
    if target and new["assembled"]:
        follow = next(
            row for row in read(current / "orientation.json") if row["ref"] == target["ref"]
        )
    note = current / (new_record["answer"] or "v00") / "decision.txt"
    return {
        "provider": provider,
        "rechecked_instance": target["ref"] if target else None,
        "original_center_mm": target["mm"] if target else None,
        "reviewed_center_mm": follow["mm"] if follow else None,
        "original_surface_mm": target["gap"] if target else None,
        "reviewed_surface_mm": follow["gap"] if follow else None,
        "explanation": note.read_text()[:3000] if note.is_file() else None,
        "model": old["model"],
        "effort": old["effort"],
        "decision": decision,
        "before": before,
        "after": after,
        "outcome": compare(old, new),
        "scan": checks.get("summary"),
        "post_scan": end.get("summary"),
        "post_deadline_s": end.get("seconds") if end.get("after_deadline") else None,
        "scan_seconds": checks.get("seconds"),
        "total_usd": sum(r["usd"] for r in (old, new))
        if all(r["usd"] is not None for r in (old, new))
        else None,
        "total_seconds": old["seconds"] + new["seconds"],
    }


def write():
    seal()
    previous = Path("before")
    rows = []
    labels = read(Path("labels.json"), {})
    for case in CASES:
        identifier = "A" + case[-2:]
        row = {
            "id": identifier,
            "name": labels.get(identifier, case),
            "case": case,
            "items": [pair(case, p, previous) for p in PROVIDERS],
        }
        rows.append(row)
    totals = []
    for i, p in enumerate(PROVIDERS):
        trials = [r["items"][i] for r in rows]

        def stats(key, trials=trials):
            group = [t[key] for t in trials]
            scores = [a["score"] for a in group if a["score"] is not None]
            priced = [a["usd"] for a in group if a["usd"] is not None]
            return {
                "score": mean(scores) if scores else None,
                "time": mean(a["time"] for a in group),
                "usd": sum(priced),
                "priced": len(priced),
                "saved": sum(a["saved"] for a in group),
                "deadline": sum(a["deadline"] for a in group),
            }

        totals.append({"provider": p, "before": stats("before"), "after": stats("after")})
    data = {"rows": rows, "totals": totals}
    Path("paired.json").write_text(json.dumps(data, indent=2, allow_nan=False))
    flat = []
    for row in rows:
        for item in row["items"]:
            data_row = {
                k: v
                for k, v in item.items()
                if k not in {"before", "after", "scan", "post_scan", "explanation"}
            }
            for key in ("before", "after"):
                data_row.update({f"{key}_{k}": v for k, v in item[key].items() if k != "step"})
            flat.append({"case": row["id"], "name": row["name"], **data_row})
            item["images"] = [
                poster(where / "runs" / row["case"] / item["provider"] / "quality.png")
                for where in (previous, Path("."))
            ]
        row["reference"] = poster(Path("runs") / row["case"] / "reference/quality.png")
    with Path("paired.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)
    data["canary"] = Path("CANARY.txt").read_text()
    html = (
        (HERE / "blind.html")
        .read_text()
        .replace(
            "<!--closeups-->",
            '<a href="Repairs.png">Part close-ups ↗</a>' if Path("Repairs.png").is_file() else "",
        )
        .replace("/*DATA*/", json.dumps(data, allow_nan=False).replace("<", "\\u003c"))
    )
    Path("Review.html").write_text(html)
    print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    write()
