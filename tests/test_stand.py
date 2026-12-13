"""Display rise across material, geometry, STEP, beam and API boundaries."""

import asyncio
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import ezdxf
import pytest
from httpx import ASGITransport, AsyncClient

from mccad.http import app
from mccad.stand import STYLES, WOODS
from mccad.synthesis import Synthesize, rank, synthesize


def brief():
    return json.loads(Path("examples/stand/studio.json").read_text())


def test_ungrouped_search_and_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    request = Synthesize.model_validate(brief() | {"screen_only": True})
    result = synthesize(request)
    assert result["outcome"] == "screen_only"
    assert not list(tmp_path.iterdir())
    matrix = result["screen"]["best_per_group"]
    assert len(matrix) == len(STYLES) * len(WOODS)
    assert matrix[0]["parameters"]["wood"] == "walnut"
    assert matrix[0]["parameters"]["style"] == "bridge"
    assert matrix[0]["score"][0] == 170
    assert matrix[0]["score"][1] == pytest.approx(1942.2888)
    assert result["screen"]["evaluated"] == 10944
    assert result["screen"]["screen_passed"] == 972
    assert (
        rank(request.requirement.model_copy(update={"housing_bottom_mm": 96}))[0][0].score[0] == 190
    )
    fail = synthesize(
        request.model_copy(
            update={"requirement": request.requirement.model_copy(update={"max_width_mm": 625})}
        )
    )
    assert fail["outcome"] == "no_screen_match" and fail["bundle"] is None
    assert not list(tmp_path.iterdir())


def test_serve_stand(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")

    async def submit():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://mccad") as client:
            r = await client.post(
                "/v2/synthesize", json=brief(), headers={"Authorization": "Bearer test"}
            )
            assert r.status_code == 200, r.text
            return r.json()

    result = asyncio.run(submit())
    assert result["outcome"] == "selected"
    bundle = result["bundle"]
    root = tmp_path / "v2" / bundle["run"]
    fit = bundle["fit"]
    assert fit["size_mm"] == pytest.approx([660, 200, 170])
    assert fit["seats"] == 2 and bundle["interference_count"] == 0
    assert fit["loaded_gap_mm"] == pytest.approx(15.637066)
    assert fit["reaction_n"][0] == pytest.approx(fit["reaction_n"][1])
    assert fit["sag_mm"] == pytest.approx(0.4629339914)
    assert fit["assembly_step_sha256"] == bundle["sha256"]["assembly.step"]
    assert set(json.loads((root / "sequence.json").read_bytes())["tracks"]) == {
        "left",
        "right",
        "deck",
    }
    model = ezdxf.readfile(root / "deck.dxf").modelspace()
    slots = list(model.query('LWPOLYLINE[layer=="UNDERSIDE_4MM_DEEP"]'))
    assert len(slots) == 2 and all(s.closed for s in slots)
    for slot in slots:
        assert slot[1][0] - slot[0][0] == pytest.approx(19.2)


def test_published_comparison():
    results = Path("examples/stand/results")
    comparison = json.loads((results / "comparison.json").read_bytes())
    assert comparison["rejected"]["nominal_gap_mm"] == pytest.approx(-8.9)
    assert comparison["rejected"]["failed"][0]["metric"] == "loaded_gap_mm"
    for key, entry in comparison["exports"].items():
        archive = results / f"{key}.zip"
        assert sha256(archive.read_bytes()).hexdigest() == entry["archive_sha256"]
        with ZipFile(archive) as z:
            assert z.read("assembly.step") == (results / f"{key}.step").read_bytes()
            for member, expected in json.loads(z.read("manifest.json"))["sha256"].items():
                assert sha256(z.read(member)).hexdigest() == expected
            assert json.loads(z.read("fit.json")) == entry["fit"]
            assert len(json.loads(z.read("plan.json"))["placements"]) == 3


def test_replay_evidence():
    data = json.loads(Path("examples/milestones/evidence.json").read_bytes())
    assert len(data["parts"]) == 10 and sum(data["operations"].values()) == 113
    assert data["history"]["actual_finalist_attempts"] == 1
    assert len(data["diagnostic"]["interferences"]) == 8
    for row in data["diagnostic"]["joints"]:
        assert row["miss_mm"] == pytest.approx(40**0.5)
        assert row["stale_overlap_mm3"] > 79
        assert row["corrected_overlap_mm3"] == 0
    assert data["corrected"]["interferences"] == []
