import asyncio
import json
from zipfile import ZipFile

import cadquery as cq
import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient

from examples.material_fixture import PROJECT, aluminum, replay
from mccad.assembly_edit import ExportCAD, export_cad, revision
from mccad.http import app
from mccad.imports import install
from mccad.structural import StructuralPlan, case_plan


def test_material_locks_bom_and_exact_mass_are_replayable(tmp_path, monkeypatch):
    trace = asyncio.run(replay(tmp_path))
    before, after = (trace[name]["mass_review"] for name in ("steel", "accepted"))
    assert before["status"] == "over_limit"
    assert before["mass_g"] == pytest.approx(126.792)
    assert after["mass_g"] == pytest.approx(104.328)
    assert after["center_mm"] == pytest.approx([58.52173913, 26, 3.67080745])
    assert np.linalg.eigvalsh(after["inertia_g_mm2"]).min() > 0
    assert after["inertia_g_mm2"][2][2] == pytest.approx(128265.4487)
    archive = trace["archive"]
    with ZipFile(tmp_path / "v2" / archive["run"] / archive["name"]) as bundle:
        bodies = [bundle.read(name) for name in bundle.namelist() if name.endswith(".jsonl")]
        assert any(b"tk-2018-06" in body for body in bodies)
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    revision = trace["accepted"]["revision"]
    plan = case_plan(
        StructuralPlan.model_validate(
            {
                "source": {"kind": "native", "project": PROJECT, "revision": revision},
                "occurrence": "base",
                "regions": {"root": {"point_mm": [0, 26, 3], "outward": [-1, 0, 0]}},
                "supports": [{"region": "root"}],
                "loads": [{"id": "weight", "body_acceleration_m_s2": [0, 0, -9.80665]}],
                "mesh": {"coarse_mm": 7, "fine_mm": 4.5},
            }
        )
    )
    artifact = tmp_path / "v2" / plan["run"] / "analysis-case.json"
    record = json.loads(artifact.read_text())
    assert record["inputs"]["material"]["density_kg_m3"] == 2700
    assert record["material_lock"]["material"]["version"] == "tk-2018-06"


def test_imported_mass_distinguishes_missing_and_one_grade_for_repeated_occurrences(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "mass-test")
    plate = cq.Solid.makeBox(10, 18, 4)
    assembly = cq.Assembly(name="fixture")
    assembly.add(plate, name="left")
    assembly.add(plate, name="right", loc=cq.Location((30, 0, 0)))
    path = tmp_path / "fixture.step"
    assembly.export(str(path))
    exported = export_cad(ExportCAD(source=install(path)))
    _, tree = revision(exported["handle"])
    (definition,) = tree["definitions"]
    source = {"kind": "exchange", "handle": exported["handle"]}

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer mass-test"},
        ) as client:

            async def check(materials, limit):
                response = await client.post(
                    "/v2/analysis/mass",
                    json={
                        "source": source,
                        "exchange_materials": materials,
                        "max_mass_g": limit,
                    },
                )
                assert response.status_code == 200, response.text
                bundle = response.json()
                return json.loads((tmp_path / "v2" / bundle["run"] / "mass.json").read_text())

            unknown = await check({}, 10)
            assert unknown["status"] == "incomplete" and unknown["mass_g"] is None
            assert unknown["center_mm"] is None and unknown["missing_mass_count"] == 2
            report = await check({definition: aluminum()}, 4)
            assert report["status"] == "within_limit"
            assert report["mass_g"] == pytest.approx(3.888)
            assert report["center_mm"] == pytest.approx([20, 9, 2])
            assert report["inertia_g_mm2"][2][2] == pytest.approx(
                3.888 * (225 + (10**2 + 18**2) / 12)
            )
            assert len(report["occurrences"]) == 2
            invalid = await client.post(
                "/v2/analysis/mass",
                json={
                    "source": source,
                    "exchange_materials": {"missing": aluminum()},
                },
            )
            assert invalid.status_code == 422, invalid.text

    asyncio.run(exercise())
