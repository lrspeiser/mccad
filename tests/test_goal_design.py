import asyncio
from uuid import uuid4

import cadquery as cq
import pytest
from PIL import Image

from mccad.chat_tools import Context, profile
from mccad.design_guard import compare_view, screen
from mccad.goal_design import DesignGoals, Objective
from mccad.goal_review import AccessTest, evidence, render_review, tool_clearance


def part(depth):
    v = cq.Vector
    stock = cq.Workplane("XY").box(70, 50, 50).val()
    main = cq.Solid.makeCylinder(10, 90, v(-45, 0, 0), v(1, 0, 0))
    tool = cq.Solid.makeCylinder(3, depth + 1, v(12, 0, 26), v(0, 0, -1))
    return stock.cut(main).cut(tool)


@pytest.mark.parametrize(
    ("depth", "wall", "kind"),
    [(12, 3, None), (14.4, 0.6, "thin_partition"), (22, 0, "open_into_bore")],
)
def test_section_screen(tmp_path, depth, wall, kind):
    p = tmp_path / "part.step"
    part(depth).rotate((0, 0, 0), (1, 2, 5), 73).exportStep(str(p))
    r = screen(cq.importers.importStep(str(p)).val())
    assert len(r["sections"]) == 1
    assert r["sections"][0]["center_material_mm"] == pytest.approx(wall, abs=0.001)
    assert [x["kind"] for x in r["issues"]] == ([kind] if kind else [])


def test_access(tmp_path):
    shape = part(12)
    for dia, expected in [(5.5, "clear"), (7, "blocked")]:
        test = AccessTest(
            start_mm=[12, 0, 32], direction=[0, 0, -1], length_mm=17, tool_diameter_mm=dia
        )
        assert tool_clearance(shape.Solids(), test)["status"] == expected
    report = render_review(part(23), tmp_path, "a" * 32)
    assert report["flags"][0]["kind"] == "open_into_bore"
    assert (tmp_path / ("review-" + "a" * 32 + ".png")).exists()


def test_visual_alignment():
    from PIL import ImageDraw

    board = Image.new("RGB", (2160, 720), "white")
    ImageDraw.Draw(board).rectangle((20, 40, 319, 339), fill="black")
    sheet = Image.new("RGB", (600, 600), "white")
    ImageDraw.Draw(sheet).rectangle((100, 100, 499, 499), outline="black", width=3)
    # Include a margin so the silhouette boundary lies inside the standardized crop on one axis.
    ImageDraw.Draw(board).ellipse((170, 140, 220, 190), fill="white")
    _, r = compare_view(board, sheet, [100, 98, 500, 502], "XZ")
    assert 0 < r["unmatched_fraction"] < 1
    with pytest.raises(ValueError):
        compare_view(board, sheet, [0, 0, 800, 300], "XZ")


def test_goal_mapping():
    goals = DesignGoals(
        mission="Compact pump",
        objectives=[Objective(outcome="Clear support", required=True), Objective(outcome="Weight")],
    )
    rows = evidence(
        goals,
        {
            "checks": [
                {"label": "G1 span", "detail": "ok", "status": "passed"},
                {"label": "G1 clearance", "detail": "collision", "status": "failed"},
                {"label": "G10", "detail": "other", "status": "passed"},
            ]
        },
    )
    assert [r["status"] for r in rows] == ["failed", "unverified"]
    assert rows[0]["details"] == ["ok", "collision"]


@pytest.mark.parametrize("require_second", [False, True])
def test_scoped_mcp_preview(tmp_path, monkeypatch, require_second):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    from mccad.brief_checks import scope_for

    ctx = Context(
        project="goal-plate",
        design_goals=DesignGoals(
            mission="Fit an existing bracket",
            objectives=[Objective(outcome="Width", test="80 mm", required=True)],
        ),
    )
    if require_second:
        ctx.design_goals.objectives.append(
            Objective(outcome="Durability", test="1000 cycles", required=True)
        )
    path = tmp_path / "desktop" / "chats" / uuid4().hex
    path.mkdir(parents=True)
    (path / "context.json").write_text(ctx.model_dump_json())
    (path / "brief-scope.json").write_text(scope_for(["Test a mounting plate"]).model_dump_json())
    mcp = profile(path)

    async def invoke(name, **args):
        data = await mcp.call_tool(name, args)
        return data[1]

    async def check():
        r = await invoke("propose_design_goals", goals=ctx.design_goals.model_dump())
        assert r["status"] == "awaiting user review"
        with pytest.raises(Exception, match="Select current CAD"):
            await invoke("inspect_design_goals", run="d" * 32)
        with pytest.raises(Exception, match="Select current CAD"):
            await invoke("assembly_verify", run="d" * 32)
        await invoke(
            "set_brief_checks",
            contract={
                "checks": [
                    {
                        "kind": "span",
                        "label": "G1 overall width",
                        "axis": "x",
                        "minimum": 79.9,
                        "maximum": 80.1,
                    }
                ]
            },
        )
        op = await invoke(
            "plate_preview",
            width_mm=80,
            depth_mm=50,
            thickness_mm=6,
            hole_mm=8,
            label="Bracket",
        )
        assert op["goal_evidence"][0]["status"] == "passed", op
        assert op["geometry_review"]["valid"], op
        report = await invoke(
            "inspect_design_goals",
            run=op["id"],
            access={
                "start_mm": [40, 25, 10],
                "direction": [0, 0, -1],
                "length_mm": 14,
                "tool_diameter_mm": 6,
            },
        )
        assert report["access"]["status"] == "clear"
        if require_second:
            from mccad.desktop_chat import Apply, apply

            assert op["goal_evidence"][1]["status"] == "unverified" and not op["ready"]
            with pytest.raises(ValueError, match="Recheck required design goals"):
                apply(Apply(action="apply", turn=path.name, option=op["id"]))

    asyncio.run(check())


def test_partition_alternative(tmp_path):
    from mccad.partition_preview import isolate

    source = tmp_path / "source.step"
    part(22).rotate((0, 0, 0), (2, 3, 1), 40).exportStep(str(source))
    original = source.read_bytes()
    with pytest.raises(ValueError, match="entry"):
        isolate(source, tmp_path, ["H1"], 18)
    with pytest.raises(ValueError, match="open paths"):
        isolate(source, tmp_path, ["H2"], 1)
    alt = isolate(source, tmp_path, ["H1"], 1.2)
    assert source.read_bytes() == original
    assert alt["flags"] == [] and alt["valid"] and alt["solids"] == 1
    assert alt["measurements"][0]["center_material_mm"] == pytest.approx(1.2)
    assert alt["measurements"][0]["depth_mm"] == pytest.approx(13.8)
    assert (tmp_path / "option.step").is_file()
    with pytest.raises(FileExistsError):
        isolate(source, tmp_path, ["H1"], 1)


def test_scoped_review_decision(tmp_path):
    import json

    from mccad.goal_session import digest, user_server, worker

    src = tmp_path / "test.step"
    part(22).exportStep(str(src))
    before = digest(src)
    folder = tmp_path / "review"
    service = user_server(src, folder)
    goals = DesignGoals(
        mission="Support the shaft",
        objectives=[Objective(outcome="Keep the bearing clear", required=True)],
    )

    async def check():
        assert [t.name for t in await worker_with_request(folder).list_tools()] == [
            "preview_blind_holes"
        ]
        review = (await service.call_tool("review_step", {"goals": goals.model_dump()}))[1]
        assert review["image"] and review["issues"][0]["id"] == "H1"
        opts = (
            await service.call_tool(
                "compare_paths", {"revision": 1, "selected": ["H1"], "wall_mm": 1.5}
            )
        )[1]
        assert opts["measurements"][0]["center_material_mm"] == 1.5
        approval = {
            "revision": 2,
            "option": "B",
            "confirmed": True,
            "step_sha256": opts["option_sha256"],
        }
        for invalid in [
            {"revision": 1},
            {"confirmed": False},
            {"step_sha256": "changed"},
            {"option": "A"},
        ]:
            with pytest.raises(Exception, match="no longer current|confirm|changed"):
                await service.call_tool("approve_design", approval | invalid)
            assert not (folder / "Approved").exists()
        done = (await service.call_tool("approve_design", approval))[1]
        assert done["approved"]["valid"] and digest(src) == before
        assert digest(folder / "Approved/approved.step") == opts["option_sha256"]
        with pytest.raises(Exception, match="no longer current"):
            await service.call_tool("approve_design", approval)

    def worker_with_request(folder):
        (folder / "request.json").write_text(
            json.dumps({"source_sha256": before, "selected": ["H1"]})
        )
        return worker(folder)

    asyncio.run(check())
