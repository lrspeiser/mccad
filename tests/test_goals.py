"""Exercise goal search independently of product names and chat completion."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from mccad import goals
from mccad.goal_model import GoalRequest
from mccad.http import app


def line(rate=4, parallel=1, **mission):
    def station(name, r):
        return {
            "name": name,
            "rate": r,
            "mass_kg": 1,
            "watts": 10,
            "cost": 10,
            "size_mm": [50, 25, 25],
            "max_lanes": parallel,
        }

    def store(cap):
        return {
            "name": f"Bin {cap}",
            "capacity": cap,
            "mass_kg": 1,
            "watts": 0,
            "cost": cap,
            "size_mm": [70, 100, 60],
        }

    return GoalRequest.model_validate(
        {
            "project": "parcels",
            "study": {
                "title": "Sort line",
                "goal": "Maximize sealed parcels per second",
                "item": "parcels",
                "mission": {"speed_spread": 0, **mission},
                "assumptions": ["Synthetic station ratings"],
                "inlet": [station("Load", rate)],
                "transfer": [station("Sort", rate)],
                "outlet": [station("Seal", rate)],
                "storage": [store(8), store(40)],
            },
        }
    )


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))


@pytest.mark.parametrize("mode,expected", [("cycle", 15), ("continuous", 14), ("burst", 12)])
def test_inventory(mode, expected):
    data = goals.design_optimize(line(mode=mode))
    assert data["status"] == "review_only"
    result = goals.flow_analyze(goals.GoalChoice(handle=data["handle"]))
    for _, received, stock, ready, gone, stops in result["trace"]:
        assert received == stock + ready + gone
        assert stops == 0
        assert 0 <= ready <= 4 and 0 <= stock <= 40
    assert result["trace"][-1][4] == expected
    assert result["holdout"] == data["summary"]["finalists"][0]["holdout"]
    assert data["summary"]["finalists"][0]["ideal_per_s"] >= result["holdout"]["mean"]


def test_change_rerun_and_frozen_parent(tmp_path):
    original = goals.design_optimize(line(deliver_s=1))
    old = goals.GoalRef(handle=original["handle"])
    before = goals.decision_explain(old)
    result = goals.decision_reconsider(
        goals.Reconsider(
            handle=old.handle,
            reason="Longer unloading",
            replace=goals.RevisionInputs(mission=goals.Mission(deliver_s=10)),
        )
    )
    assert result["summary"]["decision"] != original["summary"]["decision"]
    assert result["summary"]["revision"]["source_run"] == original["run"]
    assert goals.decision_explain(old) == before
    assert (
        goals.system_model(goals.GoalRef(handle=result["handle"]))["settings"]["study"]["mission"][
            "speed_spread"
        ]
        == 0
    )
    (tmp_path / "v2" / original["run"] / "settings.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        goals.system_model(old)


def test_capacity_lever_and_stops():
    req = line(rate=12, mode="continuous", deliver_s=10, speed_spread=0.1)
    req.study.outlet[0].rate = 2
    req.study.outlet[0].stops_per_min = 4
    a, b = [goals.design_optimize(req) for _ in range(2)]
    assert a["summary"] == b["summary"]
    d = goals.bottleneck_find(goals.GoalChoice(handle=a["handle"]))
    assert d["levers"] == ["outlet"]
    assert d["changes"][0]["delta_per_s"] > 0
    assert d == a["summary"]["diagnosis"]
    assert a["summary"]["finalists"][0]["holdout"]["stops_per_run"] > 0


def test_screen_cross_and_caps():
    req = line(parallel=4)
    req.study.limits.watts = 40
    data = goals.goal_define(req)
    rows = goals.architecture_generate(goals.GoalPage(handle=data["handle"]))
    assert rows["generated"] == 128 and rows["eligible"] == 8
    cross = goals.architecture_combine(
        goals.GoalCross(
            handle=data["handle"], first="01-01-01-01", second="04-11-04-04", inherit=["inlet"]
        )
    )
    assert cross["id"] == "04-01-01-01" and cross["rejected"] == ["watts"]
    req.study.limits.cost = 1
    blocked = goals.design_optimize(req)
    assert blocked["summary"]["status"] == "infeasible"
    assert blocked["summary"]["decision"] is None and blocked["summary"]["trial_count"] == 0
    with pytest.raises(ValueError):
        goals.goal_layout(goals.GoalChoice(handle=blocked["handle"], candidate=cross["id"]))


def test_no_throughput_or_fake_target_hit():
    a = goals.design_optimize(line(rate=0.1, deliver_s=0.25, target_per_s=1))
    assert a["summary"]["status"] == "no_output"
    assert not a["summary"]["target_met"]
    with pytest.raises(ValidationError):
        line(deliver_s=0.32)
    with pytest.raises(ValidationError):
        line(rate=float("inf"))


def test_review_only_layout_and_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_TOKEN", "test")
    with TestClient(app) as api:
        url = "/v2/goals/design-optimize"
        payload = line(parallel=2).model_dump(mode="json")
        assert api.post(url, json=payload).status_code == 401
        api.headers["Authorization"] = "Bearer test"
        response = api.post(url, json=payload)
        assert response.status_code == 200, response.text[:500]
        h = {"handle": response.json()["handle"]}
        for tool in [
            "decision-explain",
            "experiment-plan",
            "goal-decompose",
            "flow-analyze",
            "bottleneck-find",
            "system-model",
        ]:
            assert api.post("/v2/goals/" + tool, json=h).status_code == 200
        cases = api.post(
            "/v2/goals/sensitivity-analyze", json={**h, "deliver_seconds": [1, 2, 3]}
        ).json()
        assert len(cases["cases"]) == 3
        result = api.post("/v2/goals/goal-layout", json=h).json()
        assert not result["can_commit"]
        assert result["checkpoint"]["interference_count"] == 0
        assert result["checkpoint"]["brief_checks"]["status"] == "unverified"
        assert (tmp_path / "v2" / result["run"] / "assembly.step").is_file()
        assert "assembly.glb" in result["sha256"]
        assert all(
            c["status"] == "passed"
            for c in result["checkpoint"]["brief_checks"]["checks"]
            if c["label"].startswith("Module")
        )
        assert json.loads(Path("docs/openapi.json").read_text())["paths"][url]["post"]


def test_screen_budget_geometry_and_null_patch():
    req = line(parallel=3)
    req.study.simulation_limit = 6
    req.study.limits.cost = 200
    first = goals.design_optimize(req)
    assert first["summary"]["simulated"] == 6
    revision = goals.Reconsider.model_validate(
        {
            "handle": first["handle"],
            "reason": "Clear cap and search all",
            "replace": {"limits": {"cost": None}, "simulation_limit": 400},
        }
    )
    second = goals.decision_reconsider(revision)
    assert second["summary"]["simulated"] == 54
    assert not second["summary"]["limits"]
    assert second["summary"]["revision"]["changes"]["simulation_limit"] == {
        "before": 6,
        "after": 400,
    }
    req.study.mission.sphere_diameter_mm = 80
    assert goals.design_optimize(req)["summary"]["violations"]["storage_geometry"] == 54


def test_video_evidence(tmp_path):
    import shutil

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Requires ffmpeg")
    pytest.importorskip("cv2")
    study = goals.design_optimize(line())
    film = goals.goal_video(goals.GoalRef(handle=study["handle"]))
    assert film["summary"]["source_run"] == study["run"]
    assert film["summary"]["film"]["duration_s"] == 21
    assert (tmp_path / "v2" / film["run"] / "flow.mp4").stat().st_size > 10000


def test_layout_comparison_is_scoped_and_safe():
    from mccad.goal_compare import CompareLayouts, compare_data, viewer_goal_compare

    req = line()
    req.study.assumptions = ["110 mm deck datum.", "a </script><script>alert(1)</script>"]
    req.study.evidence = ["Opening assumed as 1278 x 565.15 mm trench opening."]
    result = goals.design_optimize(req)
    query = CompareLayouts(project=req.project, handle=result["handle"])
    data = compare_data(query)
    assert data["initial"][0] == result["summary"]["decision"]
    assert len(set(data["initial"])) == 2
    assert data["opening"] == 565.15 and data["deck"] == 110
    for row in data["layouts"]:
        saved = next(r for r in result["summary"]["finalists"] if r["id"] == row["id"])
        assert row["holdout"] == saved["holdout"] and row["totals"] == saved["totals"]
    html = viewer_goal_compare(query)["html"]
    assert result["handle"] not in html and "</script><script>" not in html
    assert "/*STUDY*/" not in html
    with pytest.raises(ValueError, match="different project"):
        compare_data(query.model_copy(update={"project": "wrong"}))
    with pytest.raises(ValueError, match="different project"):
        compare_data(query.model_copy(update={"branch": "wrong"}))


def test_concept_binding_never_guesses_from_display_order():
    from mccad.goal_compare import _concepts, _height_hint

    a, b = "10-01-11-13", "11-11-11-13"

    def concept(title, text):
        return {"name": title, "approach": text, "benefits": [], "tradeoffs": []}

    options = [
        concept("B", b),
        concept("A", a),
        concept("both", f"{a} or {b}"),
        concept("unlinked", "Draft"),
    ]
    doc = {"review": {"concepts": options}, "brief_version": 5, "review_brief_version": 5}
    assert _concepts(doc, {a, b})[a]["name"] == "A"
    options.append(concept("duplicate", a))
    assert set(_concepts(doc, {a, b})) == {b}
    doc["brief_version"] += 1
    assert not _concepts(doc, {a, b})
    assert _height_hint(["110 mm", "115 mm"], r"(\d+) mm") is None
