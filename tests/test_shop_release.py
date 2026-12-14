import asyncio
import hashlib
import json
from zipfile import ZipFile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from httpx import ASGITransport, AsyncClient

from examples.shop_release import PROJECT, replay
from mccad.delivery import BundleRef, FabricationPacket, fabrication_packet
from mccad.http import app
from mccad.packages import sha
from mccad.release import Authorize, approval_message, authorize, preflight, publish
from mccad.review_issues import ReviewIssueList, issue_list
from mccad.revisions import sign


def test_exact_packet_requires_matching_revision_signed_approval_and_unchanged_evidence(
    tmp_path, monkeypatch
):
    trace = asyncio.run(replay(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "release-test")

    def folder(event):
        return tmp_path / "v2" / event["run"]

    def handle(event):
        run = event["run"]
        return run + "." + sign(run + ":" + sha(folder(event) / "manifest.json"))

    blocked = trace["diagnostic"]
    failed = [row for row in blocked["issues"] if row["severity"] == "blocking"]
    assert len(failed) == 1
    assert failed[0]["id"] == "dimension_z_outside_tolerance" and failed[0]["target"] == "base"
    assert failed[0]["measurement"]["actual_mm"] == pytest.approx(5)
    assert failed[0]["measurement"]["nominal_mm"] == 6
    for event, evidence in (
        (trace["blocked"], "shop-packet.json"),
        (blocked, "release-preflight.json"),
    ):
        review = issue_list(ReviewIssueList(handle=handle(event)))
        issue = next(row for row in review["issues"] if row["code"] == failed[0]["id"])
        assert review["revision"] == trace["first"]["revision"]
        assert issue["occurrences"] == ["base"] and issue["severity"] == "blocker"
        assert issue["evidence"] == evidence
    with pytest.raises(ValueError, match="blocking issues"):
        authorize(
            Authorize(preflight=handle(blocked), reviewer="fixture_demo", signature="0" * 128)
        )

    release = trace["release"]
    receipt_file = folder(trace["approval"]) / "release-approval.json"
    receipt = json.loads(receipt_file.read_text())
    approval = Authorize(
        preflight=handle(trace["ready"]),
        reviewer=receipt["reviewer"],
        exceptions=receipt["exceptions"],
        signature=receipt["signature"],
    )
    with pytest.raises(ValueError, match="signature"):
        authorize(approval.model_copy(update={"signature": "f" * 128}))
    with pytest.raises(ValueError, match="one justification"):
        authorize(approval.model_copy(update={"exceptions": []}))
    assert authorize(approval)["run"] == trace["approval"]["run"]
    assert publish(BundleRef(handle=handle(trace["approval"])))["run"] == release["run"]

    with ZipFile(folder(release) / "shop-release.zip") as archive:
        packet_manifest = archive.read("packet-manifest.json")
        assert (
            hashlib.sha256(packet_manifest).hexdigest()
            == receipt["challenge"]["packet_manifest"]["sha256"]
        )
        for name, fingerprint in json.loads(packet_manifest)["sha256"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == fingerprint
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(receipt["public_key"])).verify(
            bytes.fromhex(receipt["signature"]),
            approval_message(receipt["challenge"], receipt["reviewer"], receipt["exceptions"]),
        )
        assert {
            "assembly.step",
            "part-base.step",
            "part-riser.step",
            "drawing.pdf",
            "project.mccad",
            "inspection-plan.csv",
            "bom.csv",
            "make-list.csv",
            "section-2.dxf",
        } <= set(archive.namelist())
        assert b"base,part,2,z,6.0,0.05,6.0,True" in archive.read("inspection-plan.csv")

    # A signature cannot be reused when a drawing is substituted or modified after review.
    pin = {"kind": "native", "project": PROJECT, "revision": release["revision"]}
    from mccad.packages import verified_manifest

    _, fixed_index, _, _ = verified_manifest(handle(trace["fixed"]))
    bom_hash = json.loads((folder(trace["fixed"]) / "shop-packet.json").read_text())["inputs"][
        "bom_manifest_sha256"
    ]
    (folder_of_bom,) = [
        path.parent for path in (tmp_path / "v2").glob("*/manifest.json") if sha(path) == bom_hash
    ]
    bom = json.loads((folder_of_bom / "manifest.json").read_text())
    request = {"source": pin, "profile": "mill_review", "bom": handle(bom)}
    with pytest.raises(ValueError, match="different project, branch or revision"):
        fabrication_packet(
            FabricationPacket.model_validate(
                request | {"drawings": handle(trace["before_drawing"])}
            )
        )
    missing = fabrication_packet(
        FabricationPacket.model_validate(
            request
            | {
                "drawings": handle(trace["after_drawing"]),
                "required_evidence": ["structural"],
            }
        )
    )
    unfinished = preflight(BundleRef(handle=missing["handle"]))
    assert not unfinished["eligible"]
    assert any(
        row["target"] == "structural" and row["id"] == "required_evidence_missing"
        for row in unfinished["issues"]
    )

    artifact = folder(fixed_index) / "drawing.pdf"
    original = artifact.read_bytes()
    artifact.write_bytes(b"replacement")
    with pytest.raises(ValueError, match="has changed"):
        publish(BundleRef(handle=handle(trace["approval"])))
    with pytest.raises(ValueError, match="missing or changed"):
        authorize(approval)
    artifact.write_bytes(original)
    (tmp_path / "release-reviewers.json").write_text("{}")
    with pytest.raises(ValueError, match="outside.*scope"):
        publish(BundleRef(handle=handle(trace["approval"])))

    async def check_http():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            body = {"handle": handle(trace["fixed"])}
            refused = await client.post("/v2/release/preflight", json=body)
            assert refused.status_code == 401
            allowed = await client.post(
                "/v2/release/preflight", json=body, headers={"Authorization": "Bearer release-test"}
            )
            assert allowed.status_code == 200 and allowed.json()["eligible"]

    asyncio.run(check_http())
