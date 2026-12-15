"""Change a sensor tray mounting pattern over MCP while retaining checks and both STEP outcomes."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from examples.project_transfer import workspace


def loop(**dimensions):
    return {
        "profile": "circle" if "radius" in dimensions else "rectangle",
        "constraints": [
            {"dimension": key, "value": {"value": value, "unit": "mm"}}
            for key, value in dimensions.items()
        ],
    }


def pocket():
    xy = [(22, 12), (78, 12), (82, 16), (82, 48), (78, 52), (22, 52), (18, 48), (18, 16)]
    edges = []
    points = dict(zip("abcdefgh", xy, strict=True))
    for start, end in zip("abcdefgh", "bcdefgha", strict=True):
        edge = {"kind": "line", "start": start, "end": end}
        if end in "cega":
            via = "via_" + end
            x, y = points[start]
            u, v = points[end]
            points[via] = (
                min(x, u) + (1.172 if x < 50 else 2.828),
                min(y, v) + (1.172 if y < 32 else 2.828),
            )
            edge.update(kind="arc", via=via)
        edges.append(edge)
    locks = {
        k + "_" + a: {"kind": a, "point": k, "value": v}
        for k, pt in points.items()
        for a, v in zip("xy", pt, strict=True)
    }
    return {
        "profile": "path",
        "floor_mm": 3,
        "path": {"points": list(points), "segments": edges, "constraints": locks},
    }


def tray():
    return {
        "height_mm": 12,
        "density_kg_m3": 2700,
        "min_wall_mm": 2,
        "outer": loop(x=0, y=0, width=100, depth=64),
        "openings": {
            "recess": pocket(),
            **{
                k: loop(x=x, y=y, radius=3)
                for k, (x, y) in zip("abcd", [(9, 14), (9, 50), (91, 14), (91, 50)], strict=True)
            },
        },
    }


def moves(x):
    return [
        {"op": "sketch.dimension", "id": k, "dimension": "x", "value": {"value": x, "unit": "mm"}}
        for k in "cd"
    ]


async def run(out):
    async with workspace(out / "workspace", None) as call:
        result = await call("profile_compose", tray())
        assert result["status"] == "compiled", result
        project = "sensor-tray"
        base = None
        previous = None
        for name, x in [("original", 91), ("rejected", 86), ("revised", 88)]:
            changes = (
                {"base": base, "operations": moves(x)} if base else {"source": result["source"]}
            )
            preview = await call("change_preview", dict(project=project, key=name, **changes))
            print(
                name,
                preview["can_commit"],
                preview["profile_walls"]["plate"]["limiting"],
                flush=True,
            )
            assert preview["can_commit"] == (name != "rejected")
            if preview["can_commit"]:
                accepted = await call(
                    "change_commit",
                    {
                        "project": project,
                        "revision": preview["revision"],
                        "preview": preview["handle"],
                    },
                )
                base = accepted["revision"]
                if name == "original":
                    previous = await call(
                        "revision_recheck",
                        {
                            "project": project,
                            "revision": base,
                            "sheets": [
                                {
                                    "target": "part",
                                    "part": "plate",
                                    "section": {"axis": "z", "at_mm": 6, "dxf": True},
                                    "title": "Sensor tray",
                                }
                            ],
                        },
                    )
            root = out / "workspace" / "v2" / preview["run"]
            shutil.copyfile(root / "assembly.step", out / (name + ".step"))
            preview.pop("handle")
            (out / (name + ".json")).write_text(json.dumps(preview, indent=2))
        checked = await call(
            "revision_recheck",
            {"project": project, "revision": base, "previous_review": previous["handle"]},
        )
        assert checked["recheck"]["opening_changes"]["removed"]["count"] == 2
        assert checked["recheck"]["opening_changes"]["added"]["count"] == 2
        root = out / "workspace" / "v2" / checked["run"]
        for f in [
            "drawing.pdf",
            "section-1.dxf",
            "drawing-report.json",
            "revision-impact.json",
            "bom.csv",
            "bom.json",
            "source.json",
        ]:
            shutil.copyfile(root / f, out / f)
        assert checked["recheck"]["impact"]["direct_features"] == ["c", "d"]
        packet = await call(
            "fabrication_packet",
            {
                "source": {"kind": "native", "project": project, "revision": base},
                "profile": "mill_review",
                "drawings": checked["handle"],
                "bom": checked["handle"],
            },
        )
        assert packet["shop_release"]["state"] == "blocked"
        issues = await call("issue_list", {"handle": packet["handle"]})
        assert "changed_hole_pattern" in {row["code"] for row in issues["issues"]}
        return base


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    asyncio.run(run(parser.parse_args().out.resolve()))
