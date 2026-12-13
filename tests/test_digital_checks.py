"""Regressions for motion between samples and transport replay identities."""

from hashlib import sha256

import numpy as np
import pytest

from mccad.assembly_layout import Joint
from mccad.joint_sweep import ContinuousSweep, envelope, screen
from mccad.mixtape_pin import SOURCE
from mccad.qualification_replay import Replay
from mccad.transport_contact import (
    FLOOR,
    PINCH,
    RAMPS,
    SEPARATOR,
    TransportTrial,
    simulate,
    stability,
)


def joint(**values):
    options = {
        "name": "rotor",
        "moving": "rotor:0",
        "kind": "revolute",
        "axis": [0, 0, 1],
        "origin_mm": [0, 0, 0],
        "minimum": 0,
        "maximum": 180,
        "evidence": "documented",
    }
    return Joint(**(options | values))


def test_sweep_catches_contact_between_samples():
    tree = {"groups": {}, "instances": [{"id": "rotor:0", "bounds": [9, -1, -1, 11, 1, 1]}]}
    request = ContinuousSweep(
        source=SOURCE,
        joints=[joint()],
        intervals=1,
        keepouts=[
            {"name": "obstacle", "minimum_mm": [-1, 9, -1], "maximum_mm": [1, 11, 1]},
            {"name": "remote", "minimum_mm": [-1, 12, -1], "maximum_mm": [1, 13, 1]},
        ],
    )
    result = screen(tree, request)["joints"][0]
    assert result["potential_contacts"] == [("rotor:0", "obstacle")]
    assert result["screen"] == "candidate_contact"
    assert result["keepouts"][1]["screen"] == "disjoint"


def test_oblique_revolute_and_signed_slider_are_conservative():
    limits = (-129, 176)
    j = joint(axis=[2, 3, -2], origin_mm=[-0.25, 4, 12], minimum=limits[0], maximum=limits[1])
    box = [-3, 5, 7, 11, 8, 13]
    region = envelope([box], j, *limits)[0]
    for angle in np.linspace(*limits, 400):
        point = envelope([box], j, angle, angle)[0]
        assert (region[:3] <= point[:3] + 1e-9).all()
        assert (point[3:] <= region[3:] + 1e-9).all()
    j = joint(kind="slider", axis=[-1, 0, 0], minimum=-6, maximum=3)
    assert np.allclose(envelope([box], j, -6, 3)[0], [-6, 5, 7, 17, 8, 13])


def test_contact_trace_accounts_for_every_piece_and_hashes_model():
    pytest.importorskip("mujoco")
    source_ids = (*FLOOR, *PINCH, *RAMPS["left"], *RAMPS["right"], SEPARATOR)
    tree = {
        "source": SOURCE,
        "instances": [
            {"id": key, "bounds": [-305, 15 + i * 22, 30, 305, 45 + i * 22, 60]}
            for i, key in enumerate(source_ids)
        ],
    }
    trial = TransportTrial(design="cassette", load="tray")
    trace, xml = simulate(tree, trial, facets=16, duration=0.4, record=True)
    repeat, _ = simulate(tree, trial, facets=16, duration=0.4, record=True)
    assert trace["model_sha256"] == sha256(xml.encode()).hexdigest()
    assert [piece["piece"] for piece in trace["final"]] == [0, 1]
    assert len(trace["first_contacts"]) == 2
    assert trace["frames"] == repeat["frames"]
    assert stability(trace, repeat)["within_tolerance"]
    for event in trace["first_contacts"].values():
        assert event["occurrences"] and event["solver_overlap_mm"] >= 0
    with pytest.raises(ValueError, match="same seed"):
        Replay(source=SOURCE, seed=10, case="transport", transport=trial)
