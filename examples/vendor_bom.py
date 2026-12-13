"""Build and revise a non-robot fixture, then export exact pack-rounded purchase quantities."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.project_transfer import workspace
from mccad.joints import NUT, SCREWS, WASHER, add_hardware

PROJECT = "sensor-fixture-sourcing"
BASE_POINTS = [(14, 11), (60, 11), (14, 37), (60, 37)]
FIFTH = (37, 24)


def source(extra=False):
    points = BASE_POINTS + ([FIFTH] if extra else [])
    model = {"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}}
    features, parts, occurrence = [model[key] for key in ("features", "parts", "occurrences")]
    for name, z in (("base", -3.175), ("cover", 0)):
        body = name + "_blank"
        features[body] = {"op": "box", "origin": [0, 0, z], "size": [74, 48, 3.175]}
        for i, (x, y) in enumerate(points, 1):
            tool = f"{name}_drill_{i}"
            features[tool] = {"op": "cylinder", "origin": [x, y, z - 1], "height": 5, "radius": 2.3}
            cut = f"{name}_cut_{i}"
            features[cut] = {"op": "cut", "stock": body, "tool": tool}
            body = cut
        parts[name] = {"body": body, "density_kg_m3": 2700}
        occurrence[name] = {"part": name, "origin": [0, 0, 0]}
    add_hardware(model, 12)
    for i, (x, y) in enumerate(points, 1):
        for label, part, z in (
            ("screw", "m4_screw", 4.175),
            ("upper_washer", "m4_washer", 3.175),
            ("lower_washer", "m4_washer", -4.175),
            ("nut", "m4_nut", -6.925),
        ):
            occurrence[f"{label}_{i}"] = {"part": part, "origin": [x, y, z]}
    return {"kind": "custom.v1", "graph": model}


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    async with workspace(out, str(executable) if executable else None) as call:

        async def accept(trial):
            return (
                await call(
                    "change_commit",
                    {"project": PROJECT, "preview": trial["handle"], "revision": trial["revision"]},
                )
            )["revision"]

        async def catalog(sku):
            return (await call("catalog_part_get", {"vendor": "gobilda", "sku": sku}))["offer"]

        def supply(revision):
            return {
                "source": {"kind": "native", "project": PROJECT, "revision": revision},
                "batch": 6,
                "as_of": "2026-12-13",
                "inventory": [{"vendor": "gobilda", "sku": SCREWS[12].sku, "pieces": 2}],
            }

        initial = await call(
            "change_preview", {"project": PROJECT, "key": "four-sites", "source": source()}
        )
        design = await accept(initial)
        make = {
            "method": "make",
            "material": "6061_t6",
            "process": "router",
            "stock_sku": "am-5673",
            "blank_mm": [76, 50, 3.175],
        }
        plates = {"base": make, "cover": make}
        fasteners = {}
        for part, item in (("m4_screw", SCREWS[12]), ("m4_nut", NUT), ("m4_washer", WASHER)):
            fasteners[part] = {
                "method": "buy",
                "offer": await catalog(item.sku),
                "review_basis": "Fixture envelope and order unit selected for this CAD part",
            }
        start = await call(
            "catalog_lock",
            {"project": PROJECT, "base": design, "key": "lock-parts", "parts": plates | fasteners},
        )
        sourced = await accept(start)
        before = await call("bom_generate", supply(sourced))
        added = await call(
            "change_preview",
            {"project": PROJECT, "base": sourced, "key": "add-site", "source": source(extra=True)},
        )
        updated = await accept(added)
        review = await call("bom_generate", supply(updated))
        assert review["bom"]["issue_count"] == 2
        recheck = await call(
            "catalog_lock",
            {"project": PROJECT, "base": updated, "key": "review-plate-stock", "parts": plates},
        )
        final = await accept(recheck)
        after = await call("bom_generate", supply(final))
        assert after["bom"]["issue_count"] == 0
        changes = await call("bom_compare", {"before": before["handle"], "after": after["handle"]})
        worksheet = await call("order_list_export", {"bom": after["handle"]})

    trace = {
        "start": initial,
        "before": before,
        "new_geometry": added,
        "review": review,
        "after": after,
        "changes": changes,
        "worksheet": worksheet,
    }
    for item in trace.values():
        item.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    print(asyncio.run(replay(args.workspace.resolve(), args.app_executable))["after"]["bom"])
