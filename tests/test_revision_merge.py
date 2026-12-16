import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.branch_merge import run
from examples.project_transfer import PROJECT, fixture, intent, width
from mccad.change import Accept, accept, preview, preview_merge
from mccad.http import app
from mccad.project_archive import ArchiveIndex, restore_file, write_archive
from mccad.project_history import RevisionList, history
from mccad.revision_graph import BranchList, CreateBranch, branches, create_branch
from mccad.revisions import Merge, Read, Restore, StaleHead, Write, commit, read
from tests.test_desktop_chat import run_chat


def start(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    return commit(Write(project=PROJECT, key="initial", source=fixture(), metadata=intent()))


def fork(name, revision):
    return create_branch(CreateBranch(project=PROJECT, name=name, revision=revision))


def edit(key, branch, base, amount):
    return commit(
        Write(project=PROJECT, key=key, branch=branch, base=base, operations=[width(amount)])
    )


def approval(candidate):
    return Accept(project=PROJECT, preview=candidate["handle"], revision=candidate["revision"])


def test_offline_branch_merge_rejects_overlap_and_reopens(tmp_path):
    trace = asyncio.run(run(tmp_path))
    assert trace["conflict"]["code"] == "MERGE_FIELDS_CONFLICT"
    assert trace["clash"]["issues"] == [
        {
            "code": "SOLID_INTERFERENCE",
            "occurrences": ["front", "rear"],
            "volume_mm3": pytest.approx(576),
        }
    ]
    assert trace["final"]["revision"] == trace["accepted"]["revision"] == trace["handoff"]["head"]
    assert trace["handoff"]["revision_count"] == 5
    step = tmp_path / "author" / "v2" / trace["final"]["run"] / "assembly.step"
    solids = sorted(cq.importers.importStep(str(step)).solids().vals(), key=lambda s: s.Center().x)
    assert len(solids) == 2 and all(solid.isValid() for solid in solids)
    assert solids[1].BoundingBox().xmin - solids[0].BoundingBox().xmax == pytest.approx(8)
    with ZipFile(tmp_path / "merged-fixture.mccad") as package:
        assert (
            ArchiveIndex.model_validate_json(package.read("project.json")).format
            == "mccad.project.v2"
        )


def test_explicit_resolution_pins_both_heads_and_restore_keeps_history(tmp_path, monkeypatch):
    initial = start(tmp_path, monkeypatch)
    root = initial["revision"]
    fork("supplier", root)
    left = edit("ours", "main", root, 54)
    right = edit("theirs", "supplier", root, 56)
    packet = {
        "project": PROJECT,
        "branch": "main",
        "key": "combined",
        "base": left["revision"],
        "source_branch": "supplier",
        "source_head": right["revision"],
    }
    conflict = preview_merge(Merge.model_validate(packet))
    assert conflict["common_base"] == root
    location = conflict["conflicts"][0]
    assert location["path"] == "/source/graph/features/outline/size/0"
    assert [location[side]["value"] for side in ("base", "target", "source")] == [48, 54, 56]
    resolutions = {location["path"]: "source"}
    signed = preview_merge(Merge.model_validate(packet | {"resolutions": resolutions}))
    assert signed["can_commit"]
    moved = edit("supplier-later", "supplier", right["revision"], 58)
    monkeypatch.setenv("MCCAD_TOKEN", "merge-test")

    async def apply_stale():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://localhost",
            headers={"authorization": "Bearer merge-test"},
        ) as http:
            response = await http.post("/v2/changes/commit", json=approval(signed).model_dump())
            assert response.status_code == 409
            details = response.json()["conflict"]
            assert details["branch"] == "supplier" and details["actual"] == moved["revision"]

    asyncio.run(apply_stale())
    assert read(Read(project=PROJECT))["revision"] == left["revision"]
    reviewed = preview_merge(
        Merge.model_validate(
            packet
            | {
                "source_head": moved["revision"],
                "resolutions": resolutions,
            }
        )
    )
    merged = accept(approval(reviewed))
    assert accept(approval(reviewed)) == merged
    assert merged["merge_parent"] == moved["revision"]
    assert merged["source"]["graph"]["features"]["outline"]["size"][0] == 58
    restored = preview(Restore(project=PROJECT, key="undo", base=merged["revision"], revision=root))
    assert restored["restored_from"] == root
    undone = accept(approval(restored))
    assert undone["parent"] == merged["revision"] and undone["source"] == initial["source"]
    assert undone["metadata"] == initial["metadata"]
    listed = history(RevisionList(project=PROJECT, limit=2))
    assert [row["revision"] for row in listed["history"]] == [
        undone["revision"],
        merged["revision"],
    ]
    next_page = history(
        RevisionList(project=PROJECT, revision=listed["revision"], before=listed["next_before"])
    )
    assert [row["revision"] for row in next_page["history"]] == [left["revision"], root]


def test_parallel_branch_cas_deduplicates_identical_content(tmp_path, monkeypatch):
    base = start(tmp_path, monkeypatch)["revision"]
    fork("first", base)
    fork("second", base)

    def writer(branch):
        return edit(f"initial-{branch}", branch, base, 54)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.map(writer, ["first", "second"])
    assert left["revision"] == right["revision"]
    assert writer("second") == right
    assert fork("second", base)["revision"] == right["revision"]
    listing = branches(BranchList(project=PROJECT))["branches"]
    assert {row["branch"]: row["revision"] for row in listing} == {
        "main": base,
        "first": left["revision"],
        "second": right["revision"],
    }

    def contender(amount):
        try:
            return edit(f"race-{amount}", "first", left["revision"], amount)
        except StaleHead as exc:
            assert exc.details["branch"] == "first"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(contender, [55, 56]))
    assert sum(item is not None for item in results) == 1
    assert read(Read(project=PROJECT))["revision"] == base
    assert read(Read(project=PROJECT, branch="second"))["revision"] == right["revision"]


def test_desktop_edit_uses_attached_branch_and_portable_v1_is_stable(tmp_path, monkeypatch):
    initial = start(tmp_path, monkeypatch)
    root = initial["revision"]
    fork("fixture-option", root)
    turn = "8" * 32
    events = run_chat(
        {
            "action": "dimension",
            "turn": turn,
            "context": {
                "project": PROJECT,
                "branch": "fixture-option",
                "base": root,
                "selection": "outline",
            },
            "edit": width(55),
        }
    )
    option = next(event["option"] for event in events if event["event"] == "option")
    assert (
        option["ready"] and read(Read(project=PROJECT, branch="fixture-option"))["revision"] == root
    )
    approved = run_chat({"action": "apply", "turn": turn, "option": option["id"]})
    assert any(event["event"] == "published" for event in approved)
    assert read(Read(project=PROJECT, branch="fixture-option"))["revision"] == option["revision"]
    assert read(Read(project=PROJECT))["revision"] == root
    archive = Path(tmp_path / "linear.mccad")
    assert (
        write_archive(Read(project=PROJECT, branch="fixture-option"), archive).format
        == "mccad.project.v1"
    )
    receipt = restore_file(archive, project="separate-copy")
    assert receipt["revision_count"] == 2


def test_same_machined_hole_conflicts_even_across_distinct_fields(tmp_path, monkeypatch):
    root = start(tmp_path, monkeypatch)["revision"]
    fork("supplier", root)

    def change(branch, name, value):
        return commit(
            Write(
                project=PROJECT,
                key=branch,
                branch=branch,
                base=root,
                operations=[
                    {
                        "op": "sketch.dimension",
                        "id": "pilot",
                        "dimension": name,
                        "value": {"value": value, "unit": "mm"},
                    }
                ],
            )
        )["revision"]

    first = change("main", "x", 14)
    second = change("supplier", "radius", 4)
    packet = {
        "project": PROJECT,
        "key": "resolve",
        "base": first,
        "source_branch": "supplier",
        "source_head": second,
    }
    conflict = preview_merge(Merge.model_validate(packet))
    key = "/source/graph/features/pilot"
    assert [c["path"] for c in conflict["conflicts"]] == [key]
    trial = preview_merge(Merge.model_validate(packet | {"resolutions": {key: "source"}}))
    assert trial["can_commit"]
    accept(approval(trial))
    pilot = read(Read(project=PROJECT))["source"]["graph"]["features"]["pilot"]
    assert pilot["origin"][0] == 12 and pilot["radius"] == 4
