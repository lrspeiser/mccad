"""Provider counters are local hints. Missing data must not strand the agent or invent headroom."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from mccad import plan_usage as plan


def monitor(provider="claude"):
    rows = []
    return plan.PlanMonitor(provider, lambda event, **k: rows.append((event, k))), rows


def test_codex_specific_windows_and_reset():
    end = int(time.time()) + 10000
    meter, rows = monitor("codex")

    def remaining(used, reset=end):
        return {
            "rateLimits": {"primary": {"usedPercent": 0, "windowDurationMins": 300}},
            "rateLimitsByLimitId": {
                "codex": {
                    "primary": {"windowDurationMins": 300, "usedPercent": used, "resetsAt": reset},
                    "secondary": {
                        "windowDurationMins": 10080,
                        "usedPercent": 2 * used,
                        "resetsAt": reset,
                    },
                }
            },
        }

    meter.codex(remaining(20))
    meter.codex(remaining(25))
    assert rows[-1][1]["summary"] == "5h 75% · Week 50%"
    assert "About 5 similar turns" in rows[-1][1]["detail"]
    meter.codex(remaining(30, end + 500))
    assert "similar turns" not in rows[-1][1]["detail"]
    meter.codex(remaining(50))
    with pytest.raises(ValueError, match="No included usage"):
        meter.check_available()
    meter.codex(remaining(50, end - 20000))
    meter.check_available()


def test_google_buckets_exclude_unrelated_limits_and_empty_data(monkeypatch):
    result = {
        "command": {
            "data": {
                "groups": [
                    {"name": "other", "buckets": [{"window": "5h", "remaining_fraction": 0}]},
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {
                                "window": "5h",
                                "remaining_fraction": 0.2045,
                                "reset_time": "2027-01-01T00:00:00Z",
                            }
                        ],
                    },
                ]
            }
        }
    }

    def fake(command, **kw):
        assert command == ["agy", "usage", "--json"]
        return SimpleNamespace(stdout=json.dumps(result))

    monkeypatch.setattr(plan.subprocess, "run", fake)
    meter, rows = monitor("gemini")
    asyncio.run(meter.refresh_gemini("agy"))
    assert rows[-1][1]["summary"] == "5h 20.45%"
    meter.check_available()
    result.clear()
    asyncio.run(meter.refresh_gemini("agy"))
    assert len(rows) == 2


def test_google_stream_uses_completed_steps_once():
    meter, rows = monitor("gemini")
    for i in (1, 1, 2):
        meter.client(
            {
                "step_update": {
                    "step_index": i,
                    "state": "DONE",
                    "usage": {
                        "input_tokens": 5,
                        "cache_read_tokens": 15,
                        "output_tokens": 10,
                        "thinking_tokens": 6,
                    },
                }
            }
        )
    assert rows[-1][1]["counts"] == {
        "input": 40,
        "cached": 30,
        "write": 0,
        "output": 20,
        "reasoning": 12,
        "peak": 0,
    }
    meter.client(
        {"result": {"usage": {"input_tokens": 12, "cache_read_tokens": 30, "output_tokens": 22}}}
    )
    assert rows[-1][1]["counts"]["output"] == 22


def test_one_window_claude_privacy_and_estimate_resolution():
    meter, rows = monitor()
    for used in [0.175, 0.184]:
        meter.client(
            {
                "type": "rate_limit_event",
                "rate_limit_info": {
                    "unifiedWindows": {"seven_day": {"resetsAt": 1900000000, "utilization": used}},
                    "account": "sensitive",
                },
            }
        )
    assert rows[-1][1]["summary"] == "Week 81.6%"
    assert "similar turns" not in rows[-1][1]["detail"]
    meter.client(
        {
            "type": "result",
            "usage": {
                "input_tokens": 3,
                "cache_read_input_tokens": 12,
                "cache_creation_input_tokens": 6,
                "output_tokens": 8,
            },
            "result": "sensitive",
        }
    )
    assert rows[-1][1]["counts"]["input"] == 21
    assert "sensitive" not in str(rows)


def test_malformed_usage_stays_unknown():
    meter, rows = monitor()
    for bad in [
        None,
        {},
        {"primary": True},
        {"primary": {"usedPercent": 101, "windowDurationMins": 300}},
    ]:
        meter.codex({"rateLimits": bad})
        meter.client({"type": "rate_limit_event", "rate_limit_info": bad})
    assert len(rows) == 1 and rows[0][1]["summary"] == "Quota unavailable"
    meter.check_available()


@pytest.mark.parametrize(
    "tier,ok", [("pro", False), ("max", True), ("ultra", True), ("business", False), (None, False)]
)
def test_claude_tier_uses_status_only(monkeypatch, tier, ok):
    monkeypatch.setattr(
        plan.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            stdout=json.dumps({"loggedIn": True, "subscriptionType": tier})
        ),
    )
    assert plan.claude_eligible("claude") is ok


@pytest.mark.parametrize(
    "service,key",
    [
        ("claude", "ANTHROPIC_API_KEY"),
        ("gemini", "GOOGLE_API_KEY"),
        ("claude", "CLAUDE_CODE_USE_BEDROCK"),
    ],
)
def test_billing_override_is_rejected_without_echo(service, key):
    with pytest.raises(ValueError, match="billing override") as err:
        plan.require_subscription(service, {key: "sensitive"})
    assert "sensitive" not in str(err.value)
    plan.require_subscription(service, {})
