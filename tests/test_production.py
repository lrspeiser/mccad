import pytest
from pydantic import ValidationError

from mccad.packages import publish_files, save
from mccad.production import ProductionRequest, project_production, routes
from mccad.project_parts import LocalPartsRequest, desktop_parts, priced_row
from mccad.viewer import ViewerProduction


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    root = tmp_path / "v2" / "draft"
    root.mkdir(parents=True)
    instances = {
        "cover_a": {"part": "cover"},
        "cover_b": {"part": "cover"},
        "pivot": {"part": "pivot"},
        "wire": {"part": "unknown"},
    }
    save(
        root,
        "plan.json",
        {
            "model": {
                "parts": {"cover": {"density_kg_m3": 1120}, "pivot": {"density_kg_m3": 7900}},
                "occurrences": instances,
            }
        },
    )
    save(
        root,
        "properties.json",
        {
            "occurrences": {
                name: {"mass_g": weight}
                for name, weight in zip(instances, [20, 20, 3, 1], strict=True)
            }
        },
    )
    return publish_files(root, {"project": "fixture", "solids": 4})


def test_lots_and_missing_cost(sample):
    plan = project_production(ProductionRequest(handle=sample["handle"]))
    native = desktop_parts(LocalPartsRequest(run=sample["run"], refresh=False))["production"]
    assert plan == native
    cover, pivot, unknown = plan["parts"]
    assert cover["count"] == 2 and cover["grams"] == 20
    assert pivot["family"] == "Metal shaft"
    assert all(r["price"] is None for r in unknown["routes"])
    assert [t["volume"] for t in plan["totals"]] == [1, 100, 100000]
    assert [t["choices"]["part:cover"] for t in plan["totals"]] == ["make", "local", "tool"]
    for i, t in enumerate(plan["totals"]):
        assert t["missing"] == 1
        expected = 0
        for p in [cover, pivot]:
            r = next(r for r in p["routes"] if r["id"] == t["choices"][p["id"]])
            lot = r["lots"][i]
            assert lot["required"] == t["volume"] * p["count"]
            assert (
                lot["batch"]
                == r["setup"] + r["tooling"] + r["freight"] + lot["ordered"] * r["price"]
            )
            expected += lot["batch"]
        assert t["batch"] == expected
    assert cover["routes"][2]["lots"][1]["ordered"] == 500
    assert cover["routes"][-1]["lots"][0]["batch"] is None
    assert cover["routes"][0]["change"] != cover["routes"][3]["change"]


def test_filter_preserves_assembly_and_rejects_unknown(sample):
    all_parts = project_production(ProductionRequest(handle=sample["handle"]))
    one = project_production(
        ProductionRequest(handle=sample["handle"], occurrence="cover_b", quantity=100)
    )
    assert one["totals"] == [all_parts["totals"][1]]
    assert len(one["parts"]) == 1
    assert all(len(r["lots"]) == 1 for r in one["parts"][0]["routes"])
    with pytest.raises(ValueError, match="No matching"):
        project_production(ProductionRequest(handle=sample["handle"], occurrence="not_in_design"))
    with pytest.raises(ValidationError):
        ViewerProduction(handle=sample["handle"], occurrence="cover_a", quantity=7)
    with pytest.raises(ValidationError):
        ViewerProduction(
            handle=sample["handle"], occurrence="cover_a", quantity=1, route="purchase"
        )


def test_saved_offer_pack_rounding_and_currency():
    offer = {
        "vendor": "demo",
        "sku": "SKU",
        "product_url": "https://example.com",
        "pack_qty": 12,
        "minimum_packs": 3,
        "pack_multiple": 2,
        "pack_price_minor": 750,
        "currency": "USD",
        "basis": "observed",
        "observed_on": "2026-01-01",
    }
    row = priced_row("part:clip", "Clip", 2, "buy", ["first", "second"], offer)
    catalog = routes(row, None, None)[0]
    assert catalog["id"] == "catalog" and catalog["basis"] == "observed"
    assert [l["ordered"] for l in catalog["lots"]] == [48, 216, 200016]
    assert [l["batch"] for l in catalog["lots"]] == [3000, 13500, 12501000]
    assert routes({**row, "currency": "EUR"}, None, None)[0]["price"] is None
    assert routes({**row, "available": False}, None, None)[0]["price"] is None


def test_chat_scenarios_are_project_pinned_and_offline(sample, tmp_path, monkeypatch):
    import asyncio
    import json

    from mccad.chat_tools import profile

    def forbidden(*_):
        raise AssertionError("unexpected live request")

    monkeypatch.setattr("mccad.project_parts.live_prices", forbidden)

    def ask(project):
        (tmp_path / "context.json").write_text(
            json.dumps({"project": project, "viewed_run": sample["run"]})
        )
        return asyncio.run(
            profile(tmp_path).call_tool(
                "estimate_viewed_parts", {"quantity": 100, "occurrence": "pivot"}
            )
        )

    answer = ask("fixture")
    assert answer[1]["scenarios"]["parts"][0]["id"] == "part:pivot"
    assert len(answer[1]["scenarios"]["totals"]) == 1
    from mcp.server.fastmcp.exceptions import ToolError

    with pytest.raises(ToolError, match="current project"):
        ask("different")


def test_print_piece_cost_reconciles_to_existing_batches():
    from mccad.production import POLYMER

    method = routes({"quantity": 1}, POLYMER, 28.622262)[0]
    assert method["piece_cost"] == {"material": 69, "allowance": 34, "labor": 675, "hourly": 4500}
    assert method["lots"][0]["batch"] == 1578
    for grams in [0.05, 1.21, 23.45, 28.622262, 2200]:
        item = routes({"quantity": 2}, POLYMER, grams)[0]
        breakdown = item["piece_cost"]
        each = sum(breakdown[key] for key in ("material", "allowance", "labor"))
        assert each == item["price"]
        for lot in item["lots"]:
            assert item["setup"] + each * lot["ordered"] == lot["batch"]
