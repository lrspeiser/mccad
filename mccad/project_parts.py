"""Parts and purchase estimates for the exact CAD result open in a workspace."""

import csv
import io
import json
import re
from collections import defaultdict
from typing import Annotated

from pydantic import Field

from .api import outputs
from .delivery import BundleRef, signed_bytes
from .live_vendor import live_prices
from .packages import sha, verified_manifest
from .revisions import Missing, Read, load, sign
from .validation import Strict

Token = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class ProjectPartsRequest(BundleRef):
    refresh: bool = True


class LocalPartsRequest(Strict):
    run: Token
    refresh: bool = True


def stored_result(run):
    manifest_path = outputs() / "v2" / run / "manifest.json"
    if not manifest_path.is_file():
        raise Missing("CAD result is unavailable")
    return verified_manifest(run + "." + sign(run + ":" + sha(manifest_path)))[:2]


def json_file(root, manifest, name, default=None):
    if name in manifest["sha256"]:
        return json.loads(signed_bytes(root, manifest, name))
    return default


def procurement(root, manifest, project):
    if manifest.get("status") == "preview":
        return (json_file(root, manifest, "command.json", {}).get("metadata") or {}).get(
            "procurement"
        ) or {}
    if project and manifest.get("revision"):
        try:
            return (
                load(
                    Read(
                        project=project,
                        branch=manifest.get("branch", "main"),
                        revision=manifest["revision"],
                    )
                )
                .get("metadata", {})
                .get("procurement")
                or {}
            )
        except Missing:
            pass
    return {}


def priced_row(identifier, title, count, method, occurrences, offer=None):
    row = {
        "id": identifier,
        "item": title,
        "quantity": count,
        "method": method,
        "occurrences": occurrences,
        "basis": "unpriced",
    }
    if offer:
        row.update(
            vendor=offer["vendor"],
            sku=offer["sku"],
            product_url=offer["product_url"],
            ordered_units=(count + offer["pack_qty"] - 1) // offer["pack_qty"]
            if offer["pack_qty"]
            else None,
            units_per_pack=offer["pack_qty"],
            minimum_packs=offer.get("minimum_packs", 1),
            pack_multiple=offer.get("pack_multiple", 1),
            unit_minor=offer["pack_price_minor"],
            currency=offer["currency"],
            basis=offer["basis"],
            observed_at=offer["observed_on"],
        )
        if row["ordered_units"] is not None:
            rounded = max(row["ordered_units"], offer.get("minimum_packs", 1))
            multiple = offer.get("pack_multiple", 1)
            row["ordered_units"] = ((rounded + multiple - 1) // multiple) * multiple
    return row


def generated_purchases(root, manifest, part_occurrences):
    name = "family-buy.csv" if "family-buy.csv" in manifest["sha256"] else "buy.csv"
    if name not in manifest["sha256"]:
        return []
    rows = csv.DictReader(io.StringIO(signed_bytes(root, manifest, name).decode("utf-8")))
    result = []
    for source in rows:
        sku, url = source["sku"], source["reference_url"]
        if not sku or not url:
            continue
        purchased = {
            "vendor": "wcp"
            if re.fullmatch(r"(?:WCP|KIT|BND)-[0-9]+", sku, re.IGNORECASE)
            else "vendor",
            "sku": sku,
            "product_url": url,
            # Family takeoffs specify sales units, which can themselves contain multiple pieces.
            "pack_qty": 1,
            "pack_price_minor": None,
            "currency": None,
            "basis": "unpriced",
            "observed_on": None,
        }
        if manifest.get("swerve", {}).get("vendor") and sku in {"KIT-0093", "KIT-0094"}:
            # Viewer occurrence labels match the nested module meshes.
            model_size = manifest["swerve"]["vendor"]["step_verified_solids"] - sum(
                map(len, part_occurrences.values())
            )
            occurrences = [
                f"{corner}-x2-{index}"
                for corner in ("rl", "rr", "fr", "fl")
                for index in range(model_size // 4)
            ]
        elif sku == "WCP-1315":
            occurrences = part_occurrences.get("gusset", [])
        else:
            occurrences = []
        row = priced_row(
            "purchase:" + str(len(result)),
            source["item"],
            int(source["quantity"]),
            "buy",
            occurrences,
            purchased,
        )
        row["note"] = source.get("note")
        row["configure_url"] = source["order_url"]
        result.append(row)
    return result


def project_parts(request):
    root, manifest, _, _ = verified_manifest(request.handle)
    return result_parts(root, manifest, request.refresh)


def desktop_parts(request):
    root, manifest = stored_result(request.run)
    from .production import production_plan

    answer = result_parts(root, manifest, request.refresh)
    answer["production"] = production_plan(root, manifest, answer["items"])
    return answer


def result_parts(root, manifest, refresh):
    provenance = json_file(root, manifest, "provenance.json", {})
    project = provenance.get("project") or manifest.get("project")
    assignments = procurement(root, manifest, project)
    members = defaultdict(list)
    plan = json_file(root, manifest, "plan.json", {})
    model = plan.get("model", {})
    for occurrence, value in model.get("occurrences", {}).items():
        if value.get("role", "product") == "product":
            members[value["part"]].append(occurrence)
    if not members:
        tree = json_file(root, manifest, "edit-tree.json", {})
        for occurrence in tree.get("instances", []):
            members[occurrence["ref"]].append(occurrence["id"])
    rows = []
    locks = assignments.get("parts", {})
    makes = (
        {
            entry["part"]
            for entry in csv.DictReader(
                io.StringIO(signed_bytes(root, manifest, "make.csv").decode("utf-8"))
            )
        }
        if "make.csv" in manifest["sha256"]
        else set()
    )

    for part, occurrences in sorted(members.items()):
        assignment = locks.get(part, {})
        method = assignment.get("method", "make" if part in makes else "unassigned")
        fingerprint = assignment.get("geometry_fingerprint")
        fit = not fingerprint or fingerprint == plan.get("fingerprints", {}).get(f"part.{part}")
        row = priced_row(
            "part:" + part,
            part.replace("_", " ").title(),
            len(occurrences),
            method,
            occurrences,
            assignment.get("offer") if fit else None,
        )
        if not fit:
            row["note"] = "Recheck the sourcing assignment after the geometry change."
        rows.append(row)
    for extra in assignments.get("extras", []):
        rows.append(
            priced_row(
                "extra:" + extra["id"],
                extra["offer"]["item"],
                extra["quantity_per_unit"],
                "buy",
                [],
                extra["offer"],
            )
        )
    if manifest.get("swerve"):
        rows.extend(generated_purchases(root, manifest, members))
    if refresh:
        live = live_prices(sorted({row["sku"] for row in rows if row.get("vendor") == "wcp"}))
        for row in rows:
            if row.get("vendor") == "wcp":
                offer = live[row["sku"]]
                if offer["basis"] == "vendor_storefront":
                    row.update(offer)
                elif row.get("unit_minor") is not None:
                    row["note"] = (
                        "Live lookup unavailable. Displaying the previous price observation."
                    )
                else:
                    row.update(offer)
    totals = defaultdict(int)
    for row in rows:
        unit, quantity = row.get("unit_minor"), row.get("ordered_units")
        if unit is not None and quantity is not None:
            row["total_minor"] = unit * quantity
            totals[row["currency"]] += row["total_minor"]
    return {
        "run": manifest["run"],
        "project": project,
        "revision": manifest.get("revision"),
        "items": rows,
        "subtotal_minor": dict(totals),
        "unpriced_purchase_lines": sum(
            row["method"] == "buy" and "total_minor" not in row for row in rows
        ),
        "unassigned_lines": sum(row["method"] == "unassigned" for row in rows),
        "scope": "Purchasing estimates in sales units, before shipping, tax and fabrication. Confirm kit configuration and checkout availability.",
    }
