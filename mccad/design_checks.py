"""Portable, part-local and assembly-level checks that outlive an individual study."""

from typing import Annotated

from pydantic import Field, model_validator

from .cutter_access import Diameter
from .opening_checks import OpeningCheck, validate_pattern
from .validation import Strict
from .wiring_spec import WiringPlan

Target = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Pattern = Annotated[list[OpeningCheck], Field(min_length=1, max_length=128)]


class RequiredGap(Strict):
    first: Target
    second: Target
    minimum_mm: float = Field(ge=0, le=10000)


class DesignChecks(Strict):
    wiring: WiringPlan | None = Field(default=None, exclude_if=lambda x: x is None)
    max_mass_g: float | None = Field(default=None, gt=0, le=1e9)
    gaps: list[RequiredGap] = Field(default_factory=list, max_length=32)
    opening_checks: dict[Target, Pattern] = Field(default_factory=dict, max_length=16)
    cutter_diameters_mm: dict[Target, Diameter] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def references(self):
        if not any(
            (self.wiring, self.gaps, self.max_mass_g, self.opening_checks, self.cutter_diameters_mm)
        ):
            raise ValueError("Specify at least one design check")
        pairs = set()
        for gap in self.gaps:
            pair = frozenset((gap.first, gap.second))
            if len(pair) != 2 or pair in pairs:
                raise ValueError("Use a different occurrence pair for each gap")
            pairs.add(pair)
        for checks in self.opening_checks.values():
            validate_pattern(checks)
        return self


def promote(grid, old):
    """Take the stronger mass and gap bounds. Never overwrite a conflicting mating specification."""
    data = old.model_dump() if old else {}
    value = data.get("max_mass_g")
    data["max_mass_g"] = min(value or grid.max_mass_g, grid.max_mass_g)
    gaps = {tuple(sorted((g["first"], g["second"]))): g for g in data.get("gaps", [])}
    for gap in grid.gaps:
        key = tuple(sorted((gap.first, gap.second)))
        if key not in gaps or gaps[key]["minimum_mm"] < gap.minimum_mm:
            gaps[key] = gap.model_dump()
    data["gaps"] = list(gaps.values())
    requested = grid.model_dump(include={"opening_checks", "cutter_diameters_mm"})
    for name in ("opening_checks", "cutter_diameters_mm"):
        target = data.setdefault(name, {})
        for part, spec in requested.get(name, {}).items():
            if part in target and target[part] != spec:
                raise ValueError(
                    f"Change {name} explicitly with project_configure before replacing the check on {part}"
                )
            target[part] = spec
    return DesignChecks.model_validate(data)


def run_checks(root, parts, placements, mass, spec):
    """Uses the exported part STEP and verified assembly readback, never the requested parameters."""
    import cadquery as cq

    from .cutter_access import cutter_check
    from .drawing_geometry import opening_circles
    from .opening_checks import measure_pattern
    from .packages import save, sha
    from .solids import extents
    from .study import digest

    items = []

    def add(code, targets, ok, detail, measurements):
        items.append(
            {
                "code": code,
                "targets": targets,
                "passed": bool(ok),
                "detail": detail,
                "measurements": measurements,
            }
        )

    if spec.max_mass_g is not None:
        add(
            "mass",
            [],
            mass <= spec.max_mass_g,
            f"{mass:.4f} g against {spec.max_mass_g:g} g maximum",
            {"mass_g": mass, "limit_g": spec.max_mass_g},
        )
    for gap in spec.gaps:
        pair = [gap.first, gap.second]
        if missing := sorted(set(pair) - placements.keys()):
            add(
                "missing_occurrence", pair, False, "Missing " + ", ".join(missing), gap.model_dump()
            )
            continue
        d = placements[gap.first].distance(placements[gap.second])
        add(
            "gap",
            pair,
            d + 1e-8 >= gap.minimum_mm,
            f"{gap.first} to {gap.second} measures {d:.4f} mm, minimum {gap.minimum_mm:g} mm",
            gap.model_dump() | {"actual_mm": d},
        )
    for key in sorted(spec.opening_checks.keys() | spec.cutter_diameters_mm.keys()):
        if key not in parts:
            add("missing_part", [key], False, "Missing checked part " + key, {})
            continue
        bodies = cq.importers.importStep(str(root / f"part-{key}.step")).solids().vals()
        if len(bodies) != 1 or not bodies[0].isValid():
            add("invalid_part", [key], False, "Expected a single valid part STEP for " + key, {})
            continue
        shape = bodies[0]
        if pattern := spec.opening_checks.get(key):
            measured = opening_circles(shape, extents(shape)[5])
            result = measure_pattern([c.model_dump() for c in pattern], measured)
            failed = [r for r in result["checks"] if not r["passed"]]
            text = f"{key} matches all {len(pattern)} specified top openings"
            if not result["passed"]:
                text = f"{key} has {len(failed)} failed and {len(result['unmatched'])} unmatched openings"
                if failed:
                    r = failed[0]
                    text += f". {r['name']} {r['status']}"
                    if r["actual"]:
                        text += f", radial error {r['center_error_mm']:.4f} mm, diameter {r['actual']['diameter_mm']:.4f} mm"
            add("mating_pattern", [key], result["passed"], text, result | {"observed": measured})
        if diameter := spec.cutter_diameters_mm.get(key):
            result = cutter_check(shape, diameter)
            unresolved = sum(r["kind"] == "unresolved" for r in result["openings"])
            residual = sum(r.get("residual_mm2", 0) for r in result["openings"])
            text = f"{key} with {diameter:g} mm cutter has {residual:.4f} mm² unreachable in plan, {unresolved} unresolved"
            if not result["openings"]:
                text = f"{key} has no measurable top openings for the cutter check"
            add("cutter_access", [key], result["passed"], text, result)
    if spec.wiring:
        import json

        from .api import INLINE_TRIAL
        from .wired_geometry import route_harness

        result = route_harness(
            root,
            spec.wiring,
            json.loads((root / "plan.json").read_text()),
            placements,
            details=not INLINE_TRIAL.get(),
        )
        status = result["summary"]
        detail = f"{status['swept']} cable branches. Travel {status['travel']}."
        if result["issues"]:
            detail += (
                " "
                + result["issues"][0]["code"]
                + " on "
                + ", ".join(result["issues"][0]["targets"])
            )
        elif status["conductor_mm"] is not None:
            detail += f" {status['conductor_mm']:.1f} mm cut, {status['loss_w']:.4f} W wiring loss."
        add("wiring", [], status["passed"], detail, status)
    report = {
        "version": "design-checks.v1",
        "spec": spec.model_dump(),
        "spec_sha256": digest(spec.model_dump()),
        "step_sha256": sha(root / "assembly.step"),
        "passed": all(i["passed"] for i in items),
        "checks": items,
    }
    save(root, "design-checks.json", report)
    return {
        **{k: report[k] for k in ("passed", "spec_sha256", "step_sha256")},
        "checks": [{k: v for k, v in item.items() if k != "measurements"} for item in items],
    }
