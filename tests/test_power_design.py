"""A synthetic pump protects flow while a heater can be delayed."""

import csv
import json

import numpy as np
import pytest

from mccad import assembly_simulation as sim
from mccad import power_design as pd
from mccad.chat_tools import Context
from mccad.studio import board


def record(path, index, source=True):
    t = np.arange(1200) * 0.01
    pump = 2 + np.cos(t * 2 + index)
    heater = (np.sin(4 * t + 0.3 * index) > 0.65) * 6.0
    amps = pump + heater
    battery = "A" if index % 2 == 0 else "B"
    fast = 0.03 if battery == "A" else 0.05
    history = [amps[0]]
    for a in amps[1:]:
        history.append(a + (history[-1] - a) * np.exp(-0.02))
    pack = 14 - fast * amps - 0.01 * np.array(history)
    volts = pack - 0.02 * amps
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            ["run_id", "t_s", "segment", "bus_v", "limit_v", "trip", "keep_pump_a", "flex_heater_a"]
            + (["source_id", "pack_v", "total_a"] if source else [])
        )
        for j, time in enumerate(t):
            w.writerow(
                [f"T{index}", time, 1, volts[j], 13.25, int(volts[j] < 13.25), pump[j], heater[j]]
                + ([battery, pack[j], amps[j]] if source else [])
            )


def dataset(folder, source=True):
    runs = []
    for i in range(5):
        p = folder / f"run-{i:02}.csv"
        record(p, i, source)
        runs.append(pd.read_run(p))
    return runs


def test_pump_wire_and_source_recovery(tmp_path):
    runs = dataset(tmp_path)
    result = pd.study(tmp_path, runs, "T4")
    assert result["source_specific"]
    assert result["source_model"]["wire_mohm"] == pytest.approx(20)
    assert result["source_model"]["fast_mohm"] == pytest.approx(30)
    assert result["source_model"]["slow_mohm"] == pytest.approx(10)
    assert result["held"]["replay_mae_v"] < 0.001
    assert result["held"]["variants"][result["held"]["choice"]]["unchanged_schedule"]
    assert result["held"]["variants"][-1]["deferred_as"] > 0


def test_holdout_contamination_and_lookahead(tmp_path):
    runs = dataset(tmp_path, False)
    original = pd.study(tmp_path, runs, "T0")
    assert not original["source_specific"]
    assert original["source_model"]["wire_mohm"] is None
    before = (tmp_path / "models.json").read_bytes()
    models = json.loads(before)
    assert all("T0" not in m["training"] for m in models)
    assert len(models[0]["training"]) == 4
    assert all(len(m["training"]) == 3 for m in models[1:])
    predictions = np.loadtxt(tmp_path / "power-0.csv", delimiter=",", skiprows=1)
    runs[0]["trip"][:] = 1
    runs[0]["bus_v"][450:] *= 0.75
    runs[0]["keep_pump_a"][450:] *= 2
    current = pd.study(tmp_path, runs, "T0")
    after = np.loadtxt(tmp_path / "power-0.csv", delimiter=",", skiprows=1)
    assert before == (tmp_path / "models.json").read_bytes()
    assert original["model_id"] == current["model_id"]
    assert np.allclose(predictions[:450, 5:7], after[:450, 5:7], equal_nan=True)
    assert not np.allclose(predictions[450:, 5], after[450:, 5])


def test_alarm_start_and_late_scoring(tmp_path):
    s = pd.resample(dataset(tmp_path)[0])
    s.truth = np.array([1000000])
    s.truth_seg = np.array([1])
    v = np.full(len(s.t), 14.0)
    v[50] = 10
    v[70:75] = 10
    v[205:220] = 10
    result, _ = pd.score(s, np.arange(len(v)), v)
    assert result["lead_ms"] == [290]
    assert result["unmatched"] == 1
    s.truth_seg[:] = 2
    result, _ = pd.score(s, np.arange(len(v)), v)
    assert result["hits"] == 0 and result["missed"] == 1


def test_deferred_current_is_conserved_including_backlog(tmp_path):
    r = dataset(tmp_path)[0]
    r["segment"][550:] = 2
    s = pd.resample(r)
    flex, amount, remaining = pd.spread(s, 1.0, 25)
    assert amount > 0 and remaining >= 0
    assert flex.sum() * pd.DT + remaining == pytest.approx(s.flex.sum() * pd.DT)
    assert (flex >= -1e-10).all()
    assert np.all(np.cumsum(flex) <= np.cumsum(s.flex) + 1e-9)
    assert np.allclose(flex[550:575], 0)
    assert np.array_equal(pd.features(s)[0][:3], np.arange(20, 23))


def test_generic_step_registers_without_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    context = Context(
        project="step-test", placement={"thread": "board_2", "sha": "a" * 64, "revision": 0}
    )
    pin = context.placement
    board.folder(pin.thread).mkdir(parents=True)
    board.save(
        board.folder(pin.thread) / "state.json",
        {"source": "sample", "sha": pin.sha, "revision": 0, "offsets": {}},
    )
    inputs = sim.inputs(pin)[0].parent
    inputs.mkdir(parents=True)
    dataset(inputs)
    assert [m["engine"] for m in sim.capabilities(pin)] == ["power_design"]
    value = sim.simulate(context, sim.DesignCase(engine="power_design", reserve="T4"))
    assert sim.receipt(value)["simulationRun"] == value["evidence"]
    assert value["protected"] == ["keep_pump_a"]
    with pytest.raises(ValueError, match="reserved ID"):
        sim.simulate(context, sim.DesignCase(engine="power_design", reserve="missing"))
    file = inputs / "run-01.csv"
    file.write_bytes((inputs / "run-00.csv").read_bytes().replace(b"T0,", b"X,"))
    with pytest.raises(ValueError, match="Duplicate telemetry"):
        sim.simulate(context, sim.DesignCase(engine="power_design", reserve="T4"))
    file.write_text("a,b")
    with pytest.raises(ValueError, match="Expected"):
        pd.read_run(file)


def test_no_voltage_credit_for_missing_or_regenerative_load(tmp_path):
    runs = dataset(tmp_path, False)
    runs[0]["bus_v"][401:430] = 12.0
    runs[0]["trip"][401:430] = 1.0
    runs[0]["flex_heater_a"][401:430] = 0.0
    runs[0]["keep_pump_a"][401:430] = -1.0
    result = pd.study(tmp_path, runs, "T0")
    held = result["held"]
    assert held["screen"]["below_with_nonpositive_current_s"] == pytest.approx(0.29)
    assert held["screen"]["chosen_deficit_v"] >= 1.25
    assert held["screen"]["at_onset_v"] == 12.0
    assert held["screen"]["observed_performance_verified"] is False
    assert "Model check" in [f["label"] for f in pd.card(result | {"evidence": "a"}, [])["fields"]]
