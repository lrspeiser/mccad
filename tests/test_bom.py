import asyncio
import csv
import json
from datetime import date
from decimal import Decimal

import cadquery as cq
from httpx import ASGITransport, AsyncClient

from examples.vendor_bom import replay
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.bom import Inventory, demand, orders, spreadsheet_text
from mccad.http import app
from mccad.imports import install
from mccad.joints import SCREWS
from mccad.mcmaster_catalog import normalize
from mccad.sourcing_inputs import SupplierOffer


def test_native_bom_locks_quantities_and_signed_order_worksheet(tmp_path):
    trace = asyncio.run(replay(tmp_path))

    def result(label):
        return json.loads((tmp_path / "v2" / trace[label]["run"] / "bom.json").read_text())

    initial = result("before")
    changed = result("review")
    final = result("after")

    def screws(report):
        return next(row for row in report["orders"] if row["sku"] == SCREWS[12].sku)

    assert initial["summary"]["occurrences_per_unit"] == 18
    assert final["summary"]["occurrences_per_unit"] == 22
    assert final["summary"]["unknown_mass_occurrences"] == 0
    assert {row["part"] for row in changed["issues"] if row["code"] == "geometry_changed"} == {
        "base",
        "cover",
    }
    assert screws(initial)["order_packs"] == 1
    assert screws(final)["pieces_needed"] == 30
    assert screws(final)["net_pieces"] == 28
    assert screws(final)["order_packs"] == 2
    assert screws(final)["extra_pieces"] == 22
    assert screws(final)["flags"] == ["availability_unverified", "lead_time_unknown"]
    assert final["stock"][0]["part_ids"] == ["base", "cover"]
    assert final["stock"][0]["sheets"] == 1
    assert trace["changes"]["observed_delta_minor"] == {"USD": 807}

    path = tmp_path / "v2" / trace["worksheet"]["run"]
    worksheet = json.loads((path / "order-list.json").read_text())
    assert worksheet["bom_sha256"] == trace["after"]["sha256"]["bom.json"]
    assert worksheet["source"]["revision"] == trace["after"]["revision"]
    assert worksheet["orders"] == final["orders"]
    with (path / "order-list.csv").open(newline="") as file:
        assert len(list(csv.DictReader(file))) == len(final["orders"])


def offer():
    return {
        "vendor": "test_vendor",
        "sku": "T-10",
        "item": "Test washer",
        "product_url": "https://example.test/t-10",
        "pack_qty": 10,
        "pack_price_minor": 500,
        "currency": "USD",
        "observed_on": "2026-12-12",
        "basis": "user_snapshot",
        "provenance": "test snapshot",
    }


def test_imported_bom_resolves_shared_definitions_and_flags_modified_evidence(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "bom-test")
    plate = cq.Solid.makeBox(10, 18, 4)
    fixture = cq.Assembly(name="fixture")
    fixture.add(plate, name="near")
    fixture.add(plate, name="far", loc=cq.Location((30, 0, 0)))
    path = tmp_path / "fixture.step"
    fixture.export(str(path))
    imported = export_cad(ExportCAD(source=install(path)))
    first = imported["items"][0]["id"]
    request = {
        "source": {"kind": "exchange", "handle": imported["handle"]},
        "batch": 6,
        "assignments": {first: {"method": "buy", "offer": offer(), "review_basis": "test"}},
    }

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer bom-test"},
        ) as client:
            response = await client.post("/v2/bom/generate", json=request)
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["bom"]["definitions"] == 1
            assert result["bom"]["occurrences_per_unit"] == 2
            assert result["bom"]["unknown_mass_occurrences"] == 2
            base = tmp_path / "v2" / result["run"]
            report = json.loads((base / "bom.json").read_text())
            assert report["orders"][0]["order_packs"] == 2
            (base / "bom.json").write_text("{}")
            refused = await client.post("/v2/bom/order-list", json={"bom": result["handle"]})
            assert refused.status_code == 422 and "changed" in refused.text

    asyncio.run(exercise())


def test_orders_distinguish_stock_uncertainty_and_rounding():
    first = offer() | {
        "available_packs": 2,
        "minimum_packs": 2,
        "pack_multiple": 2,
        "expires_on": "2026-12-12",
        "lead_days": 4,
    }
    first = SupplierOffer.model_validate(first).model_dump()
    checked = orders(
        [demand(first, 34, "a", "part")],
        [Inventory(vendor="test_vendor", sku="t-10", pieces=1)],
        date(2026, 12, 13),
        30,
    )[0]
    assert (
        checked["net_pieces"] == 33 and checked["order_packs"] == 4 and checked["extra_pieces"] == 7
    )
    assert checked["shortage_packs"] == 2
    assert set(checked["flags"]) == {"supplier_shortage", "offer_date_review"}
    conflicting = orders(
        [demand(first, 10, "a", "part"), demand(first | {"pack_qty": 25}, 10, "b", "part")],
        [],
        date(2026, 12, 12),
        30,
    )[0]
    assert conflicting["order_packs"] is None and conflicting["cost_minor"] is None
    assert "conflicting_offers" in conflicting["flags"]
    assert spreadsheet_text(" =1+1") == "' =1+1"


def test_authorized_catalog_does_not_guess_units_or_price_tiers():
    product = {"PartNumber": "4936K451", "ProductStatus": "Active", "DetailDescription": "Adapter"}
    each = {"Amount": Decimal("3.46"), "MinimumQuantity": 1, "UnitOfMeasure": "Each"}
    price_break = {"Amount": Decimal("2.10"), "MinimumQuantity": 25, "UnitOfMeasure": "Each"}
    known = normalize("4936K451", product, [each, price_break], "2026-12-13", "USD")
    assert known["offer"]["pack_price_minor"] == 346 and len(known["price_tiers"]) == 2
    assert known["offer"]["available_packs"] is None
    pack = normalize("4936K451", product, [each | {"UnitOfMeasure": "Pack"}], "2026-12-13", "USD")
    assert pack["offer"]["pack_qty"] is None and pack["offer"]["pack_price_minor"] is None
    stopped = normalize(
        "4936K451", product | {"ProductStatus": "Discontinued"}, [], "2026-12-13", None
    )
    assert stopped["offer"] is None
