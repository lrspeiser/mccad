"""Design, check and revise a bolted fixture through public Outpace tools."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.project_transfer import workspace

PROJECT = "inspection-rail-joint"
POINTS = [(18, 12), (62, 12), (18, 36), (62, 36)]
WIDER = [(15, 9), (65, 9), (15, 39), (65, 39)]
FIXTURE_RATING = (
    "Illustrative fixture inputs for software comparison. No vendor rating or physical test."
)


def fixture(diameter, points=POINTS):
    bore = 4.5 if diameter == 4 else 5.5
    nut_height = 3.5 if diameter == 4 else 4.5

    def cylinder(radius, origin, height):
        return {"op": "cylinder", "radius": radius, "origin": origin, "height": height}

    def hexagon(radius, z, height):
        v = round(radius * 0.8660254038, 3)
        x = radius / 2
        return {
            "op": "extrude",
            "height": height,
            "z": z,
            "profile": [[radius, 0], [x, v], [-x, v], [-radius, 0], [-x, -v], [x, -v]],
        }

    features = {}
    parts = {}
    occurrences = {}
    for member, (x, z) in {"lower": (0, -4), "upper": (6, 0)}.items():
        blank = member + "_blank"
        features[blank] = {"op": "box", "origin": [x, 0, z], "size": [74, 48, 4]}
        body = blank
        for i, (a, b) in enumerate(points):
            drill = member + "_hole_" + str(i + 1)
            features[drill] = cylinder(bore / 2, [a, b, z - 1], 6)
            name = member + "_cut_" + str(i + 1)
            features[name] = {"op": "cut", "stock": body, "tool": drill}
            body = name
        parts[member] = {"body": body, "density_kg_m3": 2700}
        occurrences[member] = {"part": member, "origin": [0, 0, 0]}
    features.update(
        {
            "shank": cylinder(diameter / 2, [0, 0, -9], 13),
            "head": hexagon(float(diameter), 4, 3),
            "bolt": {"op": "fuse", "left": "shank", "right": "head"},
            "nut_blank": hexagon(float(diameter), -4 - nut_height, nut_height),
            "nut_bore": cylinder(diameter / 2 + 0.05, [0, 0, -10], 7),
            "nut": {"op": "cut", "stock": "nut_blank", "tool": "nut_bore"},
        }
    )
    for name in ("bolt", "nut"):
        parts[name] = {"body": name, "density_kg_m3": 7850}
        for index, (x, y) in enumerate(points, 1):
            occurrences[f"{name}_{index}"] = {"part": name, "origin": [x, y, 0]}
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": parts,
            "occurrences": occurrences,
        },
    }


def case(revision, diameter, points=POINTS):
    upgrade = diameter == 5

    def member(name):
        return {
            "occurrence": name,
            "bearing_allowable_mpa": 125,
            "min_ligament_mm": 6,
            "thickness_minus_mm": 0.1,
            "bore_diameter_minus_mm": 0.1,
            "radial_position_error_mm": 0.04,
            "basis": FIXTURE_RATING,
        }

    return {
        "source": {"kind": "native", "project": PROJECT, "revision": revision},
        "lower": member("lower"),
        "upper": member("upper"),
        "sites": [
            {"id": f"b{i}", "bolt": f"bolt_{i}", "nut": f"nut_{i}", "xy_mm": [x, y]}
            for i, (x, y) in enumerate(points, 1)
        ],
        "bolts": {
            "designation": f"M{diameter} fixture envelope",
            "diameter_mm": diameter,
            "diameter_plus_mm": 0.06,
            "net_shear_area_mm2": 14.2 if upgrade else 8.78,
            "tensile_area_mm2": 14.2 if upgrade else 8.78,
            "shear_allowable_mpa": 180,
            "tensile_allowable_mpa": 300,
            "threads": {
                "thread_from_tip_mm": 6.5 if upgrade else 6.0,
                "axial_allowance_mm": 0.4,
                "minimum_engagement_mm": 4 if upgrade else 3,
                "pullout_allowable_n": 3300 if upgrade else 2000,
                "basis": FIXTURE_RATING,
            },
            "basis": FIXTURE_RATING,
        },
        "loads": [
            {"id": "eccentric_shear", "at_mm": [70, 24, 0], "force_n": [0, 1000, 0]},
            {"id": "centered_pull", "at_mm": [40, 24, 0], "force_n": [0, 0, 200]},
        ],
        "friction": {
            "clamp": {
                "kind": "retained_clamp",
                "minimum_n": 1950 if upgrade else 1100,
                "maximum_n": 2200 if upgrade else 1250,
                "basis": FIXTURE_RATING,
            },
            "minimum_coefficient": 0.5,
            "basis": FIXTURE_RATING,
        },
        "min_radial_clearance_mm": 0.1,
        "head_tool": {"radius_mm": 7, "height_mm": 18},
        "degraded": [{"id": "clamp_loss", "clamp_fraction": {"b2": 0.7}}],
    }


async def run(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    async with workspace(out, str(executable) if executable else None) as call:

        async def accept(trial):
            result = await call(
                "change_commit",
                {"project": PROJECT, "preview": trial["handle"], "revision": trial["revision"]},
            )
            return result["revision"]

        first = await call(
            "change_preview", {"project": PROJECT, "key": "m4", "source": fixture(4)}
        )
        original = await accept(first)
        before = await call("joint_check", case(original, 4))
        second = await call(
            "change_preview",
            {"project": PROJECT, "key": "m5", "base": original, "source": fixture(5)},
        )
        chosen = await accept(second)
        upgrade = await call("joint_check", case(chosen, 5))
        third = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "wider-pattern",
                "base": chosen,
                "source": fixture(5, WIDER),
            },
        )
        revised = await accept(third)
        after = await call("joint_check", case(revised, 5, WIDER))
        assert (await call("revision_read", {"project": PROJECT}))["revision"] == revised

    assert before["joint_check"]["status"] == "over_limit"
    assert upgrade["joint_check"]["status"] == "over_limit"
    assert after["joint_check"]["status"] == "within_inputs"
    trace = {
        "before_model": first,
        "before": before,
        "upgrade_model": second,
        "upgrade": upgrade,
        "after_model": third,
        "after": after,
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
    output = asyncio.run(run(args.workspace.resolve(), args.app_executable))
    for variant in ("before", "upgrade", "after"):
        result = output[variant]["joint_check"]
        print(variant, result["status"], result["worst"], result["case_summary"])
