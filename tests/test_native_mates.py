import asyncio
import json

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.native_mates import PROJECT, drive, fixture, run
from mccad.http import app
from mccad.native_assembly import solve
from mccad.project_archive import restore_file, write_archive
from mccad.revisions import Read, Write, commit, read
from tests.test_desktop_chat import run_chat


def test_place_nested_frame_in_parent_coordinates(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    source = fixture()
    source["graph"].pop("mates")
    saved = commit(Write(project=PROJECT, key="unconstrained", source=source))
    request = {"project": PROJECT, "base": saved["revision"], "key": "translate-frame"}
    operation = {"op": "assembly.frame.place", "id": "pod", "origin_mm": [20, -6, 1]}
    poses = solve(Write(**request, operations=[operation]))
    assert poses["world_poses"]["head"]["origin"] == pytest.approx([8, 20, 2])
    changed = commit(Write(**request, operations=[operation]))
    assert changed["source"]["graph"]["frames"]["pod"]["parent"] == "carrier"
    bad = solve(
        Write(
            project=PROJECT,
            base=changed["revision"],
            key="missing",
            operations=[operation | {"id": "missing"}],
        )
    )
    assert bad["code"] == "FRAME_UNKNOWN"
    assert read(Read(project=PROJECT))["revision"] == changed["revision"]


def test_mate_preview_fit_and_nested_step_roundtrip(tmp_path, monkeypatch):
    trace = asyncio.run(run(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    assert trace["placement"]["kinematics"]["degrees_of_freedom"] == 2
    assert trace["placement"]["kinematics"]["anchors"] == ["base"]
    assert trace["contradictory"]["code"] == "MATE_CONTRADICTION"
    assert trace["limit"]["code"] == "JOINT_LIMIT"
    assert trace["clash"]["issues"][0]["volume_mm3"] == pytest.approx(217.199128)
    assert trace["chosen"]["can_commit"] and trace["other"]["can_commit"]
    assert trace["repaired_midway"]["can_commit"]
    fitted = trace["final"]["fit"]["pairs"]
    assert [item["distance_mm"] for item in fitted] == pytest.approx([31, 0.5])
    nodes = {row["name"]: row for row in trace["assembly"]["nodes"]}
    assert nodes["head"]["parent"] == "pod"
    assert nodes["pod"]["parent"] == "carrier"
    assert nodes["head"]["world_pose"]["origin"] == pytest.approx([12, 44, 11.5])
    assert "group-pod.step" in trace["final"]["sha256"]
    paths = tmp_path / "v2" / trace["final"]["run"]
    bodies = cq.importers.importStep(str(paths / "assembly.step")).solids().vals()
    assert len(bodies) == 4 and all(body.isValid() for body in bodies)
    head = next(body for body in bodies if body.Volume() == pytest.approx(96))
    assert head.Center().toTuple() == pytest.approx((12, 48, 13))

    revision = trace["final"]["revision"]
    turn = "7" * 32
    events = run_chat(
        {
            "action": "feature",
            "turn": turn,
            "context": {"project": PROJECT, "base": revision, "selection": "mate.sensor_slide"},
            "edit": drive("sensor_slide", axial=6),
            "label": "Sensor slide",
        }
    )
    option = next(event["option"] for event in events if event["event"] == "option")
    assert option["ready"] and read(Read(project=PROJECT))["revision"] == revision
    applied = run_chat({"action": "apply", "turn": turn, "option": option["id"]})
    assert any(event["event"] == "published" for event in applied)
    receipt = json.loads((tmp_path / "desktop" / "present.json").read_text())
    plan = json.loads((tmp_path / "v2" / receipt["run"] / "plan.json").read_text())
    assert plan["placements"]["head"]["origin"] == pytest.approx([12, 43, 11.5])

    archive = tmp_path / "native.mccad"
    index = write_archive(Read(project=PROJECT), archive)
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "other"))
    assert restore_file(archive)["head"] == index.head
    assert (
        read(Read(project=PROJECT))["source"]["graph"]["mates"]["sensor_slide"]["joint"]["axial"][
            "value"
        ]
        == 6
    )


def test_planar_concentric_and_invalid_mate_graphs(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    source = fixture()
    mates = source["graph"]["mates"]
    hinge = mates["guard_hinge"]
    hinge["joint"] = {"kind": "concentric", "angle": {"value": 90}, "axial": {"value": 2}}
    solved = solve(Write(project=PROJECT, key="concentric", source=source))
    assert solved["kinematics"]["degrees_of_freedom"] == 3
    assert solved["world_poses"]["arm"]["origin"] == pytest.approx([12, 15, 9])
    hinge["joint"] = {
        "kind": "planar",
        "x": {"value": 4},
        "y": {"value": 3},
        "angle": {"value": 90},
    }
    solved = solve(Write(project=PROJECT, key="planar", source=source))
    assert solved["kinematics"]["degrees_of_freedom"] == 4
    assert solved["world_poses"]["arm"]["origin"] == pytest.approx([16, 18, 7])
    mates["cycle"] = {
        "parent": {"occurrence": "head", "connector": "dock"},
        "child": {"occurrence": "base", "connector": "pivot"},
        "joint": {"kind": "fixed"},
    }
    assert solve(Write(project=PROJECT, key="cycle", source=source))["code"] == "MATE_CYCLE"
    del mates["cycle"]
    mates["extra_driver"] = hinge
    assert (
        solve(Write(project=PROJECT, key="double", source=source))["code"]
        == "MATE_MULTIPLE_DRIVERS"
    )


def test_exact_pair_fit_and_direct_move_protection_over_http(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "fixture-test")
    base = commit(Write(project=PROJECT, key="base", source=fixture()))["revision"]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://localhost",
            headers={"authorization": "Bearer fixture-test"},
        ) as client:
            actual = (
                (
                    await client.post(
                        "/v2/assembly/fit",
                        json={
                            "project": PROJECT,
                            "revision": base,
                            "pairs": [{"first": "arm", "second": "head", "minimum_mm": 0.6}],
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            assert actual["fit"]["pairs"][0]["distance_mm"] == pytest.approx(0.5)
            assert not actual["fit"]["pairs"][0]["passed"]
            assert "ASSEMBLY_CLEARANCE" in actual["warnings"]
            blocked = (
                (
                    await client.post(
                        "/v2/assembly/mates/solve",
                        json={
                            "project": PROJECT,
                            "key": "move-mated",
                            "base": base,
                            "operations": [
                                {"op": "occurrence.place", "id": "arm", "origin_mm": [4, 0, 0]}
                            ],
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            assert blocked["status"] == "invalid" and blocked["code"] == "MATED_OCCURRENCE"
            assert read(Read(project=PROJECT))["revision"] == base

    asyncio.run(exercise())
