"""Analytic fixtures for the checks, independent of any benchmark assets."""

import asyncio
import hashlib

import cadquery as cq
import pytest

from mccad.assembly_inspection import inspect_solids
from mccad.assembly_verifier import verify


def bearing():
    return cq.Workplane("XY").circle(10).circle(5).extrude(10).val()


def test_detect_shift_correct_and_recheck():
    ring = bearing()
    pin = cq.Solid.makeCylinder(5, 15, (0.4, 0, 0))
    before = verify({"ring": ring, "pin": pin})
    assert before["summary"]["positive_volume_pairs"] == 1
    a, b, delta, votes = before["axis_offsets"][0]
    assert (a, b, votes) == ("ring", "pin", 1)
    assert delta == pytest.approx([0.4, 0, 0])
    after = verify({"ring": ring.translate(tuple(delta)), "pin": pin})
    assert after["summary"]["status"] == "screened"
    assert after["seats"] == [["ring", "pin", 10, 0]]
    assert not after["interference"] and not after["axis_offsets"]
    assert ring.Center().x == pytest.approx(0)


def test_distinguish_ambiguity_from_interference():
    # Identical axial end profiles and two seated races cannot locate the intended side.
    outer = cq.Workplane("XY").circle(18).circle(10).extrude(10).val()
    check = verify({"ring": bearing(), "pin": cq.Solid.makeCylinder(5, 15), "housing": outer})
    assert check["summary"]["check_side_or_phase_not_resolved_by_concentric_fit"] == ["ring"]
    assert not check["interference"]
    asymmetric = (
        cq.Workplane("XY")
        .circle(10)
        .circle(5)
        .extrude(10)
        .faces(">Z")
        .workplane()
        .cboreHole(10, 14, 2)
        .val()
    )
    profile = verify({"ring": asymmetric})["direction_checks"][0]
    assert profile["diameters"] == [[10, 20], [14, 20]]


def test_uncertain_intersections_preserve_other_evidence(monkeypatch):
    from mccad import solids

    original = solids.collisions

    def fail_first(pair):
        if "a" in pair:
            raise ValueError("unresolved")
        return original(pair)

    monkeypatch.setattr(solids, "collisions", fail_first)
    block = cq.Solid.makeBox(10, 10, 10)
    shapes = {"a": block, "b": block.translate((8, 0, 0)), "c": block.translate((16, 0, 0))}
    result = verify(shapes)
    assert result["summary"]["status"] == "incomplete"
    assert result["unresolved"] == [["a", "b", "intersection"]]
    assert result["interference"] == [["b", "c", 200]]
    assert verify(shapes, max_pairs=1)["summary"]["unmeasured_pairs"] == 1


def test_distinct_contact_groups_and_ambiguous_names():
    block = cq.Solid.makeBox(10, 10, 10)
    far = block.translate((14, 0, 0))
    props = {"occurrences": {"rail": {"center_mm": [5, 5, 5]}, "cap": {"center_mm": [19, 5, 5]}}}
    row = inspect_solids([far, block], props)
    assert row["summary"]["labels"] == "occurrence"
    assert row["summary"]["contact_groups"] == 2
    assert row["summary"]["status"] == "review"
    props["occurrences"]["cap"]["center_mm"] = [5, 5, 5]
    assert inspect_solids([block, far], props)["summary"]["labels"] == "STEP solid"


def test_signed_check_mcp_is_read_only_and_tamper_evident(tmp_path, monkeypatch):
    from mccad.mcp import server
    from mccad.packages import publish_files

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    root = tmp_path / "v2" / "staging"
    root.mkdir(parents=True)
    pin = cq.Solid.makeCylinder(5, 15, (0.4, 0, 0))
    cq.exporters.export(cq.Compound.makeCompound([bearing(), pin]), str(root / "assembly.step"))
    digest = hashlib.sha256((root / "assembly.step").read_bytes()).hexdigest()
    published = publish_files(root, {"status": "preview"})

    async def inspect():
        data = await server.call_tool(
            "assembly_verify", {"request": {"handle": published["handle"]}}
        )
        return data[1]["assembly_check"]

    result = asyncio.run(inspect())
    assert result["step_sha256"] == digest and result["positive_volume_pairs"] == 1
    step = tmp_path / "v2" / published["run"] / "assembly.step"
    assert hashlib.sha256(step.read_bytes()).hexdigest() == digest
    step.write_bytes(b"changed")
    with pytest.raises(Exception, match="modified|mismatch|changed|invalid|verification"):
        asyncio.run(inspect())
