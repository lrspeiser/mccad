import json

import cadquery as cq
from starlette.testclient import TestClient

from examples.cad_heal_demo import fixture
from mccad.assembly_edit import revision
from mccad.http import app
from mccad.imports import AssemblyReview, home, install, review, source_file
from mccad.packages import sha, verified_manifest


def test_scoped_sewing_retains_shared_occurrences_and_supports_further_edits(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("MCCAD_TOKEN", "fixture-token")
    path = tmp_path / "fixture.step"
    fixture(path)
    source = install(path)
    original = review(AssemblyReview(source=source))
    first, sibling = [row for row in original["items"] if row["properties"]["kind"] != "Solid"]
    request = {"source": source, "method": "sew_closed_shell", "targets": [first["id"]]}
    with TestClient(app, headers={"Authorization": "Bearer fixture-token"}) as client:
        rejected = client.post("/v2/cad/heal", json=request | {"tolerance_mm": 0.001})
        assert rejected.status_code == 200, rejected.text
        blocked = rejected.json()
        assert blocked["status"] == "repair_blocked"
        assert set(blocked["sha256"]) == {"repair-report.json"}
        root, _, _, _ = verified_manifest(blocked["handle"])
        report = json.loads((root / "repair-report.json").read_text())
        assert report["results"][0]["code"] == "OPEN_OR_NONMANIFOLD_SKIN"
        assert report["results"][0]["free_edges"] > 0

        checked = client.post("/v2/cad/heal", json=request | {"tolerance_mm": 0.01})
        assert checked.status_code == 200, checked.text
        selected = checked.json()
        assert selected["status"] == "review_only", selected
        resulting = {row["id"]: row for row in selected["items"]}
        assert resulting[first["id"]]["properties"]["kind"] == "Solid"
        assert resulting[sibling["id"]]["ref"] == f"{source}:{sibling['ref']}"
        assert resulting[sibling["id"]]["properties"] == sibling["properties"] | {
            "source": source,
            "library_ref": sibling["ref"],
        }
        for row in original["items"]:
            assert resulting[row["id"]]["matrix"] == row["matrix"]
            assert resulting[row["id"]]["names"] == row["names"]
            assert resulting[row["id"]]["properties"]["rgba"] == row["properties"]["rgba"]

        second = client.post(
            "/v2/cad/heal",
            json={
                "base": selected["handle"],
                "method": "sew_closed_shell",
                "targets": [sibling["id"]],
                "tolerance_mm": 0.01,
            },
        )
        assert second.status_code == 200 and second.json()["status"] == "review_only", second.text
        moved = client.post(
            "/v2/assembly/edit",
            json={
                "base": second.json()["handle"],
                "operations": [
                    {"op": "move", "target": sibling["id"], "pose": {"translation_mm": [100, 0, 0]}}
                ],
                "preview": False,
            },
        )
        assert moved.status_code == 200, moved.text
        handle = moved.json()["handle"]
        verified = client.post("/v2/cad/validate", json={"handle": handle})
        assert verified.status_code == 200, verified.text
        details = verified.json()
        assert details["solids"] == 3 and details["finish_definitions_checked"] >= 2
        assert details["failed_ids"] == []
        assert details["max_translation_error_mm"] < 1e-6
        assert sha(source_file(home(source))) == sha(path) == source

        _, tree = revision(handle)
        repair = next(meta for meta in tree["definitions"].values() if "library_sha256" in meta)
        (home(repair["source"]) / "library" / (repair["library_ref"] + ".bin")).write_bytes(
            b"broken"
        )
        corrupt = client.post("/v2/cad/validate", json={"handle": handle})
        assert corrupt.status_code == 422 and "no longer matches" in corrupt.json()["error"]


def test_repair_solid_reorients_an_inside_out_brep(tmp_path, monkeypatch):
    from mccad.cad_heal import HealCAD, heal_cad

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "out"))
    path = tmp_path / "inverted.brep"
    solid = cq.Solid.makeBox(10, 10, 10)
    cq.Shape.cast(solid.wrapped.Reversed()).exportBrep(str(path))
    source = install(path)
    target = review(AssemblyReview(source=source))["items"][0]["id"]
    healed = heal_cad(
        HealCAD(source=source, method="repair_solid", tolerance_mm=0.01, targets=[target])
    )
    assert healed["status"] == "review_only", healed
    root, _, _, _ = verified_manifest(healed["handle"])
    evidence = json.loads((root / "repair-report.json").read_text())["results"][0]
    assert evidence["before"]["volume_mm3"] < 0 < evidence["after"]["volume_mm3"]
    assert evidence["geometry_delta"]["relative_solid_volume_change"] < 1e-9
