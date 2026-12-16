"""Substitute grades on the same bolt pattern and preserve stale and failed observations."""

import asyncio
import json

import pytest

from examples.engineering_hardware import inputs, run
from mccad.fastener_options import CompareFasteners


def test_same_envelope_and_cycle_requirements():
    payload = inputs("a" * 64)
    payload["alternatives"][0]["cycles"]["cycles"] = 12
    with pytest.raises(ValueError, match="cycle count"):
        CompareFasteners.model_validate(payload)
    payload = inputs("a" * 64)
    payload["alternatives"][0]["bolts"]["diameter_mm"] = 6
    with pytest.raises(ValueError, match="nominal diameter"):
        CompareFasteners.model_validate(payload)


def test_sourced_joint_substitution_mcp(tmp_path):
    base, lower, short, old, other = asyncio.run(run(tmp_path))
    assert base["static"] == other["static"] == "within_inputs"
    assert base["cycles"] == other["cycles"] == "within_inputs"
    assert base["order_packs"] == other["order_packs"] == 4
    assert base["cost_minor"] == 2800 and other["cost_minor"] == 2440
    assert lower["static"] == "over_limit"
    assert short["static"] == "fit_failed" and short["engagement_mm"] == pytest.approx([3.6] * 4)
    assert short["cycles"] == "unresolved" and short["flags"] == ["supplier_shortage"]
    assert old["cycles"] == "over_limit" and old["flags"] == ["offer_date_review"]
    issues = json.loads((tmp_path / "issues.json").read_text())
    assert {row["code"] for row in issues["issues"]} == {"FASTENER_OFFER", "FASTENER_CHECK"}
