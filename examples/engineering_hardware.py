"""Illustrative quote and rating fixtures. These are not supplier specifications."""

import asyncio
import json
import shutil
import sys
from pathlib import Path

from examples.bolt_joint import FIXTURE_RATING, PROJECT, WIDER, case, fixture
from examples.project_transfer import workspace


def inputs(revision):
    data = case(revision, 5, WIDER)

    def offer(sku, price, available=10, day="2026-01-15"):
        return {
            "vendor": "fixture",
            "sku": sku,
            "item": "Illustrative M5 envelope",
            "pack_qty": 10,
            "pack_price_minor": price,
            "lead_days": 4,
            "currency": "USD",
            "available_packs": available,
            "observed_on": day,
            "product_url": "https://example.org/" + sku,
            "basis": "user_snapshot",
            "provenance": FIXTURE_RATING,
        }

    def cycles(limit):
        return {
            "high": "eccentric_shear",
            "low": "centered_pull",
            "cycles": 1000,
            "max_axial_range_n": 180,
            "max_shear_range_n": limit,
            "basis": FIXTURE_RATING,
        }

    def alt(name, offer, bolt_changes, cycle_limit=1100):
        return {
            "bolts": data["bolts"] | {"designation": name} | bolt_changes,
            "offer": offer,
            "cycles": cycles(cycle_limit),
            "friction": data["friction"],
        }

    return data | {
        "as_of": "2026-01-20",
        "batch": 8,
        "offer": offer("BASE", 700),
        "cycles": cycles(1100),
        "alternatives": [
            alt("Lower declared strength", offer("LIGHT", 500), {"tensile_allowable_mpa": 145}),
            alt(
                "Limited thread length",
                offer("SHORT", 600, 0),
                {"threads": data["bolts"]["threads"] | {"thread_from_tip_mm": 4.5}},
            ),
            alt(
                "Stale offer and lower cyclic rating", offer("OLD", 420, day="2025-05-20"), {}, 300
            ),
            alt("Equivalent fixture ratings", offer("ALT", 610), {}),
        ],
    }


async def run(out):
    async with workspace(out / "workspace", None) as call:
        trial = await call(
            "change_preview", {"project": PROJECT, "key": "wide", "source": fixture(5, WIDER)}
        )
        accepted = await call(
            "change_commit",
            {"project": PROJECT, "preview": trial["handle"], "revision": trial["revision"]},
        )
        result = await call("joint_compare", inputs(accepted["revision"]))
        root = out / "workspace" / "v2" / result["run"]
        for file in [
            "assembly.step",
            "substitution-review.json",
            "fastener-checks.json",
            "substitutes.json",
        ]:
            shutil.copyfile(root / file, out / file)
        issues = await call("issue_list", {"handle": result["handle"]})
        (out / "issues.json").write_text(json.dumps(issues, indent=2))
        for v in result["comparison"]["variants"]:
            print(
                v["sku"], v["static"], v["cycles"], v["engagement_mm"], v["flags"], v["cost_minor"]
            )
        return result["comparison"]["variants"]


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]).resolve()))
