"""External faces, coordinate frames, flow bookkeeping and unsafe registrations."""

import cadquery as cq
import numpy as np
import pytest
from pydantic import ValidationError

from mccad.roller_measure import axis_gap, land
from mccad.roller_studies import BankStudy, Roller, Survey
from mccad.roller_trials import bank_data, frame, validate_placement


def test_annular_land_and_placement():
    c = (
        cq.Workplane("XY")
        .circle(7)
        .circle(5)
        .extrude(34)
        .val()
        .rotate((0, 0, 0), (0, 1, 0), 90)
        .translate((3, 4, 5))
    )
    spec = Roller(instance="part", group="A", ratio=1)
    r = land(c, spec)
    assert r["diameter_mm"] == pytest.approx(14)
    assert r["length_mm"] == pytest.approx(34)
    assert r["center_mm"] == pytest.approx([20, 4, 5])
    with pytest.raises(ValueError, match="exterior"):
        land(c, spec.model_copy(update={"diameter_mm": 10}))
    assert axis_gap(r, r | {"center_mm": [20, 4, 51]}) == pytest.approx(32)
    assert axis_gap(r, r | {"center_mm": [60, 4, 51]}) is None
    assert axis_gap(r, r | {"axis": [0, 0, 1]}) is None
    with pytest.raises(ValidationError, match="distinct"):
        Survey(source="a" * 64, rollers=[spec, spec], diameter_mm=30)


def test_bank_registration_and_clear_start():
    h = "e" * 32 + "." + "0" * 64
    args = {
        "handle": h,
        "survey_handle": h,
        "origin_mm": [1, 2, 3],
        "across": [0, 1, 0],
        "forward": [-1, 0, 0],
        "speeds_m_s": [0.2],
        "layouts": [{"name": "a", "centers_mm": [[2, 5, 4]], "velocity_m_s": [0, 0, 0]}],
    }
    c = BankStudy(**args)
    a = frame(c)
    assert np.allclose(a @ np.array([1, 1, 2]), [1, -1, 2])
    data = {
        "center_mm": [2, 3, 5],
        "axis": [0, -1, 0],
        "diameter_mm": 20,
        "length_mm": 100,
        "ratio": -1,
    }
    bank = bank_data(c, {"rollers": [data]}, a)
    assert bank[0]["center"] == pytest.approx([0.001, -0.001, 0.002])
    with pytest.raises(ValueError, match="parallel"):
        bank_data(c, {"rollers": [data | {"axis": [1, 0, 0]}]}, a)
    with pytest.raises(ValueError, match="perpendicular"):
        frame(c.model_copy(update={"forward": [0, 1, 0]}))
    with pytest.raises(ValueError, match="guide"):
        validate_placement(
            {"bank": {"drums": []}, "height": 0.2, "diameter": 0.10, "thickness": 0.002},
            [{"walls": [[[0, 0], [0.1, 0]]]}],
            [{"positions": [[0, 0, 0.1]]}],
        )
    with pytest.raises(ValidationError, match="layout"):
        BankStudy(**args, replay_layout="a")


def test_angled_wheel_geometry_and_calibration():
    from mccad.roller_recovery import match, speed_fit
    from mccad.roller_requests import AngledWheel, DriveProgram, RailSearch
    from mccad.roller_scene import wheel

    body = cq.Solid.makeCylinder(20, 30, (10, 20, 30), (0, 3, 4))
    spec = AngledWheel(instance="hub", hub_mm=40, ratio=-0.6, free_axis=0.8)
    r, d = wheel(body, spec, np.eye(3), np.array([10, 20, 30]))
    assert r["axis"] == pytest.approx([0, 0.6, 0.8])
    assert r["diameter_mm"] == pytest.approx(40)
    assert d["center"] == pytest.approx([0, 0.009, 0.012])
    assert d["free_axis"] == pytest.approx(0.8)
    with pytest.raises(ValueError, match="hub"):
        wheel(body, spec.model_copy(update={"hub_mm": 10}), np.eye(3), np.zeros(3))
    assert speed_fit([[1, 0.8], [2, 1.6], [3, 2.4]])["gain"] == pytest.approx(0.8)
    assert not match({"resumed_intervals_s": [], "gap_s": 7}, 7, 1)
    assert match({"resumed_intervals_s": [[2, 9]]}, 7, 0.1)
    with pytest.raises(ValidationError, match="increasing"):
        DriveProgram(name="Reverse", changes=[[0.3, 0], [0.1, 1]])
    with pytest.raises(ValidationError, match="nominal"):
        RailSearch(
            handle="f" * 32 + "." + "e" * 64,
            rails=[{"stations_mm": [[0, 1, 2], [4, 1, 2]]}],
            bottom_mm=12,
            height_mm=20,
            thickness_mm=4,
            wheel_scales=[-1.0],
        )
