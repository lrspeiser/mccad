"""Exercise the machine-independent outputs and the project-scoped chat tool."""

import asyncio
import csv
import hashlib
import zipfile
from xml.etree import ElementTree as ET

import cadquery as cq
import ezdxf
import pytest
from pydantic import ValidationError
from pypdf import PdfReader

from mccad import manufacture as make
from mccad.chat_tools import Context, profile
from mccad.codex_session import item_event
from mccad.formed_solid import flat_pattern, sheet_bend
from mccad.manufacture_geometry import generate
from mccad.packages import publish_files, save


@pytest.fixture
def assembly(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setattr("mccad.make_guide.saved_profile", lambda: pytest.fail("printer read"))
    monkeypatch.setattr(make, "worker", lambda name, root: generate(root))
    root = tmp_path / "v2" / "draft"
    root.mkdir(parents=True)
    plate = cq.Workplane("XY").box(40, 21, 3).edges("|Z").fillet(2).faces(">Z").workplane().hole(6)
    recess = cq.Workplane("XY").box(40, 20, 5).faces(">Z").workplane().hole(4, 2)
    folded = {
        "op": "sheet_bend",
        "first_flange": 21,
        "second_flange": 15,
        "thickness": 2,
        "inside_radius": 2,
        "k_factor": 0.4,
        "angle_deg": 90,
        "width": 24,
    }
    flats = flat_pattern(root / "flat-channel.dxf", "channel", folded)
    save(root, "flat-patterns.json", {"parts": [flats]})
    for key, obj in [("arm", plate), ("sample", recess), ("channel", sheet_bend(folded))]:
        for ext in ["step", "stl"]:
            cq.exporters.export(obj, str(root / f"part-{key}.{ext}"))
    members = {
        "left": {"part": "arm"},
        "right": {"part": "arm"},
        "coupon": {"part": "sample"},
        "fold": {"part": "channel"},
    }
    save(root, "plan.json", {"model": {"occurrences": members}})
    run = publish_files(root, {"project": "desk", "status": "preview", "revision": "a" * 64})["run"]

    def export(process, part="arm", **kw):
        choice = make.Choice(process=process, part="part:" + part if part else None, **kw)
        result = make.export_manufacturing_files(
            make.Export(project="desk", run=run, choice=choice)
        )
        folder = tmp_path / "desktop" / "manufacturing" / result["folder"]
        for f in result["files"]:
            assert f["sha256"] == hashlib.sha256((folder / f["filename"]).read_bytes()).hexdigest()
        return result, folder

    return export, run


def test_print_and_bom_without_any_printer(assembly):
    export, run = assembly
    res, files = export("print")
    assert res["run"] == run
    assert res["request_files"] == ["arm.step", "arm.stl"]
    with zipfile.ZipFile(files / "arm.3mf") as z:
        assert set(z.namelist()) == {"3D/3dmodel.model", "[Content_Types].xml", "_rels/.rels"}
        model = ET.fromstring(z.read("3D/3dmodel.model"))
        assert model.get("unit") == "millimeter"
        assert (
            len(model.findall(".//{*}triangle")) == ((files / "arm.stl").stat().st_size - 84) // 50
        )
    _, files = export("bom", None)
    assert [i["Quantity"] for i in csv.DictReader((files / "BOM.csv").open())] == ["2", "1", "1"]


@pytest.mark.parametrize("mode", ["mill", "lathe", "mold", "supplier"])
def test_quote_and_machine_drawings(assembly, mode):
    export, _ = assembly
    res, files = export(mode, material="Aluminum", tolerances="Verify with vendor")
    if mode == "lathe":
        assert res["request_files"] == ["arm.pdf", "arm.step"]
    if mode == "mill":
        assert res["request_files"] == ["arm.pdf"]
    assert (files / "arm.step").exists()
    text = " ".join(p.extract_text() for p in PdfReader(files / "arm.pdf").pages)
    assert "Aluminum" in text and "DIAMETER" in text
    if mode in {"mill", "lathe", "supplier"}:
        assert "FULL CIRCLES" in text
    if mode == "supplier":
        with zipfile.ZipFile(next(files.glob("*.zip"))) as z:
            assert {"BOM.csv", "arm.pdf", "arm.step", "arm.dxf", "review.json"} <= set(z.namelist())
        row = next(csv.DictReader((files / "BOM.csv").open()))
        assert (row["Part Name"], row["Part Number"], row["Quantity"]) == ("Arm", "arm", "2")
        assert float(row["Thickness"].split()[0]) == pytest.approx(3 / 25.4)


def test_flat_geometry_and_fail_closed_for_pockets(assembly):
    export, _ = assembly
    res, files = export("laser")
    assert res["thickness_mm"] == 3
    assert res["request_files"] == ["arm.dxf", "arm.svg"]
    assert ezdxf.readfile(files / "arm.dxf").units == ezdxf.units.MM
    svg = ET.parse(files / "arm.svg").getroot()
    assert svg.get("width") == "40mm"
    assert len(svg.findall(".//{*}circle")) == 1
    paths = svg.findall(".//{*}path")
    assert len(paths) == 1 and paths[0].get("d").endswith(" Z")
    assert paths[0].get("d").count(" A ") == 4
    for mode in ("laser", "waterjet", "sheet"):
        with pytest.raises(ValueError, match="through-cut"):
            export(mode, "sample")
    res, files = export("router", "sample")
    assert res["request_files"] == ["sample.step"]
    assert res["profile_issue"] and (files / "sample.step").exists()
    assert not list(files.glob("*.dxf"))
    assert export("waterjet")[0]["thickness_mm"] == 3


def test_sheet_separates_cut_and_bend(assembly):
    export, _ = assembly
    _, files = export("sheet", "channel")

    def layers(filename):
        return {e.dxf.layer for e in ezdxf.readfile(files / filename).modelspace()}

    assert layers("channel.dxf") == {"CUT"}
    assert layers("channel-bend-layout.dxf") == {"CUT", "BEND_UP"}
    assert "BEND_UP" in PdfReader(files / "channel.pdf").pages[1].extract_text()


def test_no_wrong_part_or_machine_code(assembly, tmp_path):
    export, run = assembly
    with pytest.raises(ValidationError):
        export("print", "../bad")
    with pytest.raises(ValidationError):
        export("gcode")
    with pytest.raises(ValueError, match="Pick one"):
        export("lathe", "unknown")
    with pytest.raises(ValueError, match="different project"):
        make.export_manufacturing_files(
            make.Export(project="other", run=run, choice=make.Choice(process="bom"))
        )
    (tmp_path / "v2" / run / "part-arm.step").write_bytes(b"modified")
    with pytest.raises(ValueError, match="changed"):
        export("supplier")


def test_agent_scope_and_receipt(assembly, tmp_path):
    _, run = assembly
    path = tmp_path / "turn"
    path.mkdir()
    save(path, "context.json", Context(project="desk", viewed_run=run).model_dump())
    assert "manufacturing_export" not in {t.name for t in asyncio.run(profile(path).list_tools())}
    save(path, "agent-mode.json", {"version": 1})
    server = profile(path)

    def call(name, **args):
        return asyncio.run(server.call_tool(name, args))[1]

    assert call("manufacturing_parts")["run"] == run
    assert {"read_make_parts", "save_make_guide"} <= {
        t.name for t in asyncio.run(server.list_tools())
    }
    plan = call("plan_manufacturing", process="print", occurrences=["left", "right"])
    assert plan["run"] == run and len(plan["parts"]) == 1
    assert sorted(plan["parts"][0]["copies"]) == ["left", "right"]
    assert not (tmp_path / "desktop" / "manufacturing").exists()
    for keys in ([], ["left", "left"], ["no-such-part"]):
        with pytest.raises(Exception, match="distinct CAD|exact modeled"):
            call("plan_manufacturing", process="print", occurrences=keys)
    events = []
    item_event(
        "item/completed",
        {
            "type": "mcpToolCall",
            "tool": "plan_manufacturing",
            "server": "mccad",
            "status": "completed",
            "id": "preview",
            "result": {"structuredContent": plan},
        },
        lambda name, **payload: events.append((name, payload)),
    )
    assert ("make_plan", {"plan": plan}) in events
    assert call("manufacturing_review", part="part:arm")["measurements"]["thickness_mm"] == 3
    rates = {
        "process": "laser",
        "setup_per_batch": 15.0,
        "stock_per_square_metre": 80.0,
        "cut_per_metre": 2.0,
        "start_per_contour": 0.25,
        "handling_per_piece": 0.1,
    }
    result = call("manufacturing_review", part="part:arm", cutting_rates=rates)
    assert "current" not in result
    measured = result["measurements"]
    assert measured["contours"] == 2
    assert measured["blank_area_mm2"] == pytest.approx(840)
    import math

    length = 2 * (40 + 21) - 16 + math.pi * (4 + 6)
    assert measured["cut_length_mm"] == pytest.approx(length)
    lots = result["cutting_scenario"]["lots"]
    assert [lot["pieces"] for lot in lots] == [2, 200, 200000]
    for lot in lots:
        expected = 15 + lot["pieces"] * (840 * 80 / 1e6 + length * 2 / 1000 + 0.5 + 0.1)
        assert lot["batch_usd"] == pytest.approx(expected, abs=0.01)
    with pytest.raises(Exception, match="No verified cut geometry"):
        call("manufacturing_review", part="part:sample", cutting_rates=rates)

    receipt = call("manufacturing_export", choice={"part": "part:arm", "process": "print"})
    assert receipt["run"] == run
    events = []
    item_event(
        "item/completed",
        {
            "type": "mcpToolCall",
            "tool": "manufacturing_export",
            "server": "mccad",
            "status": "completed",
            "id": "c",
            "result": {"structuredContent": receipt},
        },
        lambda event, **args: events.append((event, args)),
    )
    assert ("manufacturing_files", {"receipt": receipt}) in events


def test_equipment_and_centered_export(assembly, tmp_path):
    from mccad.workshop import (
        Equipment,
        Layout,
        Machine,
        center,
        inventory,
        prepare_make_layout,
        workshop_save,
    )

    _, run = assembly
    stock = inventory().machines[0]
    assert (stock.width, stock.depth) == (256, 256)
    custom = Machine(name="Small printer", id="office", process="print", width=180, depth=160)
    router = Machine(name="Wood", id="cnc", process="router", width=300, depth=500)
    saved = Equipment(machines=[stock, custom, router], selected=custom.id)
    workshop_save(saved)
    assert inventory() == saved
    with pytest.raises(ValueError):
        Equipment(machines=[stock, stock])
    req = Layout(
        project="desk", run=run, revision="a" * 64, machine=custom, occurrences=["left", "right"]
    )
    preview = prepare_make_layout(req)
    assert "receipt" not in preview
    assert preview["area"] == {"width": 180, "depth": 160, "exclude": []}
    assert not (tmp_path / "desktop" / "manufacturing").exists()
    points = [p for paths in preview["paths"].values() for line in paths for p in line]
    for values, target in zip(zip(*points, strict=True), [90, 80], strict=True):
        assert (max(values) + min(values)) / 2 == pytest.approx(target, abs=0.01)
    receipt = prepare_make_layout(req.model_copy(update={"export": True}))["receipt"]
    (entry,) = receipt["files"]
    path = tmp_path / "desktop" / "manufacturing" / receipt["folder"] / entry["filename"]
    assert (
        path.suffix == ".3mf" and hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    )
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read("3D/3dmodel.model"))
        items = doc.findall("{*}build/{*}item")
        assert len(items) == 2 and items[0].get("transform") != items[1].get("transform")
    for updates in ({"revision": "b" * 64}, {"machine": router}, {"occurrences": ["missing"]}):
        with pytest.raises(ValueError):
            prepare_make_layout(req.model_copy(update=updates))
    with pytest.raises(ValueError):
        center({"too_large": [181, 200, 1]}, 180, 160)
    with pytest.raises(ValueError):
        center({"corner": [175, 175, 6]}, 180, 180, [[0, 0], [20, 0], [20, 20], [0, 20]])


def test_reviewable_equipment_without_cad(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    path = tmp_path / "turn"
    path.mkdir()
    save(path, "context.json", Context(project="desk").model_dump())
    save(path, "agent-mode.json", {"version": 1})
    server = profile(path)
    assert "save_material_review" not in {t.name for t in asyncio.run(server.list_tools())}
    result = asyncio.run(
        server.call_tool(
            "propose_equipment",
            {
                "machines": [
                    {"name": "Prototype mill", "process": "mill"},
                    {"name": "My printer", "process": "print", "depth": 220},
                ]
            },
        )
    )[1]
    assert result["machines"][1]["width"] is None
    assert not (tmp_path / "desktop" / "equipment.json").exists()
    for bad in [
        [],
        [{"name": "a", "process": "unsupported"}],
        [{"name": "b", "process": "print", "width": -1}],
    ]:
        with pytest.raises(Exception, match="validation error"):
            asyncio.run(server.call_tool("propose_equipment", {"machines": bad}))


def test_material_review_pinned_to_exact_bom(assembly, tmp_path):
    from mccad.design_workflow import store

    _, run = assembly
    ctx = Context(project="desk", viewed_run=run)
    path = tmp_path / "turn"
    path.mkdir()
    save(path, "context.json", ctx.model_dump())
    save(path, "agent-mode.json", {"version": 1})
    server = profile(path)

    def call(name, **args):
        return asyncio.run(server.call_tool(name, args))[1]

    data = call("manufacturing_parts")
    key = data["material_key"]
    ids = [row["id"] for row in data["items"] if row["id"].startswith("part:")]
    first = {
        "items": ids[:1],
        "job": "Locate",
        "material": "Polymer",
        "needs": [{"property": "fit", "reason": "Index the post"}],
        "route": "print",
        "print_use": "candidate",
        "check": "Measure post diameter",
    }
    rest = first | {"items": ids[1:], "route": "machine", "print_use": "fit_only"}
    for groups in [
        [first],
        [first, first, rest],
        [first, rest | {"items": ["part:other"]}],
        [first, rest | {"route": "print"}],
    ]:
        with pytest.raises(Exception, match="exactly once|candidate"):
            call("save_material_review", material_key=key, groups=groups)
    report = call("save_material_review", material_key=key, groups=[first, rest])
    assert report == {"run": run, "count": len(ids)}
    assert call("manufacturing_parts")["materials"] == [first, rest]
    assert call("manufacturing_parts")["items"] == data["items"]
    with store(make.target(ctx), write=True) as state:
        state["brief_version"] += 1
    assert call("manufacturing_parts")["materials"] is None
    with pytest.raises(Exception, match="changed"):
        call("save_material_review", material_key=key, groups=[first, rest])
