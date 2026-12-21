"""Unseal the batch, test the assembly and integrate coordinated proposals through Outpace MCP."""

import asyncio
import hashlib
import itertools
import json
import sys
from pathlib import Path

from examples.blind_seat import (
    GAP,
    HALF,
    PROJECT,
    archive,
    client,
    commit,
    dump,
    fetch,
    log,
    model,
    restore,
)


def read(p):
    return json.loads(p.read_text())


def unseal(root):
    plan = read(root / "plan.json")
    jobs = plan["jobs"]
    assert len(jobs) == 10 and plan["clearance_mm"] == GAP
    base = read(root / "core/base.json")["revision"]
    assert all((root / j["id"] / "sealed.json").is_file() for j in jobs)
    sessions = set()
    blocks = []
    for j in jobs:
        seat = root / j["id"]
        submission = read(seat / "sealed.json")
        turn = read(seat / "turn.json")
        assert read(seat / "assignment.json") == j
        assert submission["base"] == j["base"] == read(seat / "pinned.json")["revision"] == base
        assert (
            hashlib.sha256((seat / "proposal.mccad").read_bytes()).hexdigest()
            == submission["digest"]
        )
        assert turn["session"] and set(turn["tools"]) == {"inspect_rail", "submit_block"}
        assert submission["block"]["id"] == j["id"]
        sessions.add(turn["session"])
        blocks.append(submission["block"])
    assert len(sessions) == len(jobs)
    return base, blocks, {j["id"]: j["limits"]["center_x"] for j in jobs}


def coordinate(blocks, ranges):
    """Minimize total travel in integer mm, then squared travel, then lexicographic positions."""
    previous = {}
    last = 0
    ordered = sorted(blocks, key=lambda b: (b["x"], b["id"]))
    for b in ordered:
        lo, hi = ranges[b["id"]]
        w = b["width"]
        current = {}
        for x in range(lo, hi + 1):
            if 2 * abs(x) + w > 2 * (HALF - 4):
                continue
            best = (
                min(
                    (val for prev, val in previous.items() if 2 * (x - prev) >= last + w + 2 * GAP),
                    default=None,
                )
                if previous
                else (0, 0, ())
            )
            if best:
                a, q, seq = best
                delta = abs(x - b["x"])
                current[x] = (a + delta, q + delta**2, seq + (x,))
        if not current:
            raise ValueError("No feasible solution in the specified order and ranges")
        previous, last = current, w
    return [dict(b, x=x) for b, x in zip(ordered, min(previous.values())[2], strict=True)]


def spacing(blocks):
    return [
        {
            "first": a["id"],
            "second": b["id"],
            "gap": abs(a["x"] - b["x"]) - (a["width"] + b["width"]) / 2,
        }
        for a, b in itertools.combinations(blocks, 2)
    ]


async def review(root, app):
    base, blocks, ranges = unseal(root)
    core = root / "core"
    log(root, "review-start")
    async with client(app, core) as call:
        for b in blocks:
            name = b["id"]
            result = await restore(call, root / name / "proposal.mccad", name)
            assert result["head"] == read(root / name / "sealed.json")["revision"]
        for label, arr in [("first", blocks), ("coordinated", coordinate(blocks, ranges))]:
            dump(root / (label + "-blocks.json"), arr)
            dump(root / (label + "-spacing.json"), spacing(arr))
            preview = await call(
                "change_preview", key=label, project=PROJECT, base=base, source=model(arr)
            )
            dump(root / (label + ".json"), preview)
            print(label, preview["can_commit"], preview["interference_count"], flush=True)
            if label == "first" and not preview["can_commit"]:
                try:
                    await call(
                        "change_commit",
                        project=PROJECT,
                        preview=preview["handle"],
                        revision=preview["revision"],
                    )
                except ValueError as exc:
                    if "SOLID_INTERFERENCE" not in str(exc):
                        raise
                    log(root, "blocked", reason=str(exc))
                else:
                    raise RuntimeError("Clashing design committed")
    log(root, "review-complete")


if __name__ == "__main__" and sys.argv[1] == "review":
    asyncio.run(review(Path(sys.argv[2]), sys.argv[3]))


async def integrate(root, app):
    base, blocks, ranges = unseal(root)
    assert read(root / "coordinated.json")["can_commit"]
    revised = coordinate(blocks, ranges)
    assert revised == read(root / "coordinated-blocks.json")
    work = root / "integration"
    async with client(app, work) as call:
        if not (work / "heads.json").exists():
            assert (await restore(call, root / "core/rail.mccad", "main"))["head"] == base
            heads = {}
            for b in blocks:
                branch = b["id"]
                heads[branch] = (await restore(call, root / branch / "proposal.mccad", branch))[
                    "head"
                ]
                assert heads[branch] == read(root / branch / "sealed.json")["revision"]
            dump(work / "heads.json", heads)
        heads = read(work / "heads.json")

        async def merge(branch, tip, name, source):
            result = await call(
                "revision_merge_preview",
                project=PROJECT,
                key=branch + "-" + name,
                branch=branch,
                base=tip,
                source_branch=name,
                source_head=source,
            )
            dump(work / f"{branch}-{name}.json", result)
            print(
                branch,
                name,
                result.get("can_commit"),
                str(result.get("issues", result.get("conflicts")))[:130],
                flush=True,
            )
            return result

        # Deliberately test a gap and a collision on an expendable branch.
        if not (work / "trial-fit.json").exists():
            await call("revision_branch", project=PROJECT, name="trial", revision=base)
            test = base
            narrow = next((p for p in spacing(blocks) if 0 <= p["gap"] < GAP), None)
            if narrow:
                for name in [narrow["first"], narrow["second"]]:
                    test = (await commit(call, await merge("trial", test, name, heads[name])))[
                        "revision"
                    ]
                fit = await call(
                    "assembly_check_fit",
                    project=PROJECT,
                    branch="trial",
                    revision=test,
                    pairs=[
                        {"first": narrow["first"], "second": narrow["second"], "minimum_mm": GAP}
                    ],
                )
                used = {narrow["first"], narrow["second"]}
                nearby = next(
                    (
                        p
                        for p in spacing(blocks)
                        if p["gap"] < 0 and used.intersection([p["first"], p["second"]])
                    ),
                    None,
                )
                if nearby:
                    name = next(k for k in [nearby["first"], nearby["second"]] if k not in used)
                    blocked = await merge("trial", test, name, heads[name])
                    assert not blocked["can_commit"] and any(
                        i["code"] == "SOLID_INTERFERENCE" for i in blocked["issues"]
                    )
            else:
                fit = {}
            dump(work / "trial-fit.json", fit)
        log(root, "merge-start")
        tip = base
        for b in revised:
            name = b["id"]
            state = work / (name + "-merged.json")
            if state.exists():
                tip = read(state)["revision"]
                continue
            source = heads[name]
            if b != read(root / name / "sealed.json")["block"]:
                repair = work / (name + "-repaired.json")
                if not repair.exists():
                    proposal = await call(
                        "change_preview",
                        project=PROJECT,
                        key="adjust-" + name,
                        branch=name,
                        base=source,
                        source=model([b]),
                    )
                    dump(repair, await commit(call, proposal))
                source = read(repair)["revision"]
            accepted = await commit(call, await merge("main", tip, name, source))
            assert accepted["merge_parent"] == source
            dump(state, accepted)
            tip = accepted["revision"]
            log(root, "merged", branch=name, revision=tip)
        await archive(call, root / "review.mccad", "main")
        final = await call("revision_build", project=PROJECT, revision=tip)
        dump(work / "final.json", final)
        await fetch(call, final["handle"], "assembly.step", root / "merged.step")
        pairs = [
            {"first": p["first"], "second": p["second"], "minimum_mm": GAP}
            for p in spacing(revised)
        ]
        tests = []
        for i in range(0, len(pairs), 16):
            tests.append(
                await call(
                    "assembly_check_fit", project=PROJECT, revision=tip, pairs=pairs[i : i + 16]
                )
            )
            dump(work / "fit.json", tests)
    async with client(app, root / "recipient") as call:
        check = await restore(call, root / "review.mccad", "main")
        assert check["head"] == tip
        dump(work / "recipient.json", check)
        log(root, "reopened", revision=tip)


if __name__ == "__main__" and sys.argv[1] == "integrate":
    asyncio.run(integrate(Path(sys.argv[2]), sys.argv[3]))
