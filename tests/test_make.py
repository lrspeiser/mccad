from pathlib import Path

import pytest

from mccad.make import MakeRequest, make_action
from mccad.packages import publish_files, verified_manifest
from mccad.studio import board


@pytest.fixture
def part(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path / "studio"))
    monkeypatch.delenv("MCCAD_TEAM", raising=False)
    monkeypatch.delenv("MCCAD_PROJECTS", raising=False)
    return board.handle("housing", board.Command(op="open", source="sample"))


def test_stock_persists_across_edits_without_inventing_counts(part):
    def call(op, **kwargs):
        return make_action(MakeRequest(thread="housing", revision=0, op=op, **kwargs))["items"]

    items = call("inventory")
    assert sum(row["required"] for row in items) == 14
    assert all(row["missing"] is None for row in items)
    key = items[0]["id"]
    assert call("count", item=key, pieces=0)[0]["missing"] == items[0]["required"]
    call("count", item=key, pieces=70)
    assert call("inventory")[0]["missing"] == 0
    assert call("count", item=key)[0]["have"] is None
    with pytest.raises(ValueError, match="require"):
        call("count", item="unknown", pieces=10)


def test_stl_from_board_and_signed_step(part):
    result = make_action(MakeRequest(thread="housing", revision=0, op="stl", target="1.7"))
    root, record, *_ = verified_manifest(result["handle"])
    assert record["units"] == "mm" and record["solids"] == 1
    assert (root / "model.stl").stat().st_size == 84 + 50 * record["triangles"]
    with pytest.raises(ValueError, match="instance"):
        make_action(MakeRequest(thread="housing", revision=0, op="stl", target="xxx"))
    source = root.parent / "testsource"
    source.mkdir()
    (source / "assembly.step").write_bytes(
        (Path(board.__file__).parent / "assets/enclosure.step").read_bytes()
    )
    manifest = publish_files(source, {"status": "review"})
    request = MakeRequest(run=manifest["run"], op="stl", filename="assembly.step")
    result = make_action(request)
    assert result["solids"] == 14
    (root.parent / manifest["run"] / "assembly.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="verified"):
        make_action(request)


def test_canvas_context_is_descriptive_not_a_second_project(part):
    from mccad.chat_agent import instructions
    from mccad.chat_tools import Context
    from mccad.desktop_chat import Prompt

    ctx = {
        "project": "step-test",
        "placement": {"thread": "housing", "sha": part["sha"], "revision": 0, "target": "1.7"},
        "canvas": {
            "editor": "assembly",
            "panel": "simulate",
            "visible": {"viewport": {"preview_delta_mm": [0, 0, 22.5]}},
        },
    }
    prompt = Prompt(action="prompt", turn="a" * 32, text="What am I looking at?", context=ctx)
    system = instructions(prompt)
    assert '"panel":"simulate"' in system and "22.5" in system and "unsaved" in system
    with pytest.raises(ValueError, match="editor"):
        Context.model_validate(
            {**ctx, "canvas": {"editor": "design", "panel": "design", "visible": {}}}
        )
    native = Context(
        project="device",
        canvas={"editor": "design", "panel": "make", "visible": {"highlighted": ["gear"]}},
    )
    prompt = prompt.model_copy(update={"context": native})
    assert '"panel":"make"' in instructions(prompt) and "gear" in instructions(prompt)


def test_supplier_counts_follow_the_same_sku_but_stay_in_branch(tmp_path, monkeypatch):
    from mccad.packages import save

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.delenv("MCCAD_TEAM", raising=False)
    monkeypatch.delenv("MCCAD_PROJECTS", raising=False)
    folder = tmp_path / "v2"
    folder.mkdir()

    def revision(project, branch, number):
        root = folder / "source"
        root.mkdir()
        members = {f"unit{i}": {"part": "support"} for i in range(number)}
        save(root, "plan.json", {"model": {"occurrences": members}})
        url = "https://wcproducts.com/products/wcp-0922"
        (root / "buy.csv").write_text(
            "sku,item,quantity,order_url,reference_url,note\n"
            f"WCP-0922,Tube,{number},{url},{url},Fixture\n"
        )
        return publish_files(
            root,
            {"project": project, "branch": branch, "solids": number, "swerve": {"vendor": None}},
        )["run"]

    def inventory(run):
        return {
            row["id"]: row for row in make_action(MakeRequest(run=run, op="inventory"))["items"]
        }

    before = revision("housing", "main", 4)
    after = revision("housing", "main", 8)
    sku = "sku/wcp/WCP-0922"
    for key in inventory(before):
        make_action(MakeRequest(run=before, op="count", item=key, pieces=6))
    assert inventory(before)[sku]["missing"] == 0
    assert inventory(after)[sku]["missing"] == 2
    assert all(row["have"] is None for key, row in inventory(after).items() if key != sku)
    for other in (revision("housing", "alternate", 8), revision("testbench", "main", 8)):
        assert all(row["have"] is None for row in inventory(other).values())
