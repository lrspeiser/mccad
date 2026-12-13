"""Author an inspection fixture and resolve the mass limit through material selection."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.project_transfer import workspace

PROJECT = "optical-inspection-fixture"
LIMIT = 115


def fixture():
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "base_blank": {"op": "box", "origin": [0, 0, 0], "size": [110, 52, 6]},
                "riser_blank": {"op": "box", "origin": [0, 0, 0], "size": [20, 18, 6]},
            },
            "parts": {
                "base": {"body": "base_blank", "density_kg_m3": 2700},
                "riser": {"body": "riser_blank", "density_kg_m3": 7900},
            },
            "occurrences": {
                "base": {"part": "base", "origin": [0, 0, 0]},
                "near_riser": {"part": "riser", "origin": [66, 5, 6]},
                "far_riser": {"part": "riser", "origin": [87, 29, 6]},
            },
        },
    }


def aluminum():
    return {"material": "6061_t6", "stock_sku": "am-5675", "process": "machining"}


async def replay(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for this replay")
    async with workspace(out, str(executable) if executable else None) as call:

        async def accept(option):
            result = await call(
                "change_commit",
                {"project": PROJECT, "preview": option["handle"], "revision": option["revision"]},
            )
            return result["revision"]

        initial = await call(
            "change_preview", {"project": PROJECT, "key": "fixture", "source": fixture()}
        )
        revision = await accept(initial)
        catalog = await call(
            "material_lookup", {"query": "6061", "min_stock_mm": 6, "process": "machining"}
        )
        assert catalog["materials"][0]["stock"][0]["sku"] == "am-5675"
        steel = await call(
            "material_assign",
            {
                "project": PROJECT,
                "key": "fit-steel",
                "base": revision,
                "max_mass_g": LIMIT,
                "parts": {
                    "base": aluminum(),
                    "riser": {
                        "material": "304_stainless",
                        "process": "machining",
                    },
                },
            },
        )
        assert steel["mass_review"]["status"] == "over_limit"
        revision = await accept(steel)
        light = await call(
            "material_assign",
            {
                "project": PROJECT,
                "key": "fit-aluminum",
                "base": revision,
                "parts": {"riser": aluminum()},
            },
        )
        assert light["mass_review"]["status"] == "within_limit"
        revision = await accept(light)
        pin = {"kind": "native", "project": PROJECT, "revision": revision}
        accepted = await call("mass_properties", {"source": pin})
        make = {"method": "make", "material": "6061_t6", "stock_sku": "am-5675", "process": "mill"}
        bill = await call(
            "bom_generate",
            {
                "source": pin,
                "assignments": {
                    "base": make | {"blank_mm": [112, 54, 6.35]},
                    "riser": make | {"blank_mm": [22, 20, 6.35]},
                },
            },
        )
        assert bill["bom"]["issue_count"] == 0 and bill["bom"]["order_lines"] == 1
        assert accepted["mass_review"] == light["mass_review"]
        assert abs(bill["bom"]["known_mass_g_per_unit"] - accepted["mass_g"]) < 1e-7
        revision_file = await call("project_bundle", {"project": PROJECT, "revision": revision})
    trace = {
        "initial": initial,
        "steel": steel,
        "aluminum": light,
        "accepted": accepted,
        "bom": bill,
        "archive": revision_file,
        "catalog": catalog,
    }
    for event in trace.values():
        event.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    print(
        asyncio.run(replay(args.workspace.resolve(), args.app_executable))["accepted"][
            "mass_review"
        ]
    )
