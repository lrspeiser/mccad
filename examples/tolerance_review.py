"""Show why nominal assembly clearance can fail at the tolerance limits."""

import argparse
import asyncio
import json
from pathlib import Path

import cadquery as cq

from examples.project_transfer import fixture, intent, width, workspace

PROJECT = "tolerance-fixture"
DRAWING = {"kind": "drawing", "record": "Versioned demonstration dimension schedule TF-01 rev A"}
ASSUMED = {"kind": "assumption", "record": "Illustrative process model for this digital fixture"}


def collect_gap(out, bundle):
    path = out / "v2" / bundle["run"] / "assembly.step"
    solids = sorted(cq.importers.importStep(str(path)).solids().vals(), key=lambda s: s.Center().x)
    assert len(solids) == 2 and all(s.isValid() for s in solids)
    return solids[1].BoundingBox().xmin - solids[0].BoundingBox().xmax


def place(pitch):
    return {"op": "occurrence.place", "id": "rear", "origin_mm": [pitch, 0, 0]}


def compact(bundle):
    return {k: value for k, value in bundle.items() if k != "handle"}


async def replay(out, executable=None):
    async with workspace(out, executable) as call:
        model = fixture()
        model["graph"]["features"]["outline"]["size"][0] = 64
        model["graph"]["occurrences"]["rear"]["origin"][0] = 76.4
        model["graph"]["parts"]["plate"]["connectors"] = {"seat": {"origin": [0, 0, 0]}}
        requirements = intent()
        initial = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "nominal-fixture",
                "source": model,
                "metadata": requirements,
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

        async def inspect(revision):
            source = {"kind": "native", "project": PROJECT, "revision": revision}
            selection = await call("geometry_query", {"source": source})
            front = next(
                row["reference"]
                for row in selection["items"]
                if row["reference"]["occurrence"] == "front"
            )

            def datum(name):
                return {
                    "source_id": selection["source_id"],
                    "occurrence": name,
                    "kind": "connector",
                    "key": "seat",
                }

            quantities = [
                {
                    "id": "plate_pitch",
                    "nominal": {
                        "basis": "cad",
                        "metric": "distance",
                        "first": datum("front"),
                        "second": datum("rear"),
                    },
                    "lower_offset_mm": -0.2,
                    "upper_offset_mm": 0.2,
                    "tolerance_evidence": DRAWING,
                    "process": {
                        "distribution": "normal",
                        "mean_offset_mm": -0.03,
                        "sigma_mm": 0.06,
                        "evidence": ASSUMED,
                    },
                },
                {
                    "id": "front_width",
                    "nominal": {"basis": "cad", "metric": "span", "first": front, "axis": "x"},
                    "lower_offset_mm": -0.35,
                    "upper_offset_mm": 0.35,
                    "tolerance_evidence": DRAWING,
                    "process": {
                        "distribution": "normal",
                        "mean_offset_mm": 0.05,
                        "sigma_mm": 0.11,
                        "evidence": ASSUMED,
                    },
                },
            ]
            report = await call(
                "tolerance_evaluate",
                {
                    "source": source,
                    "quantities": quantities,
                    "stacks": [
                        {
                            "id": "service_clearance",
                            "coefficients": {"plate_pitch": 1, "front_width": -1},
                            "min_mm": 12,
                        }
                    ],
                    "statistics": {
                        "dependence": "correlated_normal",
                        "correlations": [
                            {
                                "first": "plate_pitch",
                                "second": "front_width",
                                "rho": 0.25,
                                "evidence": ASSUMED,
                            },
                        ],
                    },
                },
            )
            gap = collect_gap(out, report["bundle"])
            row = report["stack_checks"][0]
            assert abs(row["nominal_mm"] - gap) < 1e-7
            report["reopened_nominal_gap_mm"] = gap
            return report

        async def corners(revision, pitch, report):
            results = {}
            case = report["stack_checks"][0]["worst_case"]
            for end, sign in [("min", -1), ("max", 1)]:
                moved, broad = pitch + sign * 0.2, 64 - sign * 0.35
                preview = await call(
                    "change_preview",
                    {
                        "project": PROJECT,
                        "key": f"corner-{pitch}-{end}",
                        "base": revision,
                        "operations": [place(moved), width(broad)],
                    },
                )
                actual = collect_gap(out, preview)
                assert abs(actual - case[f"{end}_mm"]) < 1e-7
                results[end] = {
                    "reopened_gap_mm": actual,
                    "pitch_mm": moved,
                    "width_mm": broad,
                    "bundle": compact(preview),
                }
            return results

        before = await inspect(initial["revision"])
        assert (
            before["stack_checks"][0]["nominal_check"]["passed"]
            and not before["worst_case_checks_passed"]
        )
        before["corner_readback"] = await corners(initial["revision"], 76.4, before)
        revised = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "increase-mount-pitch",
                "base": initial["revision"],
                "operations": [place(76.9)],
            },
        )
        await apply(revised)
        after = await inspect(revised["revision"])
        assert after["worst_case_checks_passed"]
        after["corner_readback"] = await corners(revised["revision"], 76.9, after)
        portable = await call(
            "project_bundle", {"project": PROJECT, "revision": revised["revision"]}
        )
        if executable:
            await call(
                "desktop_present",
                {"handle": after["bundle"]["handle"], "highlights": ["front", "rear"]},
            )

    for report in (before, after):
        report["bundle"] = compact(report["bundle"])
    proof = {"before": before, "after": after, "project_archive": compact(portable)}
    (out / "tolerance-evidence.json").write_text(json.dumps(proof, indent=2) + "\n")
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app")
    args = parser.parse_args()
    result = asyncio.run(replay(args.output.resolve(), args.app))
    print(result["after"]["source"]["revision"], result["after"]["stack_checks"][0]["worst_case"])
