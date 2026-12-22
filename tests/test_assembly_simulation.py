import hashlib
import json
import shutil

import pytest
from pydantic import ValidationError

from mccad import assembly_simulation as sim
from mccad import simulator_modules as modules
from mccad.chat_results import receipts
from mccad.chat_tools import Context
from mccad.studio import board


@pytest.fixture
def placement(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    monkeypatch.setattr(modules, "cache_dir", lambda: tmp_path / "cache")
    sha = next(sim.ASSETS.glob("b849*.json")).stem
    thread = "board_9"
    pin = {"thread": thread, "sha": sha, "revision": 2}
    board.folder(thread).mkdir(parents=True)
    board.save(board.folder(thread) / "state.json", pin | {"offsets": {}, "source": "sample"})
    return Context(project="step-test", placement=pin)


def test_profile_and_scoping(placement):
    pin = placement.placement
    assert sim.capabilities(None) == []
    assert sim.capabilities(pin.model_copy(update={"sha": "a" * 64})) == []
    with pytest.raises(ValidationError):
        sim.ReplayCase(engine="maple_motor", path="/tmp/file")
    steps = sim.capabilities(pin)
    assert {m["engine"] for m in steps} == {"maple_motor", "roller_contact", "battery_sag"}
    assert not steps[1]["installed"] and not steps[1]["logs_attached"]
    path = board.folder(pin.thread) / "state.json"
    before = json.loads(path.read_bytes())
    for change in ({"revision": 3}, {"offsets": {"1": [0, 0, 1]}}):
        board.save(path, before | change)
        assert not sim.capabilities(pin)
        with pytest.raises(ValueError):
            sim.simulate(placement, sim.RollerCase(engine="roller_contact"))


@pytest.mark.parametrize(
    "case", [sim.PowerCase(engine="battery_sag"), sim.ReplayCase(engine="maple_motor")]
)
def test_replay_fails_closed(placement, tmp_path, monkeypatch, case):
    monkeypatch.setattr(sim, "java", lambda: tmp_path / "java")
    monkeypatch.setattr(modules, "download", lambda m: pytest.fail("network attempted"))
    with pytest.raises(ValueError, match="attach"):
        sim.simulate(placement, case)
    a, b = sim.inputs(placement.placement)
    a.parent.mkdir(parents=True)
    a.write_bytes(b"WPILOG000000")
    shutil.copy(a, b)
    with pytest.raises(ValueError, match="different"):
        sim.simulate(placement, case)
    b.write_bytes(b"WPILOG000001")
    with pytest.raises(ValueError, match="Enable"):
        sim.simulate(placement, case)
    assert not list((board.folder(placement.placement.thread) / "simulations").iterdir())


def test_cache_and_result_binding(placement, tmp_path, monkeypatch):
    module = sim.packages()[0]
    module.sha256 = hashlib.sha256(b"verified").hexdigest()
    path, _ = sim.cached_jar(module)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"other")
    assert sim.cached_jar(module)[1] is None
    path.write_bytes(b"verified")
    assert sim.cached_jar(module)[1] == b"verified"
    pin = placement.placement

    def runner(*_):
        return {
            "engine": "maple_motor",
            "title": "Motor replay",
            "installation": "verified local cache",
            "fit_match": 1,
            "check_match": 2,
            "mae_rps": 1.0,
            "mean_abs_rps": 12.0,
            "channel": "A",
            "team": 1,
            "event": "E",
            "active_seconds": 1,
            "fit_windows": 20,
            "gain_rps_per_volt": 1,
            "time_constant_ms": 2,
            "rmse_rps": 2,
            "peak_error_rps": 5,
            "limits": "motor only",
        }

    monkeypatch.setattr(sim, "replay", runner)
    result = sim.simulate(placement, sim.ReplayCase(engine="maple_motor"))
    (card,) = receipts("run_simulator", result)
    saved = board.folder(pin.thread) / "simulations" / card["simulationRun"] / "result.json"
    assert json.loads(saved.read_bytes())["source"] == pin.sha
    assert card["topic"] == "inline" and len(card["summary"]) <= 220
    assert "Q1" in card["summary"] and "Q2" in card["summary"]


def test_paired_counts():
    trials = [{"load": 1}, {"load": 4}, {"load": 4}]
    rows = [{"passed": 1}, {"passed": 3}, {"passed": 4}]
    assert sim.score(trials, rows) == {"passed": 8, "cleared": 2, "four_cleared": 1}
    with pytest.raises(ValueError):
        sim.score(trials, rows[:-1])


def test_program_origin():
    program = sim.drive_description([[3, -1.15], [3.24, 1]])
    assert "No exit means no reversal" in program["trigger"]
    assert program["changes"][0]["seconds_after_first_exit"] == 3
    card = sim.receipt(
        {
            "engine": "roller_contact",
            "installation": "local",
            "title": "Feeder comparison",
            "results": {},
            "reverse_program": program,
            "starts": 2,
            "deadline_s": 10,
            "guide": "A",
            "nominal_gap_mm": 4,
            "invalid_solids": 0,
            "limits": "screen",
            "evidence": "4" * 32,
        }
    )
    assert "240 ms, 3 s after first exit" in card["summary"]
