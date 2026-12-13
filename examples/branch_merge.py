"""Merge real edits from two isolated CAD workspaces through a signed review."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path

from examples.project_transfer import PROJECT, checked_edit, fixture, intent, width, workspace


def place_rear(x):
    return {"op": "occurrence.place", "id": "rear", "origin_mm": [x, 0, 0]}


async def save_archive(call, output, branch="main"):
    result = await call("project_bundle", {"project": PROJECT, "branch": branch})
    payload = bytearray()
    while len(payload) < result["size"]:
        response = await call(
            "artifact_read",
            {"handle": result["handle"], "name": result["name"], "offset": len(payload)},
        )
        payload.extend(base64.b64decode(response["base64"], validate=True))
    assert hashlib.sha256(payload).hexdigest() == result["sha256"][result["name"]]
    output.write_bytes(payload)


async def restore_archive(call, path, branch="main"):
    payload = path.read_bytes()
    source = {
        "format": "mccad",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    for offset in range(0, len(payload), 46080):
        await call(
            "artifact_register",
            source
            | {
                "offset": offset,
                "data_base64": base64.b64encode(payload[offset : offset + 46080]).decode(),
            },
        )
    return await call("project_import", source | {"branch": branch})


async def run(out, executable=None):
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    initial_meta = intent()
    initial_meta["requirements"]["service_gap"]["target"]["value"] = 4
    shared = out / "common.mccad"
    tight = out / "service-tight.mccad"
    repaired = out / "service-repaired.mccad"
    alternative = out / "alternate-width.mccad"
    finished = out / "merged-fixture.mccad"
    async with workspace(out / "author", executable) as call:
        original, base = await checked_edit(
            call, {"key": "initial", "source": fixture(), "metadata": initial_meta}
        )
        await save_archive(call, shared)
        main, widened = await checked_edit(
            call, {"key": "author-width", "base": base["revision"], "operations": [width(54)]}
        )

    async with workspace(out / "supplier", executable) as call:
        restored = await restore_archive(call, shared)
        assert restored["head"] == base["revision"]
        await call(
            "revision_branch", {"project": PROJECT, "name": "service", "revision": base["revision"]}
        )
        moved, narrow = await checked_edit(
            call,
            {
                "key": "service-close",
                "branch": "service",
                "base": base["revision"],
                "operations": [place_rear(52)],
            },
        )
        await save_archive(call, tight, "service")
        _, moved_again = await checked_edit(
            call,
            {
                "key": "service-repair",
                "branch": "service",
                "base": narrow["revision"],
                "operations": [place_rear(62)],
            },
        )
        await save_archive(call, repaired, "service")
        await call(
            "revision_branch",
            {"project": PROJECT, "name": "alternate", "revision": base["revision"]},
        )
        await checked_edit(
            call,
            {
                "key": "alternate-width",
                "branch": "alternate",
                "base": base["revision"],
                "operations": [width(56)],
            },
        )
        await save_archive(call, alternative, "alternate")

    async with workspace(out / "author", executable) as call:
        branches = {}
        for name, file in (
            ("near-stop", tight),
            ("clear-stop", repaired),
            ("second-width", alternative),
        ):
            imported = await restore_archive(call, file, name)
            branches[name] = imported["head"]
        assert branches["clear-stop"] == moved_again["revision"]

        async def merge(name, **params):
            return await call(
                "revision_merge_preview",
                {
                    "project": PROJECT,
                    "key": name,
                    "branch": "main",
                    "base": widened["revision"],
                    "source_branch": name,
                    "source_head": branches[name],
                    **params,
                },
            )

        textual = await merge("second-width")
        assert textual["conflicts"][0]["path"] == "/source/graph/features/outline/size/0"
        clash = await merge("near-stop")
        assert not clash["can_commit"] and clash["issues"][0]["code"] == "SOLID_INTERFERENCE"
        try:
            await call(
                "change_commit",
                {"project": PROJECT, "preview": clash["handle"], "revision": clash["revision"]},
            )
        except RuntimeError as exc:
            if "SOLID_INTERFERENCE" not in str(exc):
                raise
        else:
            raise RuntimeError("A clashing merge was accepted")
        chosen = await merge("clear-stop")
        assert chosen["can_commit"]
        accepted = await call(
            "change_commit",
            {
                "project": PROJECT,
                "preview": chosen["handle"],
                "revision": chosen["revision"],
            },
        )
        assert accepted["merge_parent"] == moved_again["revision"]
        await save_archive(call, finished)
        final = await call("revision_build", {"project": PROJECT, "revision": accepted["revision"]})

    async with workspace(out / "recipient", executable) as call:
        handoff = await restore_archive(call, finished)
        assert handoff["head"] == accepted["revision"]
        lineage = await call(
            "revision_read", {"project": PROJECT, "revision": accepted["revision"]}
        )
        assert lineage["merge_parent"] == accepted["merge_parent"]
    for event in (clash, chosen, final):
        event.pop("handle")
    trace = {
        "original": original,
        "author": main,
        "supplier": moved,
        "conflict": textual,
        "clash": clash,
        "chosen": chosen,
        "accepted": accepted,
        "final": final,
        "handoff": handoff,
    }
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    executable = os.fspath(args.app_executable.resolve()) if args.app_executable else None
    print(asyncio.run(run(args.workspace, executable))["accepted"]["revision"])
