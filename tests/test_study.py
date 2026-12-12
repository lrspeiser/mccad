import itertools
import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from mccad.api import Build, Request, build
from mccad.study import OBJECTIVES, Part, Study, screen


def test_default_exact_frontier():
    config = Study.model_validate_json(Path("examples/carrier.json").read_text())
    assert config == Study()
    summary, front, rows = screen(config)
    assert len({r["id"] for r in rows}) == 1248
    assert Counter(r["part"]["family"] for r in rows) == {
        "plate": 96,
        "tee": 384,
        "channel": 384,
        "box": 384,
    }
    valid = [r for r in rows if not r["failed"]]
    assert len(valid) == 504 and len(front) == 20
    # Independent all-pairs oracle guards against subtle domination and tie mistakes.
    points = {r["id"]: tuple(r["metrics"][k] for k in OBJECTIVES) for r in valid}
    assert {r["id"] for r in front} == {
        i
        for i, p in points.items()
        if not any(q != p and all(a <= b for a, b in zip(q, p)) for q in points.values())
    }
    assert summary["selected"] == front[0]
    assert front[0]["metrics"]["mass_g"] == pytest.approx(12.962)
    assert front[0]["part"]["family"] == "tee"
    assert (
        json.loads(json.dumps(summary, allow_nan=False))["study_sha256"]
        == screen(Study())[0]["study_sha256"]
    )


def test_inertia_and_load_cases():
    part = Part("box", 20, 10, 2, "demo-light", "pair-1k")
    a, z, i = part.section()
    assert a == 200 - 16 * 6 and z == -5
    assert i == pytest.approx((20 * 10**3 - 16 * 6**3) / 12)
    low = screen(Study(upset_g=1))[2]
    high = screen(Study(upset_g=10))[2]
    assert all(r["metrics"]["tip_mm"] < s["metrics"]["tip_mm"] for r, s in zip(low, high))


def test_circuit_corners():
    _, _, rows = screen(
        Study(families=["plate"], widths_mm=[20], gauges_mm=[2], materials=["demo-light"])
    )
    for r, entry in zip([1000, 4700, 22000], rows, strict=True):
        voltage, power = [], []
        for a, b in itertools.product([r * 0.99, r * 1.01], repeat=2):
            node = (3.3 / a) / (1 / a + 1 / b + 1 / 100000)
            voltage.append(node)
            power.append(3300 * (3.3 - node) / a)
        assert entry["metrics"]["output_min_v"] == pytest.approx(min(voltage))
        assert entry["metrics"]["supply_max_mw"] == pytest.approx(max(power))


@pytest.mark.parametrize(
    "bad",
    [
        {"materials": ["steel"]},
        {"depths_mm": [4]},
        {"span_mm": float("nan")},
        {"end_force_n": "5"},
        {"families": ["box", "box"]},
        {"gauge": 0.5},
        {"widths_mm": list(range(20, 32)), "depths_mm": list(range(6, 18))},
    ],
)
def test_invalid(bad):
    with pytest.raises(ValidationError):
        Request(study=bad)


def test_no_fallback_when_infeasible():
    s = Study(max_mass_g=0.01)
    summary, front, _ = screen(s)
    assert summary["selected"] is None and not front
    with pytest.raises(ValueError):
        build(Build(study=s))
    with pytest.raises(ValueError):
        build(Build(study=Study(), candidate_id="0" * 24))


@pytest.mark.metal
def test_metal():
    mx = pytest.importorskip("mlx.core")
    if not mx.metal.is_available():
        pytest.skip("no Metal device")
    s = Study()
    summary, front, _ = screen(s, "metal")
    assert summary["metal_max_relative_error"] < 2e-5
    assert front == screen(s)[1]
