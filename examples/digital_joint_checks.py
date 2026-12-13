"""Replay both fixtures with explicit joint limits to produce a reproducible screen."""

import argparse
from pathlib import Path

from mccad.assembly_edit import installed
from mccad.joint_sweep import ContinuousSweep, screen
from mccad.mixtape_pin import SOURCE
from mccad.packages import save

FIXTURE = "1aca8011dc9e388b74dd67d5a6cf9b51ba5f82ba8689790c5093b3bf120bef69"
TEAM_CODE = "c3bedc14824b415637ba21402fa3ab8afb8ff547"


def requests():
    robot = {
        "source": SOURCE,
        "joints": [
            {
                "name": "right-turret",
                "moving": "1.6",
                "kind": "revolute",
                "axis": [0, 0, 1],
                "origin_mm": [209.55, -147.955, 280.924],
                "minimum": -90,
                "maximum": 95,
                "evidence": "documented",
            },
            {
                "name": "left-turret",
                "moving": "1.9",
                "kind": "revolute",
                "axis": [0, 0, 1],
                "origin_mm": [-209.55, -147.955, 282.639],
                "minimum": -95,
                "maximum": 95,
                "evidence": "documented",
            },
        ],
        "keepouts": [
            {
                "name": "left-rotating-station-axis",
                "minimum_mm": [-225, -165, 272],
                "maximum_mm": [-197, -132, 515],
            },
            {
                "name": "right-rotating-station-axis",
                "minimum_mm": [196, -165, 272],
                "maximum_mm": [224, -132, 515],
            },
        ],
        "intervals": 24,
    }
    fixture = {
        "source": FIXTURE,
        "joints": [
            {
                "name": "locators-travel",
                "moving": "1.2.1",
                "kind": "slider",
                "axis": [1, 0, 0],
                "origin_mm": [0, 0, 9],
                "minimum": -8,
                "maximum": 22,
                "evidence": "assumed",
            },
        ],
        "keepouts": [
            {"name": "cover-frame", "minimum_mm": [-29, -44, 45], "maximum_mm": [29, 44, 47]},
            {"name": "loading-obstruction", "minimum_mm": [66, 28, 11], "maximum_mm": [72, 33, 21]},
        ],
    }
    return {"robot": robot, "fixture": fixture}


def checks():
    result = {
        "team_code_revision": TEAM_CODE,
        "scope": {
            "robot": "Controller-commanded turret limits on the stock body groups. The CAD bearing centers locate the sweep axes. The installed pose is the assumed controller zero. The center posts are analysis keep-outs. Each joint runs independently.",
            "fixture": "Demonstration travel for the moving locator subassembly. The obstruction is intentionally placed to exercise a candidate contact.",
        },
        "unverified": [
            "turret physical zero and hard stops",
            "hood angle over its documented 0 to 3.3 inch leadscrew motion",
            "intake, moving hopper and gate joint locations and travel",
            "simultaneous or coupled motion, loaded deflection, and field envelopes",
        ],
    }
    for label, spec in requests().items():
        request = ContinuousSweep.model_validate(spec)
        tree = installed(request.source)
        result[label] = {
            "source_hierarchy_groups": len(tree["groups"]),
            "request": spec,
            "screen": screen(tree, request),
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    save(args.output.parent, args.output.name, checks())
