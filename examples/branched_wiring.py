"""Fix a moving service slide, a swapped return and an overloaded feed in a native revision."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from examples.project_transfer import workspace


def blocks():
    bodies = {
        "source": ([12, 16, 20], [0, 26, 0]),
        "hub": ([14, 48, 20], [55, 10, 0]),
        "probe": ([20, 18, 20], [145, 9, 0]),
        "display": ([20, 18, 20], [145, 41, 0]),
        "slide": ([12, 8, 10], [98, 0, 5]),
    }
    graph = {"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}}
    for key, (size, origin) in bodies.items():
        graph["features"][key] = {"op": "box", "origin": [0, 0, 0], "size": size}
        graph["parts"][key] = {"body": key, "density_kg_m3": 1250}
        graph["occurrences"][key] = {"part": key, "origin": origin}
    return {"kind": "custom.v1", "graph": graph}


def wiring(state):
    def port(occ, x, y, sign):
        return {
            "occurrence": occ,
            "point_mm": [x, y, 10],
            "outward": [sign, 0, 0],
            "supply_pin": "1",
            "return_pin": "2",
        }

    def line(a, b, load):
        return {
            "start": a,
            "end": b,
            "pin_map": {"1": "1", "2": "2"},
            "bundle_od_mm": 4,
            "bend_radius_mm": 6,
            "minimum_bend_mm": 6,
            "slack_mm": 15,
            "conductor_mohm_per_m": 34,
            "contacts_loop_mohm": 10,
            "ampacity_a": 6,
            "protection_a": 5,
            "local_load_a": load,
            "min_v": 11.5,
        }

    result = {
        "source": "source",
        "source_v": 12,
        "source_limit_a": 6,
        "clearance_mm": 1,
        "terminals": {
            "power": port("source", 12, 8, 1),
            "inlet": port("hub", 0, 24, -1),
            "channel_a": port("hub", 14, 8, 1),
            "channel_b": port("hub", 14, 40, 1),
            "probe_in": port("probe", 0, 9, -1),
            "display_in": port("display", 0, 9, -1),
        },
        "branches": {
            "trunk": line("power", "inlet", 0.25),
            "sensor": line("channel_a", "probe_in", 1.75),
            "screen": line("channel_b", "display_in", 1.25),
        },
        "travel": {"kind": "slide", "moving": ["slide"], "axis": [0, 1, 0], "travel": 30},
    }
    branches = result["branches"]
    if state != "crossing":
        branches["sensor"]["via_mm"] = [[84, 18, 10], [84, -10, 10], [130, -10, 10], [130, 18, 10]]
    if state == "electrical":
        branches["screen"]["pin_map"] = {"1": "2", "2": "1"}
        branches["trunk"]["protection_a"] = 3
    return result


async def run(out, exe=None):
    root = out / "workspace"
    project = "cable-travel"
    async with workspace(root, exe) as call:
        preview = await call(
            "change_preview", {"project": project, "key": "initial", "source": blocks()}
        )
        assert preview["can_commit"]
        base = (
            await call(
                "change_commit",
                {"project": project, "revision": preview["revision"], "preview": preview["handle"]},
            )
        )["revision"]
        session = await call(
            "agent_session_start",
            {
                "project": project,
                "base": base,
                "brief": "Compare cable routes and check service travel.",
            },
        )
        for name in ["crossing", "electrical", "routed"]:
            request = {"project": project, "revision": base, "wiring": wiring(name)}
            if name == "routed":
                trial = await call(
                    "agent_session_tool",
                    {
                        "session": session["session"],
                        "tool": "harness_assembly",
                        "arguments": {"request": request},
                    },
                )
            else:
                trial = await call("harness_assembly", request)
            folder = root / "v2" / trial["run"]
            dest = out / name
            dest.mkdir(exist_ok=True)
            for f in folder.glob("trial-*"):
                shutil.copyfile(f, dest / f.name[6:])
            report = json.loads((dest / "wiring.json").read_text())
            print(name, report["summary"], report["issues"][:4], flush=True)
            codes = {r["code"] for r in report["issues"]}
            assert (
                codes
                == {
                    "crossing": {"travel_blocked"},
                    "electrical": {"pin_mapping", "protection_current"},
                    "routed": set(),
                }[name]
            )
            issues = await call("issue_list", {"handle": trial["handle"]})
            assert {"HARNESS_" + c.upper() for c in codes} <= {r["code"] for r in issues["issues"]}
        checked = await call(
            "project_configure",
            {
                "project": project,
                "base": base,
                "key": "retain",
                "settings": {"design_checks": {"wiring": wiring("routed")}},
            },
        )
        assert checked["design_checks"]["passed"] and checked["can_commit"]
        revision = (
            await call(
                "change_commit",
                {"project": project, "revision": checked["revision"], "preview": checked["handle"]},
            )
        )["revision"]
        changed = blocks()
        changed["graph"]["occurrences"]["slide"]["origin"] = [98, -14, 5]
        bad = await call(
            "change_preview",
            {"project": project, "key": "move-slide", "base": revision, "source": changed},
        )
        assert not bad["can_commit"] and not bad["design_checks"]["passed"]
        source = root / "v2" / bad["run"]
        (out / "shifted").mkdir(exist_ok=True)
        for f in ["wired.step", "wiring.json", "wire-cut.csv"]:
            shutil.copyfile(source / f, out / "shifted" / f)
        review = await call("revision_recheck", {"project": project, "revision": revision})
        assert review["recheck"]["evidence"]["wiring"] == "passed"
        bundle = await call("project_bundle", {"project": project, "revision": revision})
        shutil.copyfile(root / "v2" / bundle["run"] / bundle["name"], out / "assembly.mccad")
        return revision


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--executable")
    args = cli.parse_args()
    asyncio.run(run(args.out.resolve(), args.executable))
