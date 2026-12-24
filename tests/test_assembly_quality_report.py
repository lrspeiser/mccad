"""Exercise reporting without loading benchmark cases or calling a provider."""

import json
from pathlib import Path

import pytest


@pytest.fixture
def report(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "examples" / "benchcad"))
    import quality_report

    return quality_report


def test_pricing_separates_input_and_cache_conventions(report):
    assert report.estimate("codex", None) is None
    assert report.estimate("codex", {"output_tokens": 8}) is None
    base = {"input_tokens": 1_000_000, "output_tokens": 100_000}
    assert report.estimate("codex", {**base, "cached_input_tokens": 500_000}) == 8.2
    assert (
        report.estimate("gemini", {**base, "cache_read_tokens": 500_000, "thinking_tokens": 10_000})
        == 4.575
    )
    assert (
        report.estimate(
            "claude",
            {
                **base,
                "cache_read_input_tokens": 500_000,
                "cache_creation_input_tokens": 250_000,
                "cache_creation": {"ephemeral_1h_input_tokens": 100_000},
            },
        )
        == 15.2
    )


def test_no_duplicate_or_incomplete_step_fees(report, tmp_path):
    usage = {"input_tokens": 200, "output_tokens": 50}
    step = {"step_index": 1, "state": "DONE", "conversation_id": "sample", "usage": usage}
    rows = [step, step, {**step, "step_index": 2, "state": "RUNNING"}]
    (tmp_path / "events.jsonl").write_text(
        "".join(json.dumps({"step_update": row}) + "\n" for row in rows) + "{"
    )
    assert report.completed_usage(tmp_path) == usage
