"""Recheck a recorded blind trial through independent authenticated Outpace MCP clients."""

import argparse
import asyncio
import itertools
import json
from contextlib import AsyncExitStack
from pathlib import Path

from examples.blind_seat import model
from examples.team_review import PROJECT, accept, administrative_actor, host, invite, peer


async def run(folder, origin, cert, trust, admin, trial, app):
    # Work on a fresh fixture with each attachment already present. Design edits are placements.
    roles = trial["roles"]
    blocks = [r["design"] for r in roles]
    names = [b["id"] for b in blocks]
    assert len(set(names)) == len(names) == 10
    grants = {name: invite(folder, origin, trust, admin, name, "editor") for name in names}
    grants["reviewer"] = invite(folder, origin, trust, admin, "reviewer", "approver")
    async with AsyncExitStack() as stack:
        calls = {}
        for name, token in grants.items():
            calls[name], tools = await stack.enter_async_context(
                peer(folder / name, app, origin, cert, token)
            )
            assert ("assembly_promote" in tools) == (name == "reviewer")
        lead = calls[names[0]]
        approved = calls["reviewer"]
        shared = {"project": PROJECT}
        original = [dict(b, x=(j - 4.5) * 70) for j, b in enumerate(blocks)]
        draft = await lead(
            "change_preview", shared | {"key": "baseline", "source": model(original)}
        )
        await lead("change_commit", accept(draft))
        base = shared | {"base": draft["revision"]}

        def move(b, x):
            return {
                "op": "occurrence.place",
                "id": b["id"],
                "origin_mm": [x - b["width"] / 2, -363 - b["depth"] / 2, 111],
            }

        async def save(index):
            b = blocks[index]
            role = roles[index]
            target = b["x"] - b["width"] / 2
            return await calls[b["id"]](
                "subsystem_draft",
                shared
                | {
                    "subsystem": b["id"],
                    "title": role["label"],
                    "goals": {
                        "goal": role["goal"],
                        "interfaces": [b["id"]],
                        "targets": [{"occurrence": b["id"], "axis": "x", "target_mm": target}],
                    },
                    "change": base | {"key": "draft-" + b["id"], "operations": [move(b, b["x"])]},
                },
            )

        private = await asyncio.gather(*(save(i) for i in range(len(roles))))
        for key, seat in zip(names, private, strict=True):
            assert [
                r["draft"] for r in (await calls[key]("subsystem_versions", base))["drafts"]
            ] == [seat["draft"]]
        ids = [r["draft"] for r in private]
        await lead(
            "subsystem_versions", shared | {"draft": ids[1]}, fails="Unknown subsystem draft"
        )
        print("10 private versions. Peer read refused.", flush=True)
        await asyncio.gather(
            *(
                calls[k]("subsystem_submit", shared | {"draft": r, "action": "submit"})
                for k, r in zip(names, ids, strict=True)
            )
        )
        inputs = base | {
            "drafts": ids,
            "clearances": [
                {"first": a, "second": b, "minimum_mm": 8}
                for a, b in itertools.combinations(names, 2)
            ],
        }
        collision = await lead("assembly_integrate", inputs)
        print(collision["status"], len(collision.get("details", [])), flush=True)
        assert collision["status"] == "blocked" and len(collision["details"]) == 8
        changes = [move(r["design"], r["revised_x"]) for r in roles]
        narrow = await lead(
            "assembly_integrate", inputs | {"positions": [changes[0], *changes[3:]]}
        )
        print(narrow["summary"], narrow["details"][:1], flush=True)
        assert narrow["status"] == "blocked" and any(
            abs(p["distance_mm"] - 1) < 1e-5 and not p["passed"] for p in narrow["clearances"]
        )
        result = await lead("assembly_integrate", inputs | {"positions": changes})
        print(result["status"], result["summary"], flush=True)
        assert len(result["clearances"]) == 45 and all(p["passed"] for p in result["clearances"])
        state = result["review"]

        def pin():
            return {k: state[k] for k in ("project", "candidate", "revision", "version")}

        first = pin()
        await lead(
            "assembly_decide",
            first | {"subsystem": names[1], "decision": "accept", "reason": "unauthorized"},
            fails="Only the subsystem owner",
        )

        async def vote(name, decision, reason):
            return await calls[name](
                "assembly_decide",
                pin() | {"subsystem": name, "decision": decision, "reason": reason},
            )

        for role in roles:
            feedback = role["review"]
            state = await vote(
                role["id"],
                "hold" if feedback and not feedback["accept"] else "accept",
                feedback["explanation"] if feedback else "Unchanged position in the test fixture.",
            )
        assert state["status"] == "held"
        await approved("assembly_promote", pin(), fails="Every subsystem owner")
        await approved("assembly_promote", first, fails="Review changed")
        assert (await lead("revision_read", shared))["revision"] == base["base"]
        print("Holds protect main. Foreign and stale decisions rejected.", flush=True)
        # Exercise the happy path on a disposable test server only, separately from the actual votes.
        hold_state = state
        for r in hold_state["roles"]:
            if r["decision"] == "hold":
                state = await vote(
                    r["subsystem"], "accept", "Test-only approval to verify the promotion path."
                )
        assert state["status"] == "ready"
        final = await approved("assembly_promote", pin())
        assert (
            (await lead("revision_read", shared))["revision"]
            == final["revision"]
            == result["review"]["revision"]
        )
        assert (await lead("assembly_candidates", shared))["approved"]["revision"] == final[
            "revision"
        ]
        print("Test-only promotion verified.", flush=True)
        (folder / "trial.json").write_text(
            json.dumps(
                {
                    "collision": collision,
                    "gap": narrow,
                    "review": result,
                    "original_votes": hold_state,
                    "synthetic_approval": final,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--app")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    owner = administrative_actor(out / "server", PROJECT, "owner", 3600)
    with host(out, owner) as (url, ca, verify):
        asyncio.run(run(out, url, ca, verify, owner, json.loads(args.trial.read_text()), args.app))
