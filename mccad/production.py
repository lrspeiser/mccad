"""Illustrative per-part batch scenarios. Never create a sourcing assignment or a quote."""

import math
import re
from dataclasses import dataclass
from typing import Literal

from .delivery import BundleRef
from .packages import verified_manifest
from .project_parts import json_file, result_parts

LOTS = (1, 100, 100_000)
SHOP_RATE = 45  # illustrative USD per operator hour
SCOPE = (
    "Illustrative USD for CAD parts only. One setup, tool and shipment per part per batch. "
    "Excludes assembly, extras, tax, duty, inspection and qualification. "
    "No quote or confirmed fit. No CAD changes applied."
)


class ProductionRequest(BundleRef):
    quantity: Literal[1, 100, 100000] | None = None
    occurrence: str | None = None


@dataclass(frozen=True)
class Family:
    name: str
    bench: str
    shop: str
    tool: str
    current: str
    change: str
    check: str
    stock: str
    # Scenario inputs, USD. Operator minutes, supplier processing per piece,
    # volume processing per piece and dedicated tooling for this part.
    minutes: float
    processing: float
    cycle: float
    die: int


POLYMER = Family(
    "Polymer",
    "3D print",
    "Print service",
    "Injection mold",
    "Orient the mounting face up. Leave stock at mating holes for finishing.",
    "Shell thick sections, add ribs and draft, and move the split line off the contact face.",
    "Check shrinkage, cleaning, load and fit on the mating part.",
    "Match the attachment profile and envelope to a stock size.",
    9,
    2.1,
    0.11,
    8500,
)
PLATE = Family(
    "Metal profile",
    "Cut & drill",
    "Laser & finish",
    "Stamp & form",
    "Start from a flat blank. Finish holes from a common datum and deburr the edges.",
    "Use one sheet gauge and bend radii. Form ribs for stiffness and finish pivot holes after forming.",
    "Check section stiffness, hole spacing and travel after springback.",
    "Match a stock blank to the thickness and hole pattern.",
    24,
    3.6,
    0.21,
    12000,
)
PIN = Family(
    "Metal shaft",
    "Turn from rod",
    "CNC turn",
    "Cold head & finish",
    "Turn shoulders from bar stock. Keep the bearing lands on one axis.",
    "Standardize shank diameter, blend shoulder radii and allow finish stock on the bearing lands.",
    "Check end play, retention and wear through full travel.",
    "Match a standard shoulder pin. Adjust bore and stack height to its grip length.",
    8,
    1.45,
    0.07,
    5500,
)
SHIM = Family(
    "Thin hardware",
    "Cut & deburr",
    "Cut service",
    "Blanking die",
    "Cut from shim stock and finish the bore and both faces.",
    "Use stock strip thickness. Allow punch clearance and orient the burr away from the moving face.",
    "Check bore clearance, flatness and stack height.",
    "Match a stock washer or clip by thickness and bore. Check groove or shaft fit.",
    4,
    0.65,
    0.025,
    2400,
)
WHEEL = Family(
    "Rotating metal",
    "Turn & finish",
    "CNC & finish",
    "Form & grind",
    "Machine from a blank. Finish the working surface and bore about the same axis.",
    "Use a near-net blank with a shared locating bore. Leave finishing stock on the working rim.",
    "Verify runout, working profile, hardness and contact under load.",
    "Match the working diameter, bore and edge profile. Recheck spacing to its mate.",
    19,
    4.5,
    0.52,
    9600,
)
SOLID = Family(
    "Metal body",
    "Machine blank",
    "CNC shop",
    "Fixture & mill",
    "Keep the envelope and add tool access at internal corners.",
    "Add repeatable fixture datums. Standardize tool radii and remove deep pockets where possible.",
    "Verify accessible faces, tolerances and stiffness against loads.",
    "Check stock dimensions, hole pattern and mounting interfaces.",
    32,
    6.8,
    1.9,
    3500,
)


def classify(name, density, operation):
    if not isinstance(density, (float, int)):
        return None
    if 700 <= density <= 1500:
        return POLYMER
    if not 2400 <= density <= 9000:
        return None
    words = set(re.findall("[a-z]+", name.lower()))
    if words & {"shim", "washer", "circlip", "retainer", "clip"}:
        return SHIM
    if words & {"wheel", "roller", "pulley", "gear", "sprocket", "disc"}:
        return WHEEL
    if words & {"lever", "panel", "plate", "strap", "bracket", "sheet", "flange"}:
        return PLATE
    if words & {"pin", "post", "stud", "pivot", "shaft", "axle", "dowel", "rivet"}:
        return PIN
    return SOLID if operation != "revolve" else PIN


def routes(row, family, grams):
    # All assumptions live here. Fixed charges are in USD, totals use integer cents.
    out = []

    def add(
        key,
        title,
        sketch,
        change,
        price,
        setup=0,
        tooling=0,
        freight=0,
        minimum=1,
        days=None,
        pack=1,
        multiple=1,
        basis="scenario",
    ):
        totals = []
        fixed = 100 * (setup + tooling + freight)
        for volume in LOTS:
            needed = volume * row["quantity"]
            packs = max(minimum, (needed + pack - 1) // pack)
            ordered = ((packs + multiple - 1) // multiple) * multiple
            totals.append(
                {
                    "volume": volume,
                    "required": needed,
                    "ordered": ordered * pack,
                    "batch": fixed + ordered * price if price is not None else None,
                }
            )
        out.append(
            {
                "id": key,
                "title": title,
                "sketch": sketch,
                "change": change,
                "basis": basis,
                "price": price,
                "setup": setup * 100,
                "tooling": tooling * 100,
                "freight": freight * 100,
                "minimum": minimum * pack,
                "pack": pack,
                "multiple": multiple,
                "days": days,
                "lots": totals,
            }
        )

    stock = family.stock if family else "Check a supplier drawing against all critical interfaces."
    listed = (
        row.get("method") == "buy"
        and row.get("currency") == "USD"
        and row.get("units_per_pack")
        and row.get("unit_minor") is not None
        and row.get("available") is not False
    )
    if listed:
        add(
            "catalog",
            "Buy · " + row["sku"],
            "stock",
            stock + " Confirm price and availability for this quantity.",
            row["unit_minor"],
            minimum=row.get("minimum_packs", 1),
            pack=row["units_per_pack"],
            multiple=row.get("pack_multiple", 1),
            basis=row["basis"],
        )
    if family and grams:
        f = family
        material = grams / 1000 * (24 if f is POLYMER else 9)
        labor = f.minutes * SHOP_RATE / 60
        unit = round(100 * (labor + material * 1.5))
        add(
            "make",
            "Make · " + f.bench,
            "print" if f is POLYMER else "cut",
            f.current,
            unit,
            setup=8,
            days=1,
        )
        # Reconcile to the rounded piece price, including on large orders.
        out[-1]["piece_cost"] = {
            "material": round(100 * material),
            "allowance": unit - round(100 * labor) - round(100 * material),
            "labor": round(100 * labor),
            "hourly": SHOP_RATE * 100,
        }
        add(
            "local",
            "Buy local · " + f.shop,
            "cut" if f is not POLYMER else "print",
            "Send a dimensioned drawing with critical fits. " + f.current,
            round(100 * (f.processing + material * 1.25)),
            setup=55,
            freight=18,
            days=10,
        )
        add(
            "offshore",
            "Buy overseas · " + f.shop,
            "cut" if f is not POLYMER else "print",
            "Standardize stock sizes and specify datums. Approve a first article before the batch. "
            + f.current,
            round(100 * (f.processing * 0.60 + material * 1.25)),
            setup=95,
            freight=225,
            minimum=500,
            days=35,
        )
        add(
            "tool",
            "Buy tooled · " + f.tool,
            "mold" if f is POLYMER else "sheet" if f in (SHIM, PLATE) else "form",
            f.change,
            round(100 * (f.cycle + material * 1.1)),
            setup=240,
            tooling=f.die,
            freight=350,
            minimum=1000,
            days=60,
        )
    if not listed:
        add(
            "catalog",
            "Buy stock · check fit",
            "stock",
            stock + " No matching priced SKU assigned.",
            None,
            basis="needs_match",
        )
    if not (family and grams):
        add(
            "make",
            "Make · review",
            "cut",
            "Confirm material, stock size, operations and tolerances.",
            None,
            basis="unknown",
        )
        add(
            "local",
            "Buy custom · RFQ",
            "cut",
            "Send a drawing for a feasibility review and quote.",
            None,
            basis="unknown",
        )
    return out


def production_plan(root, manifest, rows):
    model = json_file(root, manifest, "plan.json", {}).get("model", {})
    properties = json_file(root, manifest, "properties.json", {}).get("occurrences", {})
    parts = []
    for row in rows:
        if not row["id"].startswith("part:"):
            continue
        name = row["id"][5:]
        spec = model.get("parts", {}).get(name, {})
        op = model.get("features", {}).get(spec.get("body"), {}).get("op")
        grams = properties.get(row["occurrences"][0], {}).get("mass_g")
        if not isinstance(grams, (int, float)) or not math.isfinite(grams) or grams <= 0:
            grams = None
        density = spec.get("density_kg_m3")
        f = classify(name, density, op)
        options = routes(row, f, grams)
        parts.append(
            {
                "id": row["id"],
                "name": row["item"],
                "count": row["quantity"],
                "occurrences": row["occurrences"],
                "has_stl": f"part-{name}.stl" in manifest["sha256"],
                "grams": grams,
                "density": density,
                "family": f.name if f else "Unknown material",
                "check": f.check
                if f
                else "Confirm material, interfaces and manufacturing process.",
                "minutes": f.minutes if f else None,
                "processing": f.processing if f else None,
                "cycle": f.cycle if f else None,
                "rate": 24 if f is POLYMER else 9,
                "routes": options,
            }
        )
    totals = []
    for i, volume in enumerate(LOTS):
        batch = missing = 0
        choices = {}
        for part in parts:
            candidates = [
                (r["lots"][i]["batch"], r["id"]) for r in part["routes"] if r["price"] is not None
            ]
            if candidates:
                cost, route = min(candidates)
                batch += cost
                choices[part["id"]] = route
            else:
                missing += 1
        totals.append(
            {
                "volume": volume,
                "batch": batch if missing < len(parts) else None,
                "missing": missing,
                "choices": choices,
            }
        )
    return {
        "run": manifest["run"],
        "currency": "USD",
        "amounts": "integer cents",
        "scope": SCOPE,
        "assumptions": "Family inferred from density, name and operation. Make at $45/h plus 1.5x material. Local processing plus 1.25x material. Overseas at 60% of local processing plus 1.25x material. Tooled cycle plus 1.1x material. Make setup applies separately to each distinct part in a batch. Material uses modeled mass. No slicer data, printer runtime or electricity included. Days are assumed delays to start, excluding production time.",
        "parts": parts,
        "totals": totals,
    }


def project_production(request):
    root, manifest, _, _ = verified_manifest(request.handle)
    plan = production_plan(root, manifest, result_parts(root, manifest, False)["items"])
    return filter_plan(plan, request.occurrence, request.quantity)


def filter_plan(plan, occurrence=None, quantity=None):
    """Filter a fresh plan in place. All assembly totals retain their full CAD scope."""
    if occurrence is not None:
        plan["parts"] = [p for p in plan["parts"] if occurrence in p["occurrences"]]
        if not plan["parts"]:
            raise ValueError("No matching CAD occurrence in this result")
    if quantity:
        plan["totals"] = [t for t in plan["totals"] if t["volume"] == quantity]
        for part in plan["parts"]:
            for route in part["routes"]:
                route["lots"] = [l for l in route["lots"] if l["volume"] == quantity]
    return plan
