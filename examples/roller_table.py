"""Small driven roller table for repeating the contact workflow without external CAD."""

import argparse
import json
from pathlib import Path


def build(path):
    import cadquery as cq

    parts = cq.Assembly(name="table")
    for i, y in enumerate([-15, 2, 19, 36, 53]):
        roller = cq.Solid.makeCylinder(6, 122, (-61, y, 0), (1, 0, 0))
        parts.add(roller, name=f"lower-{i}")
    parts.add(cq.Solid.makeCylinder(6, 122, (-61, 19, 40), (1, 0, 0)), name="upper")
    parts.export(str(path))


def requests(items):
    rollers = []
    for row in items:
        upper = row["bounds"][2] > 20
        rollers.append(
            {
                "instance": row["id"],
                "group": "Upper" if upper else "Lower",
                "ratio": -1.0 if upper else 1.0,
            }
        )
    if len(rollers) != 6:
        raise ValueError("Expected six roller occurrences")
    return {
        "roller_survey": {"rollers": rollers, "diameter_mm": 30},
        "roller_recovery": {
            "origin_mm": [0, 0, 0],
            "across": [1, 0, 0],
            "forward": [0, 1, 0],
            "gate_mm": [0, 43, 43, 9, 40],
            "region_mm": [[-83, -55, -10], [83, 67, 98]],
            "queue_mm": [[-61, -45, 0], [61, 43, 85]],
            "layouts": [
                {"name": "Single", "centers_mm": [[27, 0, 21.3]], "velocity_m_s": [0, 0.1, 0]},
                {
                    "name": "Pair",
                    "centers_mm": [[19, 22, 21], [18, -10, 21.3]],
                    "velocity_m_s": [0, 0.12, 0],
                    "jitter_mm": [0.5, 0.5, 0],
                },
            ],
            "speeds_m_s": [0.2, 0.7],
            "repeats": 2,
            "duration_s": 2.5,
            "deadline_s": 2.0,
            "step_ms": 0.5,
            "gap_s": 0.65,
            "tolerance_s": 0.12,
            "programs": [{"name": "Hold", "changes": [[0, 0], [0.5, 1]]}],
        },
        "roller_replay": {"index": 3},
        "roller_redesign": {
            "rails": [{"stations_mm": [[-10, 46, 54], [14, 39, 52], [43, 35, 49]]}],
            "bottom_mm": 9,
            "height_mm": 20,
            "thickness_mm": 2,
            "candidates": 12,
            "search_s": 1.5,
            "validation_blocks": 3,
            "shifts_mm": [0, -0.5, 0.5],
            "finalists": 2,
        },
        "roller_compare": {
            "origin_mm": [0, 0, 7],
            "across": [1, 0, 0],
            "forward": [0, 1, 0],
            "layouts": [
                {"name": "Direct", "centers_mm": [[28, 9, 21.3]], "velocity_m_s": [0, 0.1, 0]},
                {
                    "name": "From side",
                    "centers_mm": [[0, 2, 21.3], [-33, 2, 21.3]],
                    "velocity_m_s": [0.1, 0, 0],
                },
            ],
            "speeds_m_s": [0.12, 0.24],
            "repeats": 2,
            "duration_s": 4.0,
            "deadline_s": 3.0,
            "step_ms": 0.5,
        },
    }


def fixture(folder):
    from mccad.imports import AssemblyReview, install, review

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "table.step"
    build(path)
    digest = install(path)
    rows = review(AssemblyReview(source=digest))["items"]
    base = json.loads(Path(__file__).with_name("round-goods.json").read_bytes())
    base.pop("transfer_redesign")
    spec = base | requests(rows)
    spec["roller_survey"]["source"] = digest
    (folder / "table.json").write_text(json.dumps(spec, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    fixture(parser.parse_args().folder)
