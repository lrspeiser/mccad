"""Regressions for multi-pose studies, draft publications and assembly scale."""

import asyncio
import csv
import hashlib
import io
import json
import zipfile

import pytest

from mccad.brief_checks import Fixture, Span
from mccad.cad_preflight import inspect_graph
from mccad.chat_progress import Activity
from mccad.chat_tools import Context, profile
from mccad.dimensions_input import millimeters
from mccad.make_guide import Operation, Section, expand, sizing, validate
from mccad.packages import save, verified_manifest
from mccad.revisions import Custom, compile_model, model_schema
from mccad.travel import Motion


def graph(n):
    keys = [f"part{i}" for i in range(n)]
    return {
        "version": "model.v1",
        "unit": "mm",
        "features": {
            k: {"op": "box", "origin": [0, 0, 0], "size": [3, 2, 1 + i]} for i, k in enumerate(keys)
        },
        "parts": {k: {"body": k, "density_kg_m3": 2700} for k in keys},
        "occurrences": {k: {"part": k, "origin": [5 * i, 0, 0]} for i, k in enumerate(keys)},
    }


def test_dimensions_and_criteria():
    from mccad.brief_worker import measure

    for height in ("3 ft. 11⅝ in.", "47 5/8 in", "47⅝″", "47.625 in"):
        assert millimeters(height) == pytest.approx(1209.675)
    assert millimeters("47⅝ in") - millimeters("31⅞ in") == pytest.approx(400.05)
    with pytest.raises(ValueError):
        millimeters("31 7/0 in")
    cap = Span(kind="span", label="Envelope", maximum=1066.8, datum="wheel", pose="start", axis="z")
    props = {
        "study_pose": "start",
        "bounds_mm": {"body": [0, 0, 20, 1, 1, 981], "room": [0, 0, 0, 100, 100, 3000]},
        "reference_roles": {"room": "surroundings"},
    }

    def status(c):
        return measure(None, c, props, {}, {})["status"]

    assert status(cap) == "unverified"
    props["bounds_mm"]["wheel"] = [0, 0, 0, 1, 1, 22]
    for z, decision in [(981, "passed"), (1066.8, "passed"), (1067, "failed")]:
        props["bounds_mm"]["body"][5] = z
        assert status(cap) == decision
    props["study_pose"] = "raised"
    assert status(cap) == status(cap.model_copy(update={"pose": None})) == "unverified"
    f = Fixture(
        kind="fixture",
        axis="z",
        side="max",
        occurrence="room",
        label="tip",
        nominal="47⅝ in",
        source="manual p.24",
    )
    props["bounds_mm"]["room"][5] = 1208.786
    assert status(f) == "failed"
    props["bounds_mm"]["room"][5] = 1209.675147
    assert status(f) == "passed"


def test_larger_preflight_and_rotation():
    g = graph(80)
    g["occurrences"]["part2"]["axis_angle"] = {"axis": [0, 1, 0], "degrees": 35}
    g["occurrences"]["part5"]["role"] = "tooling"
    s = Custom(kind="custom.v1", graph=g)
    assert "rotation" in s.graph["occurrences"]["part2"]
    plan = compile_model(s.graph)
    assert len(plan["model"]["parts"]) == 80 and len(plan["placements"]) == 80
    assert plan["model"]["occurrences"]["part5"]["role"] == "tooling"
    info = inspect_graph(s.graph)
    assert not info["issues"]
    for key, value in info["limits"].items():
        assert model_schema()["properties"][key]["maxProperties"] == value
    g["frames"] = {"a": {}, "b": {}}
    g["occurrences"]["part1"]["frame"] = "missing"
    assert len(inspect_graph(g)["issues"]) == 3


def test_swept_bounds_and_bearing():
    import cadquery as cq

    from mccad.travel_check import check_pairs

    block = cq.Solid.makeBox
    objects = {
        "rod": cq.Solid.makeCylinder(2, 20),
        "flange": block(1, 1, 1, (0, 0, 20)),
        "arm": block(6, 1, 1, (2, 0, 12)),
        "far": block(5, 5, 5, (99, 99, 99)),
    }
    job = {
        "moving": ["rod", "arm"],
        "joint": {"kind": "hinge", "axis": [0, 0, 1], "pivot_mm": [0, 0, 0], "travel_deg": 90},
    }

    def check():
        return check_pairs(objects, job["moving"], Motion.model_validate(job))

    assert check()["status"] == "blocked"
    job["contacts"] = [{"first": "rod", "second": "flange", "normal": "z"}]
    good = check()
    assert good["status"] == "clear" and good["culled"] >= 2
    objects["obstacle"] = block(2, 2, 2, (4, 4, 11.5))
    assert check()["witness"]["pair"] == ["arm", "obstacle"]
    objects.pop("obstacle")
    objects["flange"] = block(1, 1, 1, (0, 0, 19))
    assert check()["witness"]["overlap_mm3"] > 0
    motion = Motion.model_validate(
        {
            "frame": "stage",
            "secondary_frame": "nested",
            "extra_travel_mm": 50,
            "joint": {"kind": "slide", "axis": [0, 0, 1], "travel_mm": 50},
        }
    )
    spheres = {
        "a": block(1, 1, 1),
        "b": block(1, 1, 1, (5, 0, 0)),
        "stop": block(1, 1, 1, (5, 0, 100)),
    }
    report = check_pairs(spheres, ["a", "b"], motion, secondary=["b"])
    assert report["status"] == "blocked" and report["witness"]["pair"] == ["b", "stop"]
    lo, hi = report["witness"]["pair_first_gap_loss"]
    assert lo <= 49.25 < hi <= 49.255 and report["witness"]["at"] == 50
    assert report["query_count"] <= report["budget"]


def test_compact_guide_batches_cover_every_piece_once():
    g = graph(247)
    rows = [{"id": k, "method": "review", "occurrences": [k]} for k in g["occurrences"]]
    size = sizing(g, rows)
    assert size["proposed_pages"] <= 100
    section = Section(
        operations=[
            Operation(title="Fit", action="Align", check="Seated", batches=[batch["id"]])
            for batch in size["batches"]
        ]
    )
    guide = expand(section, rows, size)
    validate(guide, rows)
    assert sum(len(s.add_occurrences) for s in guide.steps) == 247
    guide.steps.append(guide.steps[0])
    with pytest.raises(ValueError, match="Duplicate additions"):
        validate(guide, rows)


def test_recovery_requires_published_result():
    a = Activity()

    def event(name, **extra):
        a.add(dict(event=name, time="2026-12-20T00:15:55", tool="share_design_finding", **extra))

    event("request")
    event("tool_start", call_id="a")
    event("tool_finish", call_id="a", outcome="failed", reason="Bad sketch")
    event("tool_start", call_id="b")
    event("tool_finish", call_id="b", outcome="completed")
    assert a.steps[1]["retry_of"] == 1 and "recovered_by" not in a.steps[0]
    event("result_published", call_id="b")
    assert a.steps[0]["recovered_by"] == 2


def test_pinned_preview_download_and_exclusions(tmp_path, monkeypatch):
    from mccad.project_chat import conversation_folder
    from mccad.review_export import (
        ChatArtifact,
        Export,
        project_chat_artifact,
        project_review_export,
    )

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    folder = tmp_path / "turn"
    folder.mkdir()
    save(folder, "context.json", Context(project="receipt").model_dump())
    save(folder, "brief-scope.json", {})
    server = profile(folder)

    def call(name, **kwargs):
        return asyncio.run(server.call_tool(name, kwargs))[1]

    g = graph(3)
    g["occurrences"]["part1"]["role"] = "payload"
    g["occurrences"]["part2"]["role"] = "surroundings"
    assert call("feature_plan", request={"graph": g})["status"] == "compiled"
    c = {"checks": [{"kind": "span", "label": "Height", "axis": "z", "maximum": 1}]}
    call("set_brief_checks", contract=c)
    call("set_brief_checks", contract=c, supersede_reason="Check units")
    assert len(list(folder.glob("criteria-change-*.json"))) == 1
    result = call("iteration_preview", request={"graph": g}, phase="placement", label="Audit")
    assert result["scope"]["pieces"] == 1 and result["scope"]["types"] == 1
    key = {"project": "receipt", "run": result["id"]}
    with pytest.raises(ValueError):
        project_chat_artifact(ChatArtifact(**key, name="bom.csv"))
    directory = conversation_folder() / "receipt"
    directory.mkdir(parents=True, exist_ok=True)
    save(
        directory,
        "main.json",
        {
            "project": "receipt",
            "messages": [{"role": "assistant", "text": "Selected", "iteration": result}],
        },
    )
    original = project_chat_artifact(ChatArtifact(**key, name="assembly.step"))
    out = project_review_export(Export(**key))
    root, *_ = verified_manifest(out["handle"])
    with zipfile.ZipFile(root / "review.zip") as z:
        assert hashlib.sha256(z.read("assembly.step")).hexdigest() == original["sha256"]
        assert json.loads(z.read("properties.json"))["mass_g"] == pytest.approx(0.0162)
        assert len(list(csv.DictReader(io.StringIO(z.read("bom.csv").decode())))) == 1
        assert json.loads(z.read("brief-checks.json"))["checks"][-1]["status"] == "passed"


def test_linear_guides_and_witness(tmp_path):
    import cadquery as cq

    from mccad.motion_section import section
    from mccad.travel_check import check_pairs

    rail = cq.Solid.makeCylinder(8, 100)
    sleeve = (
        cq.Solid.makeCylinder(12, 10).cut(cq.Solid.makeCylinder(8.02, 10)).translate((0, 0, 20))
    )
    objects = {"sleeve": sleeve, "rail": rail}
    job = {
        "moving": ["sleeve"],
        "joint": {"kind": "slide", "axis": [0, 0, 1], "travel_mm": 60},
        "contacts": [
            {
                "first": "sleeve",
                "second": "rail",
                "normal": "linear_bearing",
                "min_gap_mm": 0.019,
                "max_gap_mm": 0.021,
            }
        ],
    }
    motion = Motion.model_validate(job)
    report = check_pairs(objects, ["sleeve"], motion)
    assert report["status"] == "clear" and len(report["mates"]) == 1
    assert (
        check_pairs(dict(objects, sleeve=sleeve.translate((0.021, 0, 0))), ["sleeve"], motion)[
            "status"
        ]
        == "blocked"
    )
    assert (
        check_pairs(dict(objects, sleeve=sleeve.translate((0, 0, 15))), ["sleeve"], motion)[
            "status"
        ]
        == "blocked"
    )
    a = cq.Solid.makeBox(2, 2, 2)
    section(tmp_path, ["one", "two"], [a, a.translate((1, 0, 1))], 1, "mm", 2, [0, 0, 1])
    assert "2.00 mm³ overlap" in (tmp_path / "witness.svg").read_text()


def test_large_subsystem_edit_preserves_another_parts_bore_and_bom(tmp_path, monkeypatch):
    from copy import deepcopy

    from mccad.assembly_choice import AssemblyChoice, compose
    from mccad.design_copy import DesignPin, load_design, stage_design
    from mccad.project_parts import stored_result

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    g = graph(70)
    g["features"]["bore"] = {"op": "cylinder", "origin": [1.5, 1, -1], "radius": 0.5, "height": 3}
    g["features"]["drilled"] = {"op": "cut", "stock": "part0", "tool": "bore"}
    g["parts"]["part0"]["body"] = "drilled"

    def pin(seed):
        opt = seed["option"]
        assert opt["ready"]
        return DesignPin(
            project=seed["project"], branch="main", run=opt["id"], revision=opt["revision"]
        )

    def stage(name, model, parent=None):
        key = pin(asyncio.run(stage_design(name, {"kind": "custom.v1", "graph": model}, {})))
        entry = {"project": key.project, "title": name}
        if parent:
            entry["designLink"] = parent.model_dump() | {"kind": "subsystem"}
        root = tmp_path / "desktop" / "conversations" / key.project
        root.mkdir(parents=True)
        save(root, "main.json", entry)
        return key

    main = stage("Assembly", g)
    variant = deepcopy(g)
    variant["features"]["part69"]["size"][2] = 12
    variant_pin = stage("End assembly", variant, main)
    result = asyncio.run(
        compose(AssemblyChoice(**main.model_dump(), title="Selected", selections=[variant_pin]))
    )
    assert result["status"] == "checked", result
    assert "static fit only" in result["summary"]
    final = pin(result["seed"])
    current = load_design(final)[0]["graph"]
    assert current["features"]["part69"]["size"][2] == 12
    assert current["features"]["drilled"] == g["features"]["drilled"]
    assert current["parts"] == load_design(main)[0]["graph"]["parts"]

    def records(key):
        root, manifest = stored_result(key.run)
        with (root / "bom.csv").open() as file:
            rows = {row["occurrence"]: row for row in csv.DictReader(file)}
        assert len(rows) == manifest["solids"] == 70
        plan = json.loads((root / "plan.json").read_text())
        return rows["part0"], plan["fingerprints"]["feature.drilled"]

    assert records(main) == records(final)
