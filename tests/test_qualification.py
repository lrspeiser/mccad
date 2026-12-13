import base64
import json
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from mccad.assembly_jobs import Job, SubmitJob, job_status, submit
from mccad.assembly_match import AssemblyMatch, match
from mccad.http import app
from mccad.imports import AssemblyReview, install, review
from mccad.packages import Artifact, ConflictFile, artifact
from mccad.qualification import Event, Evidence, GateRequest, Run, decision, evaluate, publish
from mccad.revisions import Missing

FIXTURE = Path("examples/qualification/locator-reference.step")


def test_fixture_preserves_reference_geometry_and_color(tmp_path, monkeypatch):
    from mccad.assembly_edit import AssemblyEdit, edit

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    digest = install(FIXTURE)
    data = review(AssemblyReview(source=digest))
    items = data["items"]
    assert len(items) == 9
    assert sum(r["properties"]["kind"] == "Edge" for r in items) == 1
    part = next(r for r in items if "Right locator" in r["names"][-1])
    assert len(part["properties"]["face_rgba"]) == 2
    clear = next(r for r in items if "Clear cover" in r["names"][-1])
    assert min(c[3] for c in clear["properties"]["face_rgba"].values()) == pytest.approx(0.34)
    result = edit(
        AssemblyEdit.model_validate(
            {
                "source": digest,
                "preview": False,
                "operations": [
                    {"op": "move", "target": clear["id"], "pose": {"translation_mm": [0, 0, 5]}}
                ],
            }
        )
    )
    assert result["matches"] == 9 and len(result["summary"]["unmeshed_ids"]) == 1
    reopened = tmp_path / "v2" / result["handle"].split(".")[0]
    parsed = json.loads((reopened / "reopened.json").read_text())
    assert not parsed["new_invalid_ids"]


def test_reordered_reference_matches_by_geometry(tmp_path, monkeypatch):
    from examples.qualification_fixture import make_fixture

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "db"))
    first = install(FIXTURE)
    other = tmp_path / "reordered.step"
    make_fixture(other, True)
    second = install(other)
    assert first != second
    result = match(AssemblyMatch(before=first, after=second))
    assert result["requires_approval"]
    assert not result["ambiguous"]
    assert len(result["suggested"]) == 9
    assert any(a != b["target"] for a, b in result["suggested"].items())


def test_ambiguous_twins_stop_mapping():
    from mccad.assembly_match import compare

    a = {
        "id": "1",
        "ref": "ref",
        "names": ["frame", "pin"],
        "bounds": [0, 0, 0, 1, 1, 2],
        "matrix": [[0, 0, 0]],
    }
    meta = {"ref": {"kind": "Solid", "triangles": 2}}
    before = {"source": "left", "definitions": meta, "instances": [a]}
    after = {
        "source": "right",
        "definitions": meta,
        "instances": [a | {"id": "2"}, a | {"id": "3"}],
    }
    result = compare(before, after)
    assert result["suggested"] == {}
    assert result["ambiguous"] == {"1": ["2", "3"]}


def test_deduplicated_job_resolves_to_one_revision(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    source = install(FIXTURE)
    items = review(AssemblyReview(source=source))["items"]
    clear = next(r for r in items if "Clear cover" in r["names"][-1])
    req = SubmitJob.model_validate(
        {
            "edit": {
                "source": source,
                "preview": False,
                "operations": [{"op": "suppress", "target": clear["id"]}],
            }
        }
    )
    first = submit(req)
    assert submit(req)["job"] == first["job"]
    deadline = time.monotonic() + 60
    progress = first
    while (
        progress["state"] not in {"complete", "cancelled", "failed"} and time.monotonic() < deadline
    ):
        time.sleep(0.1)
        progress = job_status(Job(job=first["job"]))
    assert progress["state"] == "complete", progress
    assert progress["result"]["matches"] == 8
    assert submit(req)["result"]["handle"] == progress["result"]["handle"]


def test_tenant_reads_are_isolated_and_resume_exact_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_PROJECTS", json.dumps({"alpha": "test-alpha", "beta": "test-beta"}))
    blob = bytes(range(256)) * (17 * 4096)

    def install_payload(root):
        (root / "data.bin").write_bytes(blob)
        return {"info": "roundtrip"}

    from mccad.api import PROJECT_ROOT

    scope = PROJECT_ROOT.set(tmp_path / "projects" / "alpha")
    try:
        handle = publish("test", install_payload)["handle"]
    finally:
        PROJECT_ROOT.reset(scope)
    request = {"handle": handle, "name": "data.bin", "offset": 1048573, "limit": 10}
    with TestClient(app) as client:
        accessible = client.post(
            "/v2/artifact", headers={"Authorization": "Bearer test-alpha"}, json=request
        )
        assert accessible.status_code == 200
        assert base64.b64decode(accessible.json()["base64"]) == blob[1048573:1048583]
        assert accessible.json()["next_offset"] == 1048583
        blocked = client.post(
            "/v2/artifact", headers={"Authorization": "Bearer test-beta"}, json=request
        )
        assert blocked.status_code == 404
    scope = PROJECT_ROOT.set(tmp_path / "projects" / "alpha")
    try:
        bundle = tmp_path / "projects" / "alpha" / "v2" / handle.split(".")[0] / "data.bin"
        with bundle.open("r+b") as fp:
            fp.seek(1048575)
            fp.write(b"5")
        with pytest.raises(ConflictFile):
            artifact(Artifact.model_validate(request))
    finally:
        PROJECT_ROOT.reset(scope)


def test_evidence_blocks_simulated_physical_qualification():
    request = GateRequest(source="a" * 64, design="b" * 64, protocol="c" * 64, rollback="a" * 64)
    evidence = Evidence(
        subject="prototype",
        source=request.source,
        design=request.design,
        protocol=request.protocol,
        method="simulated",
        verdict="passed",
        detail="A simulated result only",
        files={"report.json": "c" * 64},
    )
    report = decision(request, [evidence])
    assert report["decision"] == "hold"
    assert any(
        b["subject"] == "prototype" and b["reason"] == "method_mismatch" for b in report["blockers"]
    )


def test_accounting_rejects_missing_ball():
    common = {
        "design": "stock",
        "seed": 1,
        "load": "low",
        "source": "d" * 64,
        "protocol_sha256": "e" * 64,
        "horizon_s": 12.0,
        "provenance": "simulated",
    }
    run = Run(**common, events=[Event(ball="one", time_s=0, kind="accepted")])
    with pytest.raises(ValueError, match="every accepted ball"):
        evaluate(run)
    result = evaluate(
        Run(
            **common,
            events=[
                Event(ball="one", time_s=0, kind="accepted"),
                Event(ball="one", time_s=1, kind="reseated"),
                Event(ball="one", time_s=3, kind="delivered", outlet="left"),
            ],
        )
    )
    assert result["usable_capacity"] == 1 and result["outlets"] == {"left": 1, "right": 0}


def test_evidence_expiration_is_enforced(tmp_path, monkeypatch):
    from mccad import packages

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_QUALIFICATION_TTL_S", "30")

    def create(root):
        (root / "proof.json").write_text("{}")
        return {}

    bundle = publish("test", create)
    access = Artifact(handle=bundle["handle"], name="proof.json")
    assert artifact(access)["size"] == 2
    monkeypatch.setattr(packages.time, "time", lambda: bundle["expires_at_unix"])
    with pytest.raises(Missing, match="expired"):
        artifact(access)


def test_queue_cancel_before_execution(tmp_path, monkeypatch):
    import fcntl
    from contextlib import ExitStack

    from mccad.assembly_jobs import cancel

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    req = SubmitJob.model_validate(
        {"edit": {"source": "d" * 64, "operations": [{"op": "suppress", "target": "1"}]}}
    )
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    with ExitStack() as scope:
        for i in range(2):
            file = scope.enter_context((jobs / f"worker-{i}.lock").open("a"))
            fcntl.flock(file, fcntl.LOCK_EX)
        result = submit(req)
        status = Job(job=result["job"])
        assert cancel(status)["cancel_requested"]
        limit = time.monotonic() + 20
        while job_status(status)["state"] != "cancelled" and time.monotonic() < limit:
            time.sleep(0.1)
        assert job_status(status)["state"] == "cancelled"
