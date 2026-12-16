"""Replay unchanged cuts after a design edit, then repair the stale tool coordinates."""

import argparse
import asyncio
import shutil
from pathlib import Path

from examples.indexed_fixture import PROJECT, block, inspection, sequence
from examples.project_transfer import workspace


async def run(out, exe=None):
    root = out / "workspace"
    async with workspace(root, exe) as call:

        async def edit(x, base=None):
            part = block()
            part["graph"]["features"]["back_hole"]["origin"][0] = x
            preview = await call(
                "change_preview",
                {"project": PROJECT, "key": "bore" + str(x), "source": part, "base": base},
            )
            assert preview["can_commit"]
            rev = preview["revision"]
            await call(
                "change_commit", {"project": PROJECT, "revision": rev, "preview": preview["handle"]}
            )
            return rev

        async def review(label, req):
            result = await call("revision_recheck", req)
            evidence = result["recheck"]
            machining = result["machining_review"]
            print(
                label,
                evidence["evidence"]["manufacturing"],
                evidence["impact"]["direct_features"],
                flush=True,
            )
            assert evidence["evidence"]["manufacturing"] == (
                "blocked" if label == "stale" else "passed"
            )
            if label == "stale":
                assert (
                    evidence["parent_review_sha256"]
                    and "back_hole" in evidence["impact"]["direct_features"]
                )
                rows = await call("issue_list", {"handle": result["handle"]})
                assert {"EXCESS_UNCUT_STOCK", "TARGET_GOUGED"} <= {
                    r["code"] for r in rows["issues"]
                }
            packet = await call(
                "fabrication_packet",
                {
                    "source": {"kind": "native", "project": PROJECT, "revision": req["revision"]},
                    "profile": "mill_review",
                    "drawings": result["handle"],
                    "bom": result["handle"],
                },
            )
            assert (packet["shop_release"]["state"] == "blocked") == (label == "stale")
            dest = out / label
            dest.mkdir(exist_ok=True)
            for file in (
                "assembly.step",
                "drawing.pdf",
                "revision-impact.json",
                "machining-review.json",
            ):
                shutil.copyfile(root / "v2" / result["run"] / file, dest / file)
            for file in (
                "shop-packet.json",
                "indexed-base-setup-2-cam-remaining.step",
                "indexed-base-setup-2-cam-target.step",
            ):
                shutil.copyfile(root / "v2" / packet["run"] / file, dest / file)
            assert machining["handle"].split(".")[0] != result["run"]
            return result

        rev = await edit(60)
        first = await review("original", inspection(rev) | {"machining": sequence(rev, "correct")})
        next_rev = await edit(46, rev)
        await review(
            "stale", {"project": PROJECT, "revision": next_rev, "previous_review": first["handle"]}
        )
        updated = sequence(next_rev, "correct")
        updated["setups"][1]["operations"][0]["center_mm"][0] = 46
        return await review("repaired", inspection(next_rev) | {"machining": updated})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--executable")
    args = cli.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
