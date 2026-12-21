"""Compile an auditable local trace. Exclude workspace handles, account data and provider session IDs."""

import hashlib
import json
import sys
from pathlib import Path

from examples.blind_integrate import coordinate, read, spacing, unseal
from examples.blind_seat import GAP, dump


def events(p):
    return [json.loads(line) for line in (p / "events.jsonl").read_text().splitlines()]


def trace(root):
    base, blocks, limits = unseal(root)
    revised = coordinate(blocks, limits)
    work = root / "integration"
    events_by_type = {event["action"]: event["time"] for event in events(root)}
    start = events_by_type["wave"]
    decisions = set()
    roles = []
    for j in read(root / "plan.json")["jobs"]:
        name = j["id"]
        folder = root / name
        t = read(folder / "turn.json")
        decisions.add(t["session"])
        times = {
            r["action"]: round(r["time"] - start, 3)
            for r in events(folder)
            if r["action"] in ["start", "inspect", "proposal", "sealed", "finish"]
        }
        original = read(folder / "sealed.json")
        assert read(folder / "preview.json")["can_commit"]
        new = next(b for b in revised if b["id"] == name)
        check = None
        if new["x"] != original["block"]["x"]:
            vote = root / "feedback" / name
            review = read(vote / "turn.json")
            assert set(review["tools"]) == {"inspect_move", "record_decision"}
            assert read(vote / "assignment.json")["proposed_x"] == new["x"]
            assert review["session"] and review["session"] not in decisions
            decisions.add(review["session"])
            check = read(vote / "sealed.json")
        assert read(work / f"main-{name}.json")["can_commit"]
        roles.append(
            dict(
                **j,
                design=original["block"],
                proposal_hash=original["digest"],
                revision=original["revision"],
                model=t["model"],
                tool_calls=t["tools"],
                seconds=times,
                reply=t["reply"],
                revised_x=new["x"],
                review=check,
            )
        )
    assert len(decisions) == len(roles) + sum(r["review"] is not None for r in roles)
    held = [r["design"] for r in roles if r["review"] and not r["review"]["accept"]]
    incompatible = [p for p in spacing(held) if p["gap"] < GAP]
    locked = {b["id"]: (b["x"], b["x"]) for b in held}
    try:
        coordinate(blocks, limits | locked)
    except ValueError:
        feasible = False
    else:
        feasible = True
    pairs = [pair for batch in read(work / "fit.json") for pair in batch["fit"]["pairs"]]
    first = read(root / "first.json")
    all_gaps = spacing(revised)
    assert len(pairs) == len(all_gaps)
    expected = {tuple(sorted((p["first"], p["second"]))): p["gap"] for p in all_gaps}
    for p in pairs:
        distance = expected.pop(tuple(sorted(p["occurrences"])))
        assert abs(distance - p["distance_mm"]) < 1e-5 and p["minimum_mm"] == GAP and p["passed"]
    assert not expected
    final = read(work / "final.json")
    assert read(work / "recipient.json")["head"] == final["revision"]
    assert (
        hashlib.sha256((root / "merged.step").read_bytes()).hexdigest()
        == final["sha256"]["assembly.step"]
    )
    history = events(root)
    merged = [
        {
            "branch": e["branch"],
            "seconds": round(e["time"] - events_by_type["merge-start"], 3),
            "revision": e["revision"],
        }
        for e in history
        if e["action"] == "merged"
    ]
    assert len(merged) == len(blocks) and merged[-1]["revision"] == final["revision"]
    trial = read(work / "trial-fit.json")
    return {
        "plan_sha256": hashlib.sha256((root / "plan.json").read_bytes()).hexdigest(),
        "base": base,
        "unique_sessions": len(decisions),
        "rule": read(root / "plan.json")["resolution"],
        "seconds": {
            "private_turns": events_by_type["all-sealed"] - start,
            "last_seal": max(r["seconds"]["sealed"] for r in roles),
            "merge": merged[-1]["seconds"],
            "through_reopen": events_by_type["reopened"] - events_by_type["merge-start"],
        },
        "roles": roles,
        "original_centers_for_held_moves": {"feasible": feasible, "conflicts": incompatible},
        "first": {
            "issues": first["issues"],
            "spacing": spacing(blocks),
            "can_commit": first["can_commit"],
            "refusal": next((e["reason"] for e in history if e["action"] == "blocked"), None),
        },
        "trial": trial.get("fit", {}),
        "merges": merged,
        "clearance": pairs,
        "revision": final["revision"],
        "min_gap": min(p["distance_mm"] for p in pairs),
        "mass_g": final["mass_g"],
        "status": final["status"],
    }


if __name__ == "__main__":
    run = Path(sys.argv[1])
    data = trace(run)
    dump(run / "results.json", data)
    print(
        len(data["roles"]),
        "designs ·",
        len(data["first"]["issues"]),
        "issues ·",
        len(data["clearance"]),
        "final checks ·",
        data["min_gap"],
        "mm minimum",
    )
