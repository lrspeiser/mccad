"""Revision-specific material quantities and an offline purchasing worksheet."""

import csv
import hashlib
import json
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Handle
from .cad_evidence import CADSource, pin_cad
from .packages import publish, publish_files, save, sha, verified_manifest
from .sourcing_inputs import (
    ConsumedItem,
    OfferDate,
    PartRef,
    PartSourcing,
    ProductKey,
    SupplierOffer,
)
from .stock import SHEETS
from .study import digest
from .validation import Strict


class Inventory(ProductKey):
    pieces: int = Field(ge=0, le=1_000_000_000)


class BOM(Strict):
    source: CADSource
    batch: int = Field(default=1, ge=1, le=10000)
    as_of: OfferDate | None = None
    max_offer_age_days: int = Field(default=30, ge=0, le=365)
    inventory: list[Inventory] = Field(default_factory=list, max_length=128)
    assignments: dict[PartRef, PartSourcing] = Field(default_factory=dict, max_length=128)
    extras: list[ConsumedItem] = Field(default_factory=list, max_length=48)

    @model_validator(mode="after")
    def unique_supply(self):
        if len({row.key for row in self.inventory}) != len(self.inventory):
            raise ValueError("Record inventory once per vendor and SKU")
        if len({row.id for row in self.extras}) != len(self.extras):
            raise ValueError("Use distinct purchasing line IDs")
        return self


class CompareBOM(Strict):
    before: Handle
    after: Handle
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=32, ge=1, le=128)


class OrderWorksheet(Strict):
    bom: Handle


def normalize_assignments(pinned, geometry, request):
    metadata = (pinned.record or {}).get("metadata", {}).get("procurement") or {}
    parts = geometry["parts"]
    occurrences = {row["id"]: row["part"] for row in geometry["occurrences"]}
    locks = dict(metadata.get("parts", {}))
    declared = set()
    for key, assignment in request.assignments.items():
        ref = key if key in parts else occurrences.get(key)
        if ref not in parts:
            raise ValueError(f"Unknown part or occurrence in purchasing assignment: {key}")
        if ref in declared:
            raise ValueError(f"More than one assignment resolves to part {ref}")
        declared.add(ref)
        locks[ref] = assignment.model_dump()
    extras = {row["id"]: row for row in metadata.get("extras", [])}
    extras.update({row.id: row.model_dump() for row in request.extras})
    return locks, declared, extras


def plan_stock(assignment, part, quantity):
    if assignment["blank_mm"] is None:
        return None, ["blank_unspecified"]
    blank = assignment["blank_mm"]
    if any(
        part_size > blank_size + 1e-6
        for part_size, blank_size in zip(part["spans_mm"], blank, strict=True)
    ):
        return None, ["blank_undersize"]
    if not assignment["stock_sku"]:
        return None, []
    sheet = next(
        (entry for entry in SHEETS if entry.sku.casefold() == assignment["stock_sku"].casefold()),
        None,
    )
    if not sheet:
        return None, ["stock_reference_missing"]
    if sheet.material != assignment["material"] or sheet.thickness_mm + 1e-6 < blank[2]:
        return None, ["stock_material_or_thickness_mismatch"]
    model_density = part["density_kg_m3"]
    if (
        model_density is not None
        and abs(model_density - sheet.density_kg_m3) > 0.02 * sheet.density_kg_m3
    ):
        return None, ["stock_density_mismatch"]
    nesting = sheet.nest(blank[0], blank[1], quantity)
    if not nesting["per_sheet"]:
        return None, ["blank_does_not_fit_sheet"]
    offer = SupplierOffer(
        vendor="andymark",
        sku=sheet.sku,
        item=f"{sheet.material} {sheet.nominal_in} in sheet",
        product_url=sheet.url,
        pack_qty=1,
        pack_price_minor=sheet.price_usd_cents,
        currency="USD",
        observed_on=sheet.record()["observed"],
        basis="catalog_reference",
        provenance="AndyMark sheet catalog reference retained by McCAD",
    )
    return {"nesting": nesting, "offer": offer.model_dump()}, []


def demand(offer, qty, ref, purpose):
    return {"offer": offer, "pieces": qty, "ref": ref, "purpose": purpose}


def roll_up(pinned, geometry, request):
    assignments, declared, extras = normalize_assignments(pinned, geometry, request)
    fingerprints = (pinned.record or {}).get("plan", {}).get("fingerprints", {})
    by_definition = defaultdict(list)
    for row in geometry["occurrences"]:
        by_definition[row["part"]].append(row)
    parts, demand_rows, issues = [], [], []
    stock_groups = defaultdict(list)
    for key, part in sorted(geometry["parts"].items()):
        members = by_definition[key]
        geometry_fingerprint = fingerprints.get(f"part.{key}") or digest(part)
        quantity = len(members) * request.batch
        chosen = assignments.get(key)
        method = chosen["method"] if chosen else "unassigned"
        row = part | {
            "quantity_per_unit": len(members),
            "quantity": quantity,
            "occurrences": [member["id"] for member in members],
            "geometry_fingerprint": geometry_fingerprint,
            "mass_per_piece_g": members[0]["mass_g"],
            "method": method,
            "assignment_basis": "run_input"
            if key in declared
            else "accepted_revision"
            if chosen
            else None,
            "assignment": chosen,
            "stock_plan": None,
        }
        part_issues = [] if part["solid"] else ["unsupported_geometry"]
        if chosen and chosen.get("geometry_fingerprint") not in (None, geometry_fingerprint):
            part_issues.append("geometry_changed")
        if not chosen:
            part_issues.append("unassigned")
        if method == "make" and (lock := part.get("material_lock")):
            if chosen["material"] != lock["material"]["id"]:
                part_issues.append("locked_material_mismatch")
            if lock["stock"] and chosen.get("stock_sku") != lock["stock"]["sku"]:
                part_issues.append("locked_stock_mismatch")
            if lock["finish"] and chosen.get("finish") != lock["finish"]:
                part_issues.append("locked_finish_mismatch")
        if chosen and not part_issues:
            if method == "buy":
                demand_rows.append(demand(chosen["offer"], quantity, key, "part"))
            elif method == "make":
                stock, part_issues = plan_stock(chosen, part, quantity)
                if stock:
                    row["stock_plan"] = stock["nesting"]
                    pool = (stock["offer"]["sku"], tuple(chosen["blank_mm"]))
                    stock_groups[pool].append((row, stock))
            elif method == "stock":
                part_issues.append("confirm_stockroom_quantity")
        row["issues"] = part_issues
        issues.extend({"code": issue, "part": key} for issue in part_issues)
        parts.append(row)
    pooled = []
    for (sku, blank), entries in sorted(stock_groups.items()):
        first = entries[0][1]
        quantity = sum(row["quantity"] for row, _ in entries)
        capacity = first["nesting"]["per_sheet"]
        sheets = (quantity + capacity - 1) // capacity
        identifier = digest({"sku": sku, "blank_mm": blank})[:20]
        refs = [row["id"] for row, _ in entries]
        for row, _ in entries:
            row["stock_pool"] = identifier
        demand_rows.append(demand(first["offer"], sheets, identifier, "stock"))
        pooled.append(
            {
                "id": identifier,
                "sku": sku,
                "part_ids": refs,
                "blank_mm": blank,
                "blanks": quantity,
                "per_sheet": capacity,
                "sheets": sheets,
            }
        )
    for key in sorted(set(assignments) - set(geometry["parts"])):
        issues.append({"code": "orphaned_revision_assignment", "part": key})
    for key, extra in sorted(extras.items()):
        demand_rows.append(
            demand(extra["offer"], extra["quantity_per_unit"] * request.batch, key, "extra")
        )
    return parts, demand_rows, issues, list(extras.values()), pooled


def checkout_terms(offer):
    return tuple(
        offer[field]
        for field in (
            "pack_qty",
            "pack_price_minor",
            "currency",
            "minimum_packs",
            "pack_multiple",
            "available_packs",
            "lead_days",
            "observed_on",
            "expires_on",
            "rev",
        )
    )


def orders(rows, inventory, as_of, max_age):
    buckets = defaultdict(list)
    for item in rows:
        offer = item["offer"]
        buckets[offer["vendor"], offer["sku"].upper()].append(item)
    stock = {item.key: item.pieces for item in inventory}
    orders = []
    for key, items in sorted(buckets.items()):
        wanted = sum(item["pieces"] for item in items)
        on_hand = stock.get(key, 0)
        need = max(0, wanted - on_hand)
        offer = items[0]["offer"]
        invalid_terms = len({checkout_terms(row["offer"]) for row in items}) > 1
        age = (as_of - date.fromisoformat(offer["observed_on"])).days
        flags = []
        packs = 0 if not need else None
        surplus = max(0, on_hand - wanted) if not need else None
        cost = 0 if not need and offer["currency"] else None
        available_short = None
        if need:
            if invalid_terms:
                flags.append("conflicting_offers")
            elif offer["pack_qty"] is None:
                flags.append("pack_quantity_unknown")
            else:
                pack_qty = offer["pack_qty"]
                packs = max(offer["minimum_packs"], (need + pack_qty - 1) // pack_qty)
                multiple = offer["pack_multiple"]
                packs = ((packs + multiple - 1) // multiple) * multiple
                surplus = packs * pack_qty - need
                available = offer["available_packs"]
                available_short = max(0, packs - available) if available is not None else None
                if available is None:
                    flags.append("availability_unverified")
                elif available_short:
                    flags.append("supplier_shortage")
                if offer["pack_price_minor"] is None:
                    flags.append("price_unknown")
                else:
                    cost = packs * offer["pack_price_minor"]
            if (
                age < 0
                or age > max_age
                or (offer["expires_on"] and as_of.isoformat() > offer["expires_on"])
            ):
                flags.append("offer_date_review")
            if offer["lead_days"] is None:
                flags.append("lead_time_unknown")
        orders.append(
            {
                "vendor": key[0],
                "sku": key[1],
                "offer": offer,
                "pieces_needed": wanted,
                "on_hand_pieces": on_hand,
                "net_pieces": need,
                "order_packs": packs,
                "extra_pieces": surplus,
                "shortage_packs": available_short,
                "cost_minor": cost,
                "observed_age_days": age,
                "inputs": items,
                "flags": flags,
            }
        )
    return orders


def totals(rows):
    amounts = defaultdict(int)
    for row in rows:
        if row["cost_minor"] is not None and row["offer"]["currency"]:
            amounts[row["offer"]["currency"]] += row["cost_minor"]
    return dict(sorted(amounts.items()))


def spreadsheet_text(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def table(root, name, columns, rows):
    with (root / name).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([spreadsheet_text(row.get(key)) for key in columns])


def order_table(root, orders_list):
    columns = (
        "vendor",
        "sku",
        "item",
        "pieces_needed",
        "on_hand_pieces",
        "net_pieces",
        "pack_qty",
        "order_packs",
        "extra_pieces",
        "shortage_packs",
        "currency",
        "pack_price_minor",
        "cost_minor",
        "lead_days",
        "observed_on",
        "order_url",
        "flags",
    )
    table(
        root,
        "order-list.csv",
        columns,
        [
            row["offer"]
            | row
            | {"flags": ", ".join(row["flags"]), "order_url": row["offer"]["product_url"]}
            for row in orders_list
        ],
    )
    # Keep the standard Buy list entry point available for existing viewer clients.
    table(
        root,
        "buy.csv",
        ("sku", "item", "quantity", "extended_usd", "order_url"),
        [
            {
                "sku": row["sku"],
                "item": row["offer"]["item"],
                "quantity": row["order_packs"],
                "extended_usd": f"{row['cost_minor'] / 100:.2f}"
                if row["cost_minor"] is not None and row["offer"]["currency"] == "USD"
                else "",
                "order_url": row["offer"]["product_url"],
            }
            for row in orders_list
        ],
    )


def emit_tables(root, parts, occurrences, rows, stock):
    table(
        root,
        "bom.csv",
        ("id", "name", "method", "quantity_per_unit", "quantity", "mass_per_piece_g", "issues"),
        [part | {"issues": ", ".join(part["issues"])} for part in parts],
    )
    table(root, "occurrences.csv", ("id", "part", "path", "volume_mm3", "mass_g"), occurrences)
    make = []
    for part in parts:
        if part["method"] != "make":
            continue
        spec = part["assignment"]
        blank = spec["blank_mm"] or [None] * 3
        make.append(
            part
            | spec
            | dict(zip(("blank_x_mm", "blank_y_mm", "blank_z_mm"), blank, strict=True))
            | {"stock_pool": part.get("stock_pool")}
        )
    table(
        root,
        "make-list.csv",
        (
            "id",
            "name",
            "quantity",
            "material",
            "process",
            "finish",
            "stock_sku",
            "blank_x_mm",
            "blank_y_mm",
            "blank_z_mm",
            "stock_pool",
        ),
        make,
    )
    table(
        root,
        "stock-plan.csv",
        ("id", "sku", "part_ids", "blanks", "per_sheet", "sheets"),
        [row | {"part_ids": ", ".join(row["part_ids"])} for row in stock],
    )
    order_table(root, rows)


def bom_generate(request: BOM):
    pinned = pin_cad(request.source)
    if len(pinned.occurrences) > 2048:
        raise ValueError("Select a checked assembly of at most 2048 occurrences for this BOM")
    as_of = date.fromisoformat(request.as_of) if request.as_of else datetime.now(UTC).date()
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as work:
        root = Path(work)
        built = pinned.stage(root, viewer=True)
        save(
            root,
            "bom-request.json",
            {"source": pinned.pin, "inputs": request.model_dump(), "as_of": as_of.isoformat()},
        )
        worker("bom_geometry", root)
        geometry = json.loads((root / "bom-geometry.json").read_text())
        (root / "bom-geometry.json").unlink()
        parts, demands, issues, extras, stock = roll_up(pinned, geometry, request)
        rows = orders(demands, request.inventory, as_of, request.max_offer_age_days)
        known_mass = sum(
            row["mass_g"] for row in geometry["occurrences"] if row["mass_g"] is not None
        )
        unknown = sum(row["mass_g"] is None for row in geometry["occurrences"])
        summary = {
            "definitions": len(parts),
            "occurrences_per_unit": len(geometry["occurrences"]),
            "batch": request.batch,
            "known_mass_g_per_unit": known_mass,
            "unknown_mass_occurrences": unknown,
            "issue_count": len(issues),
            "order_lines": len(rows),
            "orders_needing_review": sum(bool(row["flags"]) for row in rows),
            "observed_subtotals_minor": totals(rows),
        }
        if issues or summary["orders_needing_review"]:
            built["warnings"].append("BOM_REVIEW_REQUIRED")
        report = {
            "version": "bom.v1",
            "source": pinned.pin,
            "as_of": as_of.isoformat(),
            "summary": summary,
            "assembly_step_sha256": sha(root / "assembly.step"),
            "parts": parts,
            "occurrences": geometry["occurrences"],
            "orders": rows,
            "issues": issues,
            "extras": extras,
            "stock": stock,
        }
        save(root, "bom.json", report)
        if (root / "buy.csv").is_file():
            (root / "buy.csv").rename(root / "family-buy.csv")
        emit_tables(root, parts, geometry["occurrences"], rows, stock)
        built.update(bom=summary, status="bom_review")
        return publish(root, pinned.record, built) if pinned.record else publish_files(root, built)


def read_bom(handle):
    root, manifest, _, _ = verified_manifest(handle)
    file = root / "bom.json"
    expected = manifest["sha256"].get(file.name)
    if not expected or not file.is_file():
        raise ValueError("Select a signed bill of materials")
    raw = file.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Signed bill of materials changed")
    return json.loads(raw), expected


def bom_compare(request: CompareBOM):
    before, _ = read_bom(request.before)
    after, _ = read_bom(request.after)

    def compare(first, second, key, fields, family):
        a = {key(row): row for row in first}
        b = {key(row): row for row in second}
        for name in sorted(a.keys() | b.keys()):
            old, new = a.get(name, {}), b.get(name, {})
            start, end = {k: old.get(k) for k in fields}, {k: new.get(k) for k in fields}
            if start != end:
                yield {
                    "family": family,
                    "key": name,
                    "before": start if old else None,
                    "after": end if new else None,
                    "changed": [k for k in fields if start[k] != end[k]],
                }

    order_fields = ("pieces_needed", "order_packs", "cost_minor", "flags", "offer")
    part_fields = (
        "quantity_per_unit",
        "quantity",
        "method",
        "geometry_fingerprint",
        "assignment",
        "issues",
    )
    changes = [
        *compare(before["parts"], after["parts"], lambda row: row["id"], part_fields, "part"),
        *compare(
            before["orders"],
            after["orders"],
            lambda row: row["vendor"] + "/" + row["sku"],
            order_fields,
            "order",
        ),
    ]
    end = request.offset + request.limit
    left = before["summary"]["observed_subtotals_minor"]
    right = after["summary"]["observed_subtotals_minor"]
    return {
        "before": before["source"],
        "after": after["source"],
        "changes": changes[request.offset : end],
        "change_count": len(changes),
        "next_offset": end if end < len(changes) else None,
        "observed_delta_minor": {
            c: right.get(c, 0) - left.get(c, 0) for c in sorted(left.keys() | right.keys())
        },
    }


def order_list_export(request: OrderWorksheet):
    bill, evidence = read_bom(request.bom)
    directory = outputs() / "v2"
    with TemporaryDirectory(dir=directory) as work:
        root = Path(work)
        order_table(root, bill["orders"])
        save(
            root,
            "order-list.json",
            {
                "status": "review_worksheet",
                "source": bill["source"],
                "bom_sha256": evidence,
                "as_of": bill["as_of"],
                "orders": bill["orders"],
                "bom_issues": bill["issues"],
                "observed_subtotals_minor": bill["summary"]["observed_subtotals_minor"],
            },
        )
        return publish_files(
            root,
            {
                "status": "review_worksheet",
                "bom_sha256": evidence,
                "source_pin": bill["source"],
                "order_lines": len(bill["orders"]),
                "orders_needing_review": bill["summary"]["orders_needing_review"],
            },
        )
