"""Offline regression tests. No desktop or provider accounts needed."""

import json
from datetime import UTC, datetime

import pytest
from plan_report import phase, price, report


def test_price_cumulative_usage_once():
    stamp = datetime.now(UTC)
    req = {"model": "opus", "effort": "max", "event": "request", "time": stamp.isoformat()}
    init = {**req, "event": "provider_model", "model": "claude-opus-5-6"}
    counts = {"input": 1450, "cached": 1000, "write": 400, "output": 100, "reasoning": 70}
    usage = {**req, "event": "model_usage", "counts": counts, "name": "Lead"}
    result = phase(
        [req, init, usage, usage],
        0,
        stamp.timestamp(),
        {"started": stamp.timestamp(), "seconds": 2},
    )
    assert result["usd"] == pytest.approx((50 * 4 + 1000 * 0.2 + 400 * 8 + 100 * 20) / 1e6)
    assert result["before"] is None and result["after"] is None
    assert price("unknown", counts) is None
    assert price("gpt-6.3-astra", {**counts, "input": 5}) is None


def test_requires_same_source_and_messages(tmp_path):
    for service in ["codex", "gemini"]:
        p = tmp_path / (service + "-economy")
        p.mkdir()
        (p / "source.json").write_text(
            json.dumps({"provider": service, "quality": "economy", "sha256": "doc"})
        )
        (p / "start.json").write_text(json.dumps({"start": 0, "prompts": [service]}))
        (p / "timeline.jsonl").write_text(json.dumps({"versions": 0, "visibleCAD": False}))
    with pytest.raises(ValueError, match="different sources"):
        report(tmp_path, {})
    for p in tmp_path.glob("*/start.json"):
        p.write_text(json.dumps({"start": 0, "prompts": ["</script>"]}))
    report(tmp_path, {})
    assert (tmp_path / "Comparison.html").read_text().count("</script>") == 1
    assert json.loads((tmp_path / "measurements.json").read_text())["runs"][0]["spent"] is None
