"""End-to-end engineering evidence without hardware, network access or a vendor file."""

import json

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from mccad.circuit_review import PowerCase, power_budget
from mccad.design_review import ReviewRequest, Scenario, Terrain, clearance, review
from mccad.engineering import EngineeringLimit, evaluate
from mccad.http import app
from mccad.packages import verified_manifest
from tests.test_viewer_review import bundle

POWER = {
    "source_v": 12,
    "common_mohm": 20,
    "current_limit_a": 14,
    "loads": [
        {"device": "drive", "current_a": 10, "loop_mohm": 30, "min_v": 11.5},
        {"device": "logic", "current_a": 2, "loop_mohm": 10, "min_v": 10},
    ],
}


def test_power_budget_and_crest():
    power = power_budget(PowerCase.model_validate(POWER))
    assert power["bus_v"] == pytest.approx(11.76)
    assert power["loss_w"] == pytest.approx(5.92)
    assert [x["status"] for x in power["checks"]] == ["passed", "failed", "passed"]
    with pytest.raises(ValidationError):
        PowerCase.model_validate(POWER | {"loads": POWER["loads"] * 2})
    terrain = Terrain(tire_deflection_mm=5, flex_mm=2, obstacle_mm=39, crest_break_deg=20)
    data = clearance(
        {"motor_floor_mm": 52}, {"a": {"origin": [0, 0, 0]}, "b": {"origin": [0, 500, 0]}}, terrain
    )
    assert data["obstacle_margin_mm"] == 6 and data["crest_margin_mm"] == pytest.approx(
        0.91825, abs=0.001
    )
    with pytest.raises(ValueError, match="datum"):
        clearance(None, {}, terrain)
    check = EngineeringLimit(
        kind="engineering", metric="motor_floor_mm", operator=">=", limit=53, label="Ground"
    )
    assert evaluate(check, {})["status"] == "unverified"
    assert evaluate(check, {"motor_floor_mm": (52, "vendor-fit.json")})["status"] == "failed"


def test_signed_review_and_circuits(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "local")
    (tmp_path / "v2").mkdir()
    old = bundle(tmp_path, "a", clashes=[])
    new = bundle(tmp_path, "b", clashes=[])
    link = {
        "net": "power",
        "source": "hub",
        "sink": "logic",
        "points_mm": [[0, 0, 0], [0, 3, 4], [12, 3, 4]],
        "cable": "test pair",
        "slack_mm": 3,
    }
    scenario = Scenario.model_validate({"cables": [link], "power": POWER})
    data = review(
        ReviewRequest(
            handle=new["handle"],
            baseline=old["handle"],
            scenario=scenario,
            record=True,
            show_wiring=True,
        )
    )
    assert data["difference"]["total"] == 2
    assert data["electrical"]["links"][0]["allowance_mm"] == 20
    assert data["electrical"]["warnings"] == ["Unmatched load devices: drive"]
    root, record, *_ = verified_manifest(data["scenario_handle"])
    assert record["source_run"] == new["run"]
    command = json.loads((tmp_path / "desktop/commands" / (data["command"] + ".json")).read_text())
    assert command["style"]["wiring"] == data["electrical"]["links"]
    assert review(ReviewRequest(handle=old["handle"]))["electrical"] is None
    with TestClient(app) as client:
        assert client.post("/v2/electrical/power", json=POWER).status_code == 401
        client.headers["authorization"] = "Bearer local"
        assert client.post("/v2/electrical/power", json=POWER).json()["total_a"] == 12
        saved = client.post("/v2/engineering/review", json={"handle": new["handle"]}).json()
        assert saved["electrical"] == data["electrical"]
    (root / "scenario.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        review(ReviewRequest(handle=new["handle"]))


def test_preview_compares_to_viewed_option_and_reopens_missing_checks(tmp_path, monkeypatch):
    from mccad.packages import publish_files, save

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    (tmp_path / "v2").mkdir()
    fixture = bundle(tmp_path, "a", clashes=[])
    source = tmp_path / "v2" / fixture["run"]

    def model(**extra):
        folder = tmp_path / "comparison"
        folder.mkdir()
        for name in ("plan.json", "assembly.glb", "properties.json"):
            (folder / name).write_bytes((source / name).read_bytes())
        if extra.pop("fitted", False):
            for name in ("vendor-fit.json", "electrical.json", "loads.json"):
                save(folder, name, {})
        return publish_files(
            folder, {"project": "fixture", "status": "preview", "base": "a" * 64} | extra
        )

    prior = model(fitted=True)
    tray = model(compared_to=prior["run"])
    change = review(ReviewRequest(handle=tray["handle"]))
    assert change["baseline"] == prior["run"]
    assert len(change["checks"]) == 3
    assert all(check["status"] == "unverified" for check in change["checks"])
    other = model(branch="other", compared_to=prior["run"])
    assert review(ReviewRequest(handle=other["handle"]))["baseline"] is None
    with pytest.raises(ValueError, match="same project branch"):
        review(ReviewRequest(handle=other["handle"], baseline=prior["handle"]))
