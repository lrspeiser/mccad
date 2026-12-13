import asyncio
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.project_transfer import PROJECT, fixture, intent, transfer, width
from mccad.api import PROJECT_ROOT
from mccad.http import app
from mccad.project_archive import (
    HISTORY,
    MANIFEST,
    CloneProject,
    encode,
    project_clone,
    restore_file,
    write_archive,
)
from mccad.project_history import RevisionList, history
from mccad.revisions import Conflict, Missing, Read, Write, commit, read
from mccad.study import digest


def test_portable_mcp_handoff_and_native_revision_edit(tmp_path):
    trace = asyncio.run(transfer(tmp_path))
    revisions = [item["revision"] for item in trace["versions"]["history"]]
    assert trace["import"]["revision_map"] == {revision: revision for revision in revisions}
    assert trace["intent"]["metadata"]["interfaces"]["first_mount"]["point_mm"] == [12, 18, 8]
    assert trace["difference"]["model_changed"] and not trace["difference"]["metadata_changed"]
    assert "feature.finished" in trace["difference"]["changed"]
    assert trace["import"]["head"] != trace["final"]["revision"]
    step = tmp_path / "recipient" / "v2" / trace["final"]["run"] / "assembly.step"
    solids = sorted(cq.importers.importStep(str(step)).solids().vals(), key=lambda x: x.Center().x)
    assert len(solids) == 2 and all(solid.isValid() for solid in solids)
    assert solids[0].Volume() == pytest.approx((60 * 36 - 2 * math.pi * 3**2) * 8)
    assert solids[1].BoundingBox().xmin - solids[0].BoundingBox().xmax == pytest.approx(15)


def make_history(path, monkeypatch, metadata=True):
    monkeypatch.setenv("MCCAD_OUT", str(path))
    first = commit(
        Write(
            project=PROJECT,
            key="initial",
            source=fixture(),
            metadata=intent() if metadata else None,
        )
    )
    second = commit(
        Write(project=PROJECT, key="wider", base=first["revision"], operations=[width(54)])
    )
    return first, second


def test_archive_clone_and_retry_preserve_native_ancestry(tmp_path, monkeypatch):
    source = tmp_path / "source"
    first, second = make_history(source, monkeypatch)
    request = Read(project=PROJECT)
    path = tmp_path / "transfer.mccad"
    write_archive(request, path)
    earlier = tmp_path / "old.mccad"
    write_archive(Read(project=PROJECT, revision=first["revision"]), earlier)
    assert write_archive(request, tmp_path / "repeat.mccad").count == 2
    assert path.read_bytes() == (tmp_path / "repeat.mccad").read_bytes()
    assert Read(project=PROJECT, revision=first["revision"]).revision != second["revision"]
    with pytest.raises(Conflict, match="PROJECT_EXISTS"):
        restore_file(earlier)
    replica = project_clone(CloneProject(project=PROJECT, target="receiver"))
    assert replica["head"] != second["revision"]
    assert read(Read(project="receiver"))["parent"] == replica["revision_map"][first["revision"]]
    assert project_clone(CloneProject(project=PROJECT, target="receiver"))["reused"]
    assert read(Read(project=PROJECT))["revision"] == second["revision"]
    annotated = commit(
        Write(
            project=PROJECT,
            key="notes",
            base=second["revision"],
            metadata=intent() | {"title": "Updated sensor fixture"},
        )
    )
    assert annotated["metadata"]["title"] == "Updated sensor fixture"
    assert annotated["model_sha256"] == second["model_sha256"]
    assert annotated["changed"] == ["project.metadata"]
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "destination"))
    # Competing imports serialize their writes and reuse the same complete ancestry.
    with ThreadPoolExecutor(max_workers=2) as pool:
        imported = list(pool.map(restore_file, [path, path]))
    assert sorted(item["reused"] for item in imported) == [False, True]
    assert all(item["head"] == second["revision"] for item in imported)
    third = commit(
        Write(project=PROJECT, key="narrow", base=second["revision"], operations=[width(51)])
    )
    reused = restore_file(path)
    assert reused["head"] == third["revision"] and reused["imported_head"] == second["revision"]
    assert len(history(RevisionList(project=PROJECT))["history"]) == 3
    assert len(history(RevisionList(project=PROJECT, revision=second["revision"]))["history"]) == 2


def rewrite(archive, target, mutate, rehash_revision):
    with ZipFile(archive) as pack:
        summary = json.loads(pack.read(MANIFEST))
        rows = [json.loads(line) for line in pack.read(HISTORY).splitlines()]
    mutate(rows[-1]["record"])
    if rehash_revision:
        rows[-1]["revision"] = digest(rows[-1]["record"])
    payload = b"".join(encode(row) + b"\n" for row in rows)
    summary["head"] = rows[-1]["revision"]
    summary["history_sha256"] = hashlib.sha256(payload).hexdigest()
    with ZipFile(target, "w") as pack:
        pack.writestr(MANIFEST, encode(summary))
        pack.writestr(HISTORY, payload)


def test_archive_rebuild_never_uses_imported_compiler_output(tmp_path, monkeypatch):
    _, last = make_history(tmp_path / "legacy", monkeypatch, metadata=False)
    archive = tmp_path / "legacy.mccad"
    write_archive(Read(project=PROJECT), archive)
    tampered = tmp_path / "tampered.mccad"
    rewrite(archive, tampered, lambda record: record["plan"].update(order=["bogus"]), False)
    corrupt = tmp_path / "corrupt.mccad"
    rewrite(archive, corrupt, lambda record: record.update(model_sha256="0" * 64), True)
    stale = tmp_path / "stale-compiler.mccad"
    rewrite(archive, stale, lambda record: record["plan"].update(order=["bogus"]), True)
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "recipient"))
    with pytest.raises(ValueError, match="PROJECT_REVISION_DIGEST"):
        restore_file(tampered)
    with pytest.raises(Missing):
        read(Read(project=PROJECT))
    with pytest.raises(ValueError, match="PROJECT_REBUILD"):
        restore_file(corrupt)
    with pytest.raises(Missing):
        read(Read(project=PROJECT))
    restored = restore_file(stale)
    assert restored["head"] == last["revision"] and restored["source_head"] != last["revision"]
    assert read(Read(project=PROJECT)) == last


def test_project_bundle_http_stays_in_authorized_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_PROJECTS", '{"author":"alpha","recipient":"beta"}')
    ctx = PROJECT_ROOT.set(tmp_path / "projects" / "author")
    try:
        original = commit(Write(project=PROJECT, key="source", source=fixture()))
    finally:
        PROJECT_ROOT.reset(ctx)

    async def flow():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as http:
            author = {"authorization": "Bearer alpha"}
            recipient = {"authorization": "Bearer beta"}
            req = {"project": PROJECT}
            package = (
                (await http.post("/v2/projects/bundle", headers=author, json=req))
                .raise_for_status()
                .json()
            )
            assert (
                await http.post("/v2/projects/open", headers=recipient, json=req)
            ).status_code == 404
            options = {"handle": package["handle"], "name": package["name"]}
            assert (
                await http.post("/v2/artifact", headers=recipient, json=options)
            ).status_code == 404
            path = Path(tmp_path / "projects" / "author" / "v2" / package["run"] / package["name"])
            payload = path.read_bytes()
            checksum = hashlib.sha256(payload).hexdigest()
            assert checksum == package["sha256"][package["name"]]
            source = {"sha256": checksum, "size": len(payload)}
            assert (
                await http.post("/v2/projects/import", headers=recipient, json=source)
            ).status_code == 404
            uploaded = await http.put(
                f"/v2/uploads/mccad/{checksum}", headers=recipient, content=payload
            )
            assert uploaded.raise_for_status().json()["complete"]
            restored = (
                (await http.post("/v2/projects/import", headers=recipient, json=source))
                .raise_for_status()
                .json()
            )
            assert restored["head"] == original["revision"]
            recipient_list = (
                (await http.post("/v2/projects/list", headers=recipient, json={}))
                .raise_for_status()
                .json()
            )
            assert [item["project"] for item in recipient_list["projects"]] == [PROJECT]

    asyncio.run(flow())
