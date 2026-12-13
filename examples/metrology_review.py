"""Trace a bore and its exact service clearance across a checked CAD edit."""

import argparse
import asyncio
import json
import math
from pathlib import Path

import cadquery as cq

from examples.project_transfer import fixture, intent, width, workspace

PROJECT = "measured-fixture"


def compact(report):
    return {key: value for key, value in report.items() if key != "handle"}


async def replay(out, executable=None):
    async with workspace(out, executable) as call:
        first = fixture()
        first["graph"]["features"]["outline"]["size"][0] = 66
        initial = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "initial-fixture",
                "source": first,
                "metadata": intent(),
            },
        )

        async def apply(draft):
            return await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": draft["handle"],
                    "revision": draft["revision"],
                },
            )

        await apply(initial)
        source = {"kind": "native", "project": PROJECT, "revision": initial["revision"]}
        edges = await call(
            "geometry_query", {"source": source, "kind": "edge", "occurrence": "front"}
        )
        hole = next(
            row["reference"]
            for row in edges["items"]
            if row["geometry"] == "CIRCLE" and math.dist(row["origin_mm"], [12, 18, 8]) < 1e-6
        )
        pick = await call(
            "geometry_query",
            {
                "source": source,
                "kind": "face",
                "occurrence": "front",
                "at_mm": [3, 4, 8],
            },
        )
        face = pick["match"]["reference"]

        async def inspect(pin, bore):
            rows = await call("geometry_query", {"source": pin})
            front, rear = [row["reference"] for row in rows["items"]]
            report = await call(
                "geometry_measure",
                {
                    "source": pin,
                    "publish": True,
                    "checks": [
                        {
                            "id": "service_gap",
                            "metric": "distance",
                            "first": front,
                            "second": rear,
                            "min_value": 12.0,
                        },
                        {
                            "id": "mounting_hole",
                            "metric": "radius",
                            "first": bore,
                            "min_value": 2.99,
                            "max_value": 3.01,
                        },
                        {"id": "front_bounds", "metric": "bounds", "first": front},
                    ],
                },
            )
            assembly = out / "v2" / report["bundle"]["run"] / "assembly.step"
            solids = sorted(
                cq.importers.importStep(str(assembly)).solids().vals(), key=lambda s: s.Center().x
            )
            assert len(solids) == 2 and all(s.isValid() for s in solids)
            gap = solids[1].BoundingBox().xmin - solids[0].BoundingBox().xmax
            assert math.isclose(gap, report["measurements"][0]["value"], abs_tol=1e-5)
            report["reopened_gap_mm"] = gap
            return report

        before = await inspect(source, hole)
        assert not before["checks_passed"]
        revised = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "open-service-gap",
                "base": initial["revision"],
                "operations": [width(60)],
            },
        )
        await apply(revised)
        target = source | {"revision": revised["revision"]}
        bore_match = await call(
            "reference_resolve", {"source": source, "target": target, "reference": hole}
        )
        pending = await call(
            "reference_resolve", {"source": source, "target": target, "reference": face}
        )
        assert bore_match["status"] == "resolved" and pending["status"] == "ambiguous"
        after = await inspect(target, bore_match["match"]["reference"])
        assert after["checks_passed"]
        published = await call(
            "project_bundle", {"project": PROJECT, "revision": revised["revision"]}
        )
        if executable:
            await call(
                "desktop_present", {"handle": after["bundle"]["handle"], "highlights": ["front"]}
            )

    for result in (before, after):
        result["bundle"] = compact(result["bundle"])
    trace = {
        "before": before,
        "after": after,
        "analytic_reference": bore_match,
        "changed_face": pending,
        "project_archive": compact(published),
    }
    (out / "metrology-evidence.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app")
    args = parser.parse_args()
    trace = asyncio.run(replay(args.output.resolve(), args.app))
    print(trace["after"]["source"]["revision"], trace["after"]["reopened_gap_mm"])
