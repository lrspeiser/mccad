import json

import numpy as np
import pytest

from mccad import power_study as power


def trace():
    t = np.arange(0, 4_000_000, 10_000)
    voltage = 12 - t / 2e6
    zeros = np.zeros_like(t)
    return np.column_stack((t, zeros, voltage, 100 + t / 1e5, zeros, voltage, voltage))


def test_episode_matching_is_one_to_one_and_requires_lead():
    t = np.array([0, 10_000, 200_000, 1_200_001, 1_300_000])
    assert list(power.episodes(t, t != 10_000, np.array([1, 1, 1, 1, 2]))) == [0, 3, 4]
    actual = [400_000, 2_000_000, 4_000_000]
    assert power.pair_events(actual, [50_000, 1_900_000, 4_010_000], power.LEAD, power.END) == (
        [(400_000, 50_000), (2_000_000, 1_900_000)],
        [4_010_000],
    )


def test_no_lookahead_or_holdout_scaling():
    data = trace()
    t, _, x, y = power.windows(data)
    base = power.forecast(x, y, x)
    changed = data.copy()
    changed[:, 4:] = 1
    changed[101:, 2:4] = 0
    _, _, other, target = power.windows(changed)
    assert np.array_equal(x[t <= 1e6], other[t <= 1e6])
    assert target[t == 1e6] < y[t == 1e6]
    assert np.allclose(base[t <= 1e6], power.forecast(x, y, other)[t <= 1e6])


def test_no_crossing_disabled_period_or_gap():
    data = trace()
    data[100:, 1] = 1
    data[200:, 0] += 500_000
    t, periods, _, _ = power.windows(data)
    assert set(periods) == {1, 2, 3}
    assert t[periods == 1].max() < 650_000
    assert t[periods == 3].min() >= 2_700_000
    for broken in [data[::-1], data[:40], data[:0], data * np.nan]:
        with pytest.raises(ValueError):
            power.windows(broken)


def test_late_alarm_scored_as_miss_preserves_evidence(tmp_path, monkeypatch):
    a, b = trace(), trace()
    a[100:201:5, 4] = 1
    a[100, 2] = 6.5
    a[100, 6] = 6.5
    logs = [
        {
            "match": i,
            "threshold_v": 6.75,
            "effective_mohm": 13,
            "intercept_v": 12,
            "pd_current_samples": 1,
        }
        for i in (1, 2)
    ]
    rows = [f"{k}," + ",".join(map(str, row)) for k, data in enumerate((a, b)) for row in data]
    meta = {"team": 1, "event": "example", "motors": 2, "logs": logs}
    monkeypatch.setattr(power, "forecast", lambda x, y, z: np.where(z[:, 5] == 115, 6.0, 12.0))
    value = power.compare(tmp_path, rows, meta)
    json.dumps(value, allow_nan=False)
    bad, clean = value["matches"]
    assert bad["calibration_match"] == 2 and clean["calibration_match"] == 1
    assert bad["controller_episodes"] == 1 and bad["flag_rises"] == 21
    assert bad["first_episode"]["late_alarm_offsets_s"] == [0.5]
    assert bad["first_episode"]["warning_lead_ms"] is None
    assert bad["first_episode"]["lowest_forecast_in_warning_window_v"] == 12
    assert bad["forecast"] == {"hits": 0, "missed": 1, "false_alarms": 1}
    assert bad["replay"]["missed"] == 1 and bad["default_replay"]["hits"] == 1
    assert clean["controller_episodes"] == 0 and clean["first_episode"] is None
    assert clean["forecast"]["false_alarms"] == 1
    assert "unmatched_warning" in (tmp_path / "match-1-events.csv").read_text()
    assert len((tmp_path / "voltage-1.csv").read_text().splitlines()) > 2
    receipt = power.card(value | {"evidence": "abc"}, [])
    assert receipt["simulationRun"] == "abc" and "1 late" in receipt["summary"]
