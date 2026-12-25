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


def test_interrupted_runs_include_failed_work_and_separate_pauses(tmp_path):
    from plan_report import one

    root = tmp_path / "gemini-economy"
    traces = root / "workspace/desktop/traces"
    traces.mkdir(parents=True)
    (root / "source.json").write_text(
        json.dumps({"project": "demo", "quality": "economy", "provider": "gemini", "sha256": "doc"})
    )
    (root / "start.json").write_text(json.dumps({"start": 100}))
    (root / "timeline.jsonl").write_text(
        json.dumps({"phase": 2, "seconds": 250, "versions": 0, "visibleCAD": True})
    )
    turns = [
        {"phase": 1, "started": 100, "seconds": 30, "error": "Client stopped"},
        {"phase": 2, "started": 300, "seconds": 100, "error": None},
    ]
    for name in ("progress", "finish"):
        (root / f"{name}.json").write_text(json.dumps(turns))
    for turn in turns:
        t = datetime.fromtimestamp(turn["started"], UTC).isoformat()
        request = {
            "time": t,
            "event": "request",
            "project": "demo",
            "provider": "gemini",
            "model": "gemini-4-neon-high",
        }
        usage = {
            "time": t,
            "event": "model_usage",
            "name": "Lead",
            "counts": {"input": 100, "output": 50},
        }
        (traces / f"{turn['phase']}.jsonl").write_text(
            json.dumps(request) + "\n" + json.dumps(usage)
        )
    data = one(root)
    assert data["seconds"] == 130 and data["paused"] == 170 and data["wall"] == 300
    assert data["cad"] == 80 and data["wall_cad"] == 250
    assert data["spent"] == pytest.approx(0.0021)
    assert not data["phases"][0]["complete"]
    assert data["phases"][1]["start"] == 30


def test_gemini_resumed_session_does_not_reprice_previous_work():
    from plan_report import gemini_turn

    def sample(n):
        return {
            "event": "model_usage",
            "name": "Lead",
            "counts": {"input": n * 10, "cached": n * 9, "output": n},
        }

    initial = sample(13)["counts"]
    interrupted = [sample(1), sample(3), sample(16)]
    rows, prior, changed = gemini_turn(interrupted, initial, False)
    assert changed and rows[-1] == sample(3) and prior == sample(16)["counts"]
    assert interrupted[-1] == sample(16)
    resumed = [sample(3), sample(20)]
    rows, _, changed = gemini_turn(resumed, prior, True)
    assert changed and rows[-1] == sample(4)
    rows, _, changed = gemini_turn(resumed, prior, False)
    assert not changed and rows[-1] == sample(20)
    assert not gemini_turn([sample(4), sample(5)], prior, True)[2]
