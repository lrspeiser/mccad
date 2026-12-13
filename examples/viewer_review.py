"""Compare two exact previews and resolve a collision in the Mac viewer."""

import argparse
import asyncio
import json
from pathlib import Path

import cadquery as cq

from examples.project_transfer import fixture, intent, width, workspace

PROJECT = "comparison-fixture"


def target(bundle):
    return {"kind": "bundle", "handle": bundle["handle"]}


def compact(bundle):
    return {key: value for key, value in bundle.items() if key != "handle"}


async def replay(out, executable, wait_for_viewer):
    async with workspace(out, executable) as call:

        async def accepted(draft):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": draft["handle"],
                    "revision": draft["revision"],
                },
            )

        async def receipt(queued):
            for _ in range(60):
                result = await call("viewer_context", {"command": queued["command"]})
                state = result["receipt"]["status"]
                if state == "applied":
                    return result
                if state == "rejected":
                    raise RuntimeError(result["receipt"])
                await asyncio.sleep(0.25)
            raise TimeoutError(
                "Start the Mac viewer in the same workspace. Viewer command is still queued."
            )

        initial = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "initial-fixture",
                "source": fixture(),
                "metadata": intent(),
            },
        )
        await accepted(initial)
        source = {"kind": "native", "project": PROJECT, "revision": initial["revision"]}
        opened = await call("viewer_open", {"target": source})
        assert opened["view"]["revision"] == initial["revision"]
        if wait_for_viewer:
            state = await receipt(opened)
            assert state["revision"] == initial["revision"]

        async def preview(label, extent):
            return await call(
                "change_preview",
                {
                    "project": PROJECT,
                    "key": label,
                    "base": initial["revision"],
                    "operations": [width(extent)],
                },
            )

        blocked = await preview("blocked-wide-fixture", 82)
        repaired = await preview("clearance-repair", 60)
        assert not blocked["can_commit"] and repaired["can_commit"]
        issues = await call("issue_list", {"handle": blocked["handle"]})
        conflict = next(row for row in issues["issues"] if row["code"] == "SOLID_INTERFERENCE")
        assert abs(conflict["detail"]["volume_mm3"] - 2016) < 1e-6
        compare = await call(
            "viewer_compare", {"baseline": target(blocked), "candidate": target(repaired)}
        )
        assert (
            compare["baseline"]["interference_count"] == 1
            and compare["candidate"]["interference_count"] == 0
        )
        assert [row["occurrence"] for row in compare["difference"]["changes"]] == ["front", "rear"]
        context = {}
        if wait_for_viewer:
            state = await receipt(compare)
            viewport = state["viewport"]
            assert viewport["camera"] == viewport["baseline_camera"]
            assert viewport["baseline_run"] == blocked["run"]
            highlight = await call(
                "viewer_highlight",
                {
                    "handle": blocked["handle"],
                    "issue": conflict["id"],
                },
            )
            mark = await receipt(highlight)
            assert set(mark["viewport"]["baseline_highlighted"]) == {"front", "rear"}
            top = await call(
                "viewer_set_view",
                {
                    "run": repaired["run"],
                    "preset": "top",
                    "projection": "parallel",
                    "display": "wireframe",
                    "section": {"axis": "y", "at_mm": 18, "keep": "lower"},
                },
            )
            top_state = await receipt(top)
            assert top_state["viewport"]["camera"] == top_state["viewport"]["baseline_camera"]
            assert top_state["viewport"]["display"] == "wireframe"
            assert top_state["viewport"]["section"]["at_mm"] == 18
            context.update(comparison=state, highlight=mark, section=top_state)
            restored = await call(
                "viewer_set_view",
                {
                    "run": repaired["run"],
                    "preset": "isometric",
                    "display": "solid",
                    "section": "off",
                },
            )
            final_view = await receipt(restored)
            assert final_view["viewport"]["camera"] == final_view["viewport"]["baseline_camera"]
            assert "section" not in final_view["viewport"]
            context["solid"] = final_view

        final = await accepted(repaired)
        portable = await call("project_bundle", {"project": PROJECT, "revision": final["revision"]})
        step = out / "v2" / repaired["run"] / "assembly.step"
        parts = sorted(
            cq.importers.importStep(str(step)).solids().vals(), key=lambda s: s.Center().x
        )
        assert len(parts) == 2 and all(shape.isValid() for shape in parts)
        gap = parts[1].BoundingBox().xmin - parts[0].BoundingBox().xmax
        assert abs(gap - 15) < 1e-6

    public = {
        "initial": compact(initial),
        "blocked": compact(blocked),
        "repaired": compact(repaired),
        "comparison": {k: v for k, v in compare.items() if not k.endswith("_handle")},
        "issue": conflict,
        "viewer": context,
        "accepted": final["revision"],
        "service_gap_mm": gap,
        "project_archive": compact(portable),
    }
    (out / "viewer-evidence.json").write_text(json.dumps(public, indent=2) + "\n")
    return public


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app", required=True)
    parser.add_argument("--wait-for-viewer", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(replay(args.output.resolve(), args.app, args.wait_for_viewer))
    print(result["accepted"], result["service_gap_mm"])
