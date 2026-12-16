"""Check same-envelope bolt substitutions and keep sourcing and engineering evidence separate."""

import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field, model_validator

from .api import outputs, worker
from .bom import Inventory, demand, orders
from .cad_evidence import pin_cad
from .joint_check import BoltProperties, FrictionScreen, JointCase, Note
from .packages import publish, publish_files, save
from .revisions import FeatureID
from .sourcing_inputs import OfferDate, SupplierOffer
from .validation import Strict


class CycleLimit(Strict):
    low: FeatureID
    high: FeatureID
    cycles: int = Field(ge=1, le=10**12)
    max_axial_range_n: float = Field(gt=0, le=1e8)
    max_shear_range_n: float = Field(gt=0, le=1e8)
    basis: Note = Field(
        description="Source for allowable force ranges at these cycles, joint geometry, preload, mean load and environment."
    )


class Substitute(Strict):
    bolts: BoltProperties
    offer: SupplierOffer
    friction: FrictionScreen | None = None
    cycles: CycleLimit | None = None


class CompareFasteners(JointCase):
    offer: SupplierOffer
    cycles: CycleLimit | None = None
    alternatives: list[Substitute] = Field(min_length=1, max_length=8)
    as_of: OfferDate
    max_offer_age_days: int = Field(default=30, ge=0, le=365)
    batch: int = Field(default=1, ge=1, le=10000)
    inventory: list[Inventory] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def comparable(self):
        offers = {self.offer.key}
        if len({a.key for a in self.inventory}) != len(self.inventory):
            raise ValueError("Duplicate SKU inventory")
        if self.cycles and (
            self.cycles.low == self.cycles.high
            or not {self.cycles.low, self.cycles.high} <= {l.id for l in self.loads}
        ):
            raise ValueError("Compare two distinct named load cases")
        if not self.bolts.threads:
            raise ValueError("Specify baseline threads and modeled nuts")
        for alt in self.alternatives:
            if alt.offer.key in offers:
                raise ValueError("Compare distinct vendor and SKU pairs")
            offers.add(alt.offer.key)
            if alt.bolts.diameter_mm != self.bolts.diameter_mm or not alt.bolts.threads:
                raise ValueError("Use the modeled nominal diameter and specify thread engagement")
            if bool(alt.friction) != bool(self.friction) or (
                alt.friction and alt.friction.require_no_slip != self.friction.require_no_slip
            ):
                raise ValueError("Apply the same slip requirement across all substitutes")
            if bool(alt.cycles) != bool(self.cycles) or (
                alt.cycles
                and (alt.cycles.low, alt.cycles.high, alt.cycles.cycles)
                != (self.cycles.low, self.cycles.high, self.cycles.cycles)
            ):
                raise ValueError("Use the same load pair and cycle count across all substitutes")
        return self


def joint_compare(request: CompareFasteners) -> dict[str, object]:
    """Compare same-diameter grades on one STEP build. Recheck threaded engagement, static and degraded loads, optional force ranges and supplier terms. Never order or approve automatically."""
    cad = pin_cad(request.source)
    selected = {request.lower.occurrence, request.upper.occurrence} | {
        k for site in request.sites for k in (site.bolt, site.nut) if k
    }
    if selected - cad.occurrences or len(cad.occurrences) > 512:
        raise ValueError("Choose existing sites on a joint of at most 512 occurrences")
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        root = Path(temp)
        built = cad.stage(root, viewer=True)
        save(root, "substitutes.json", {"pin": cad.pin, "request": request.model_dump()})
        worker("fastener_worker", root)
        report = json.loads((root / "fastener-checks.json").read_text())
        terms = [request.offer, *[a.offer for a in request.alternatives]]
        summary = []
        for variant, term in zip(report["variants"], terms, strict=True):
            needed = demand(
                term.model_dump(),
                len(request.sites) * request.batch,
                "bolt_group",
                "Substitution review",
            )
            line = orders(
                [needed],
                request.inventory,
                date.fromisoformat(request.as_of),
                request.max_offer_age_days,
            )[0]
            summary.append(
                {
                    "vendor": term.vendor,
                    "sku": term.sku,
                    "grade": variant["grade"],
                    "static": variant["status"],
                    "limiting": variant["worst"],
                    "fit_issues": variant["fit"].get("issues", [])
                    + [issue for site in variant["fit"]["sites"] for issue in site["issues"]],
                    "worst_cycle": variant["cycles"].get("worst"),
                    "engagement_mm": [
                        s["threads"]["engagement_mm"]
                        for s in variant["fit"]["sites"]
                        if s.get("threads")
                    ],
                    "cycles": variant["cycles"]["status"],
                    "lead_days": term.lead_days,
                    "currency": term.currency,
                    "url": term.product_url,
                    **{
                        key: line[key]
                        for key in [
                            "pieces_needed",
                            "on_hand_pieces",
                            "order_packs",
                            "extra_pieces",
                            "cost_minor",
                            "flags",
                        ]
                    },
                }
            )
        review = {
            "variants": summary,
            "source": cad.pin,
            "step_sha256": report["step_sha256"],
            "as_of": request.as_of,
            "scope": "Same CAD envelope and load cases. User-supplied strengths, thread length and supplier snapshots. Optional force range screening uses declared limits only. No life prediction, part interchangeability, hardware qualification or purchasing authorization.",
        }
        save(root, "substitution-review.json", review)
        built.update(status="fastener_review", comparison=review)
        return publish(root, cad.record, built) if cad.record else publish_files(root, built)
