import asyncio
import base64
import json
from hashlib import sha256
from zipfile import ZipFile

import pytest

from examples.engineering_evidence_demo import (
    PART,
    PROJECT,
    base_requirement,
    replay,
    synthetic_reading,
)
from mccad.cad_evidence import CADPin
from mccad.cad_ingest import RegisterCAD, register, upload_path
from mccad.delivery import BundleRef, FabricationPacket, fabrication_packet
from mccad.engineering_evidence import (
    AddEvidence,
    MeasurementEvidence,
    ReadEvidence,
    add_evidence,
    measurement,
    read_evidence,
)
from mccad.packages import sha
from mccad.release import preflight, publish
from mccad.revisions import Write, commit, sign
from mccad.study import digest


@pytest.mark.parametrize(
    ("value", "origin", "outcome"),
    [
        (6.03, "observed", "within_limits"),
        (6.04, "observed", "indeterminate"),
        (6.08, "observed", "outside_limits"),
        (6.0, "synthetic", "synthetic"),
    ],
)
def test_measurement_uses_full_uncertainty_interval(value, origin, outcome):
    upload = {"sha256": "a" * 64, "size": 12}
    request = synthetic_reading(upload) | {
        "origin": origin,
        "reading": {"value": value, "unit": "mm"},
    }
    cad = CADPin(
        {}, set(), set(), {"metadata": {"requirements": {"base_thickness": base_requirement()}}}
    )
    result = measurement(MeasurementEvidence.model_validate(request), cad)
    assert result["status"] == outcome
    assert result["acceptance_bounds"] == [5.95, 6.05]


def test_evidence_replays_and_follows_the_reviewed_packet(tmp_path, monkeypatch):
    pytest.importorskip("gmsh")
    pytest.importorskip("skfem")
    trace = asyncio.run(replay(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    def handle(event):
        run = event["run"]
        fingerprint = sha(tmp_path / "v2" / run / "manifest.json")
        return run + "." + sign(run + ":" + fingerprint)

    released = trace["release"]
    released_handle = handle(released)
    datum = trace["inspection"]["record"]
    link = read_evidence(ReadEvidence(handle=released_handle, record_id=datum["id"]))
    assert link["record"] == datum
    assert [claim["id"] for claim in link["claims"]] == ["step_span", "fixture_load"]
    records = link["records"]
    with ZipFile(tmp_path / "fixture-evidence-release.zip") as archive:
        challenge = json.loads(archive.read("release-approval.json"))["challenge"]
        assert challenge["evidence_set_sha256"] == digest(
            {"records": records, "claims": link["claims"]}
        )
        packet = json.loads(archive.read("packet-manifest.json"))
        for record in records:
            for name in record["files"].values():
                assert sha256(archive.read(name)).hexdigest() == packet["sha256"][name]
        sample = next(row for row in records if row["assessment"] == "synthetic")
        assert b"synthetic" in archive.read(sample["files"]["upload-1.csv"])
        solver = next(row for row in records if row["selector"]["kind"] == "simulation")
        assert {"analysis-case.json", "analysis-part.step", "analysis-result.json"} <= solver[
            "files"
        ].keys()

    pin = {"kind": "native", "project": PROJECT, "revision": released["revision"]}
    revised = commit(
        Write(
            project=PROJECT,
            key="changed-revision",
            base=pin["revision"],
            metadata={"title": "Revision after review"},
        )
    )
    with pytest.raises(ValueError, match="different project, branch or revision"):
        add_evidence(
            AddEvidence.model_validate(
                {
                    "source": pin | {"revision": revised["revision"]},
                    "scope": PART,
                    "title": "Mismatch",
                    "record": {
                        "kind": "inspection",
                        "sheet": 2,
                        "axis": "z",
                        "drawing": handle(trace["drawings"]),
                    },
                }
            )
        )

    # A vendor attachment is traceable and requires a review exception.
    payload = b"Fixture-only supplier document. This is a software test."
    upload = {"format": "evidence", "size": len(payload), "sha256": sha256(payload).hexdigest()}
    registered = RegisterCAD(**upload, data_base64=base64.b64encode(payload).decode())
    assert register(registered)["complete"]
    vendor = AddEvidence.model_validate(
        {
            "source": pin,
            "scope": PART,
            "title": "Stock reference test",
            "record": {
                "kind": "vendor",
                "vendor": "andymark",
                "sku": "am-5675",
                "document": "datasheet",
                "observed_on": "2026-12-13",
                "issuer": "Software test",
                "reference": "Reference fixture",
                "attachments": [upload | {"label": "Fixture document", "extension": "txt"}],
            },
        }
    )
    recorded = add_evidence(vendor)
    packet = fabrication_packet(
        FabricationPacket.model_validate(
            {
                "source": pin,
                "profile": "mill_review",
                "drawings": handle(trace["drawings"]),
                "bom": handle(trace["bom"]),
                "evidence_records": [recorded["handle"]],
                "required_records": [
                    {
                        "id": "stock_document",
                        "scope": PART,
                        "selector": recorded["record"]["selector"],
                    }
                ],
            }
        )
    )
    audited = preflight(BundleRef(handle=packet["handle"]))
    assert audited["eligible"] and audited["evidence_claims"][0]["satisfied"]
    assert {"id": "review_vendor_document", "target": recorded["record"]["id"]} in audited[
        "challenge"
    ]["required_exceptions"]
    (upload_path(registered) / "source.evidence").write_bytes(b"x" * len(payload))
    with pytest.raises(ValueError, match="digest changed"):
        add_evidence(vendor)

    original = tmp_path / "v2" / trace["shop_packet"]["run"] / link["packet_files"]["evidence.json"]
    original.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="has changed"):
        publish(BundleRef(handle=handle(trace["approval"])))
