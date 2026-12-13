"""Revision-pinned, affine worst-case and statistical tolerance stacks."""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .api import outputs
from .cad_evidence import CADSource, pin_cad
from .metrology import GeometryMeasure, Measurement, Operand, stage_measurements
from .packages import publish, publish_files, save
from .revisions import FeatureID
from .study import digest
from .tolerance_math import statistical_model
from .validation import Strict

Length = Annotated[float, Field(ge=-1e6, le=1e6)]
EvidenceNote = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=480)
]


class ToleranceEvidence(Strict):
    kind: Literal["drawing", "vendor", "process", "inspection", "assumption"]
    record: EvidenceNote


class SpecifiedNominal(Strict):
    basis: Literal["specified"]
    nominal_mm: Length
    evidence: ToleranceEvidence


class CADNominal(Strict):
    basis: Literal["cad"]
    metric: Literal["distance", "axis_offset", "radius", "diameter", "span"]
    first: Operand
    second: Operand | None = None
    axis: Literal["x", "y", "z"] | None = None

    @model_validator(mode="after")
    def components(self):
        if (self.axis is not None) != (self.metric == "span"):
            raise ValueError("Give an assembly axis for a span")
        if (self.second is not None) != (self.metric in {"distance", "axis_offset"}):
            raise ValueError("Give a second operand for distance or axis offset")
        return self

    def measurement(self, name):
        metric = {"diameter": "radius", "span": "bounds"}.get(self.metric, self.metric)
        return Measurement(id=name, metric=metric, first=self.first, second=self.second)

    def value(self, row):
        if self.metric == "span":
            return row["size_mm"]["xyz".index(self.axis)]
        if self.metric == "diameter":
            return row["diameter_mm"]
        return row["value"]


class NormalProcess(Strict):
    distribution: Literal["normal"]
    mean_offset_mm: Annotated[float, Field(ge=-1000, le=1000)]
    sigma_mm: Annotated[float, Field(ge=1e-9, le=1000)]
    evidence: ToleranceEvidence


class UniformProcess(Strict):
    distribution: Literal["uniform"]
    evidence: ToleranceEvidence


class TriangularProcess(Strict):
    distribution: Literal["triangular"]
    mode_offset_mm: Annotated[float, Field(ge=-1000, le=1000)]
    evidence: ToleranceEvidence


class ToleranceQuantity(Strict):
    id: FeatureID
    nominal: Annotated[CADNominal | SpecifiedNominal, Field(discriminator="basis")]
    lower_offset_mm: Annotated[float, Field(ge=-1000, le=0)]
    upper_offset_mm: Annotated[float, Field(ge=0, le=1000)]
    tolerance_evidence: ToleranceEvidence
    process: (
        Annotated[
            NormalProcess | UniformProcess | TriangularProcess, Field(discriminator="distribution")
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def distribution_range(self):
        if self.process is not None and self.lower_offset_mm == self.upper_offset_mm:
            raise ValueError("A fixed quantity cannot have a varying process model")
        if isinstance(self.process, TriangularProcess) and not (
            self.lower_offset_mm <= self.process.mode_offset_mm <= self.upper_offset_mm
        ):
            raise ValueError("The triangular mode must be within the declared offsets")
        return self


class ToleranceStack(Strict):
    id: FeatureID
    coefficients: dict[FeatureID, Annotated[float, Field(ge=-1000, le=1000)]] = Field(
        min_length=1, max_length=24
    )
    constant_mm: Length = 0
    min_mm: Length | None = None
    max_mm: Length | None = None

    @model_validator(mode="after")
    def acceptance(self):
        if not all(self.coefficients.values()):
            raise ValueError("Remove zero coefficients from the dimension chain")
        if self.min_mm is None and self.max_mm is None:
            raise ValueError("Specify at least one functional limit")
        if self.min_mm is not None and self.max_mm is not None and self.min_mm > self.max_mm:
            raise ValueError("Specify ordered functional limits")
        return self


class ToleranceCorrelation(Strict):
    first: FeatureID
    second: FeatureID
    rho: Annotated[float, Field(ge=-1, le=1)]
    evidence: ToleranceEvidence

    @model_validator(mode="after")
    def pair(self):
        if self.first == self.second:
            raise ValueError("ToleranceCorrelation pairs must name two different quantities")
        return self


class ToleranceStatistics(Strict):
    dependence: Literal["independent", "correlated_normal"]
    correlations: list[ToleranceCorrelation] = Field(default_factory=list, max_length=276)
    seed: int = Field(default=2026, ge=0, le=2**32 - 1)
    samples: int = Field(default=30_000, ge=1000, le=100_000)

    @model_validator(mode="after")
    def edges(self):
        if bool(self.correlations) != (self.dependence == "correlated_normal"):
            raise ValueError("Provide explicit pairs for correlated normal inputs")
        keys = {frozenset((row.first, row.second)) for row in self.correlations}
        if len(keys) != len(self.correlations):
            raise ValueError("Specify each correlation pair once")
        return self


class ToleranceEvaluate(Strict):
    source: CADSource
    quantities: list[ToleranceQuantity] = Field(min_length=1, max_length=24)
    stacks: list[ToleranceStack] = Field(min_length=1, max_length=12)
    statistics: ToleranceStatistics | None = None
    publish: bool = True

    @model_validator(mode="after")
    def relationships(self):
        known = {entry.id: entry for entry in self.quantities}
        if len(known) != len(self.quantities) or len({row.id for row in self.stacks}) != len(
            self.stacks
        ):
            raise ValueError("Use unique quantity and stack IDs")
        used = {name for row in self.stacks for name in row.coefficients}
        if used != known.keys():
            raise ValueError(
                "Each stack coefficient must name a supplied quantity and each quantity must be used"
            )
        if config := self.statistics:
            variable = {
                q.id: q.process for q in self.quantities if q.lower_offset_mm != q.upper_offset_mm
            }
            if any(model is None for model in variable.values()):
                raise ValueError(
                    "Specify a process distribution for each varying statistical quantity"
                )
            if config.dependence == "correlated_normal":
                if any(not isinstance(model, NormalProcess) for model in variable.values()):
                    raise ValueError("Correlated inputs require normal process distributions")
                for row in config.correlations:
                    if row.first not in variable or row.second not in variable:
                        raise ValueError("Correlations must reference varying quantities")
        return self


def decimal(value):
    return Decimal(str(value))


def margin(value_lo, value_hi, bounds):
    lower, upper = bounds
    candidates = [
        v
        for v in (
            value_lo - lower if lower is not None else None,
            upper - value_hi if upper is not None else None,
        )
        if v is not None
    ]
    result = min(candidates)
    return {"passed": result >= 0, "margin_mm": float(result)}


def evaluate_stack(stack, quantities, nominals):
    nominal = decimal(stack.constant_mm)
    lower = upper = Decimal(0)
    sensitivity = []
    for name, multiplier in stack.coefficients.items():
        spec, coefficient = quantities[name], decimal(multiplier)
        low, high = decimal(spec.lower_offset_mm), decimal(spec.upper_offset_mm)
        at_min, at_max = (low, high) if coefficient > 0 else (high, low)
        nominal += coefficient * decimal(nominals[name])
        lower += coefficient * at_min
        upper += coefficient * at_max
        sensitivity.append(
            {
                "quantity": name,
                "coefficient": multiplier,
                "span_mm": float(abs(coefficient) * (high - low)),
                "offset_at_min_mm": float(at_min),
                "offset_at_max_mm": float(at_max),
            }
        )
    minimum, maximum = nominal + lower, nominal + upper
    limits = tuple(
        decimal(value) if value is not None else None for value in (stack.min_mm, stack.max_mm)
    )
    return {
        "id": stack.id,
        "nominal_mm": float(nominal),
        "constant_mm": stack.constant_mm,
        "limits": {"min_mm": stack.min_mm, "max_mm": stack.max_mm},
        "nominal_check": margin(nominal, nominal, limits),
        "worst_case": {
            "min_mm": float(minimum),
            "max_mm": float(maximum),
            **margin(minimum, maximum, limits),
        },
        "sensitivity": sorted(sensitivity, key=lambda row: (-row["span_mm"], row["quantity"])),
    }


def tolerance_evaluate(request: ToleranceEvaluate):
    pinned = pin_cad(request.source)
    by_id = {quantity.id: quantity for quantity in request.quantities}
    stats = (
        statistical_model(request.quantities, request.statistics) if request.statistics else None
    )
    checks = [
        quantity.nominal.measurement(quantity.id)
        for quantity in request.quantities
        if isinstance(quantity.nominal, CADNominal)
    ]

    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as stage:
        root = Path(stage)
        geometry, built = None, None
        if checks:
            built, geometry = stage_measurements(
                root,
                pinned,
                GeometryMeasure(
                    source=request.source,
                    checks=checks,
                    publish=request.publish,
                ),
            )
        elif request.publish:
            built = pinned.stage(root, viewer=True)
        measured = {row["id"]: row for row in geometry["measurements"]} if geometry else {}
        nominals = {
            q.id: q.nominal.value(measured[q.id]) if q.id in measured else q.nominal.nominal_mm
            for q in request.quantities
        }
        stacks = [evaluate_stack(stack, by_id, nominals) for stack in request.stacks]
        if stats:
            for row, stack in zip(stacks, request.stacks, strict=True):
                row["statistics"] = stats.evaluate(stack, row["nominal_mm"])
        definition = request.model_dump(mode="json")
        failures = sum(not row["worst_case"]["passed"] for row in stacks)
        report = {
            "schema": "mccad.tolerance.v1",
            "source": pinned.pin,
            "definition_sha256": digest(definition),
            "length_unit": "mm",
            "model": "affine_dimension_chain",
            "statistics_spec": definition["statistics"],
            "quantities": [
                q.model_dump(mode="json")
                | {"nominal_mm": nominals[q.id], "measurement": measured.get(q.id)}
                for q in request.quantities
            ],
            "stack_checks": stacks,
            "worst_case_checks_passed": failures == 0,
            "geometry_step_sha256": geometry["step_sha256"] if geometry else None,
        }
        if not request.publish:
            return report
        save(root, "tolerance-definition.json", definition)
        save(root, "tolerance-review.json", report)
        built.update(
            status="tolerance_review",
            tolerance_review={
                "stacks": len(stacks),
                "failed": failures,
                "definition_sha256": report["definition_sha256"],
            },
        )
        if failures:
            built.setdefault("warnings", []).append("TOLERANCE_LIMIT")
        bundle = (
            publish(root, pinned.record, built) if pinned.record else publish_files(root, built)
        )
        return report | {"bundle": bundle}
