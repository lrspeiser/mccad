"""Local transfer studies stay scoped, paired, and distinct from queue estimates."""

import math
from itertools import combinations

import pytest

from mccad import path_contact as pc


def proposals():
    doc = {"brief_version": 2, "review_brief_version": 2, "notes": "front gap at 320 mm"}
    pair = [
        {"name": "Twin belts through an opening", "id": "through"},
        {"name": "Rollers over a barrier", "id": "over"},
    ]
    doc["review"] = {"concepts": pair}
    layouts = [
        {
            "totals": {"width_mm": 560},
            "concept": c,
            "parts": {"inlet": {"lanes": lanes}, "storage": 1, "outlet": 1, "transfer": 1},
        }
        for c, lanes in zip(pair, [2, 3], strict=True)
    ]
    q = pc.PathTest(project="warehouse", **pc.suggest_paths(doc, layouts, 150, 110))
    return doc, layouts, q


def test_scoped_pair(monkeypatch):
    doc, layouts, q = proposals()
    monkeypatch.setattr(pc, "workflow_read", lambda _: doc)
    assert pc.check_review(q) == doc["review"]
    assert pc.suggest_paths(doc, layouts, 150, None) is None
    assert pc.suggest_paths(doc, layouts[::-1], 150, 110) is None
    doc["notes"] += " or front gap of 250 mm"
    assert pc.suggest_paths(doc, layouts, 150, 110) is None
    doc["brief_version"] += 1
    with pytest.raises(ValueError, match="current review"):
        pc.viewer_path_compare(q)
    doc["brief_version"] -= 1
    layouts[1]["concept"]["name"] = "Phone display cover"
    with pytest.raises(ValueError, match="current review"):
        pc.viewer_path_compare(q)
    with pytest.raises(ValueError, match="different concepts"):
        pc.PathTest.model_validate(q.model_dump() | {"over": "through"})


@pytest.mark.parametrize("scenario", pc.SCENARIOS)
def test_releases_are_repeatable_and_separated(scenario):
    q = proposals()[2]
    for seed in range(q.seed, q.seed + q.trials):
        starts = pc.incoming(q, scenario, seed)
        assert len(starts) == pc.COUNT
        assert starts == pc.incoming(q, scenario, seed)
        assert all(math.dist(a, b) >= q.diameter_mm / 1000 for a, b in combinations(starts, 2))


def test_jam_count_is_per_trial_and_misses_are_separate(monkeypatch):
    q = proposals()[2].model_copy(update={"trials": 3})
    calls = []

    def simulate(q, over, release, record):
        calls.append(release)
        jam = not over and len(calls) % 6 == 3
        event = {"kind": "jam" if jam else "stall", "zone": "crest"}
        return {
            "count": 9 if jam else 15,
            "t12": None if jam else 2.5,
            "stuck": 3 if jam else 0,
            "events": [event, event],
            "frames": [],
            "exits": [],
            "shapes": [],
        }

    monkeypatch.setattr(pc, "simulate", simulate)
    rows, replay = pc.series(q, True)
    assert calls[::2] == calls[1::2]
    assert "frames" not in rows[0]["rows"][0]
    for scenario, (a, b) in pc.summarize(rows).items():
        assert a["jam_trials"] == 1 and a["unresolved_trials"] == 1 and a["filled"] == 2
        assert a["mean_t12"] == 2.5 and a["mean_count"] == 13 and a["per_second"] == 3.25
        assert b["stall_trials"] == 3 and b["jam_trials"] == 0
        assert replay[scenario]["seed"] == q.seed + 1


def test_contact_replay_is_solver_output():
    pytest.importorskip("mujoco")
    q = proposals()[2]
    release = pc.incoming(q, "spread", q.seed)
    for over in (False, True):
        row = pc.simulate(q, over, release, True)
        assert len(row["frames"]) == 201 and row["first"] > 0
        assert row["t12"] == row["exits"][11][0] and len(row["exits"]) == row["count"]
        assert len({i for t, i in row["exits"]}) == row["count"]
        names = [s["name"] for s in row["shapes"]]
        assert names.count("barrier") == (1 if over else 2)
        assert names.count("roller" if over else "belt") == (15 if over else 2)
