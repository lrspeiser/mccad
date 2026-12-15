"""Bounded Cartesian design studies over supplied native feature graphs."""

import json
from itertools import product
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .formed_dimensions import update
from .material_data import MaterialPlan
from .requirements import Candidate, Check, Requirement
from .revisions import Custom, FeatureDimension, FeatureID, allow_free_placement
from .sketch import set_dimension
from .sketch_driver import SketchDriver, drive_dimension
from .validation import Strict

ValueMM = Annotated[float, Field(ge=-5000, le=5000, multiple_of=0.001)]


class AxisTarget(Strict):
    op: Literal["sketch.dimension", "feature.dimension", "placement"]
    id: FeatureID
    dimension: FeatureID
    section: int | None = Field(default=None, ge=1, le=12)


class LinkedTarget(AxisTarget):
    mirror: bool = False
    offset_mm: ValueMM = 0


class DesignAxis(AxisTarget):
    linked: list[LinkedTarget] = Field(
        default_factory=list,
        max_length=16,
        exclude_if=lambda x: not x,
        description="Drive additional targets from this value, optionally negating before adding an offset in mm.",
    )
    values_mm: list[ValueMM] = Field(min_length=1, max_length=512)
    target_mm: ValueMM
    scale_mm: float = Field(
        ge=0.001, le=10000, description="Deviation in mm that incurs one unit of target error."
    )


class PairGap(Strict):
    first: FeatureID
    second: FeatureID
    minimum_mm: float = Field(ge=0, le=10000)


class NativeGrid(Requirement):
    kind: Literal["native_grid.v1"]
    templates: dict[FeatureID, Custom] = Field(
        min_length=1,
        max_length=20,
        description="Named architectures in mm with the same editable feature or occurrence IDs for all varied dimensions.",
    )
    axes: list[DesignAxis] = Field(min_length=1, max_length=12)
    gaps: list[PairGap] = Field(default_factory=list, max_length=32)
    materials: dict[FeatureID, MaterialPlan] = Field(
        default_factory=dict,
        exclude_if=lambda x: not x,
        description="Per-template material locks, keyed by architecture, for every part. Without a lock mass uses nominal graph density and cannot satisfy a brief mass requirement.",
    )
    preferred_wall_mm: float | None = Field(
        default=None,
        gt=0,
        le=5000,
        exclude_if=lambda x: x is None,
        description="Include shortfall below this preferred minimum wall on the verified frontier. Hard profile minimums still apply.",
    )
    rank_by: Literal["target_error", "mass_g"] = "target_error"
    objectives = ("target_error",)
    architecture_key = "template"
    limitations = (
        "Screening ranks normalized distance from dimension targets only. Mass, collision and explicit nominal pair gaps are measured on CAD trials. Free placements are local to the occurrence frame. No inferred connections, strength or tolerance qualification.",
    )

    def targets(self):
        for axis in self.axes:
            yield axis
            yield from axis.linked

    def assignments(self, values):
        for axis, value in zip(self.axes, values, strict=True):
            yield axis, value
            for other in axis.linked:
                mapped = round(other.offset_mm + (-value if other.mirror else value), 3)
                if abs(mapped) > 5000:
                    raise ValueError("Linked target exceeds +/- 5 m")
                yield other, mapped

    @model_validator(mode="after")
    def consistent(self):
        keys = set()
        for a in self.targets():
            key = (a.op, a.id, a.dimension, a.section)
            if key in keys or (
                isinstance(a, DesignAxis) and len(set(a.values_mm)) != len(a.values_mm)
            ):
                raise ValueError("Grid axes and values must be unique")
            if a.op != "feature.dimension" and a.section is not None:
                raise ValueError("Section numbers apply to formed features only")
            keys.add(key)
        if self.materials and self.materials.keys() != self.templates.keys():
            raise ValueError("Provide material assignments for every architecture or omit them all")
        for key, t in self.templates.items():
            if self.preferred_wall_mm is not None and not t.profile_rules:
                raise ValueError("Wall scoring requires profile rules on every template")
            if not all(
                isinstance(t.graph.get(k), dict)
                and t.graph[k]
                and all(isinstance(row, dict) for row in t.graph[k].values())
                for k in ("occurrences", "features", "parts")
            ):
                raise ValueError("Supply a native graph with features, parts and occurrences")
            if key in self.materials and set(self.materials[key].parts) != set(t.graph["parts"]):
                raise ValueError("Assign exactly one material to every part")

            if t.graph.get("unit") != "mm" or t.swerve or t.swerve_candidate:
                raise ValueError(
                    "Use standalone native templates in mm. Keep fitted bases in their qualified design family"
                )
            parts = t.graph.get("occurrences")
            for gap in self.gaps:
                if gap.first == gap.second or gap.first not in parts or gap.second not in parts:
                    raise ValueError("Each clearance needs two different occurrence IDs")
            for a in self.targets():
                if a.op == "placement":
                    if a.dimension not in ("x", "y", "z") or a.id not in parts:
                        raise ValueError("Select an occurrence axis x, y or z")
                elif a.id not in t.graph["features"]:
                    raise ValueError("A varied feature is missing from a template")
        return self

    def candidates(self):
        # Interleave architectures even when the screening limit cuts a grid short.
        for values in product(*(a.values_mm for a in self.axes)):
            error = sum(
                abs(x - a.target_mm) / a.scale_mm for a, x in zip(self.axes, values, strict=True)
            )
            for key in sorted(self.templates):
                yield Candidate({"template": key, "values_mm": list(values)}, [], (error,))

    def source(self, trial):
        source = self.templates[trial.parameters["template"]].model_copy(deep=True)
        g = source.graph
        for a, x in self.assignments(trial.parameters["values_mm"]):
            if a.op == "placement":
                allow_free_placement(g, a.id)
                occurrence = g["occurrences"][a.id]
                occurrence.setdefault("origin", [0, 0, 0])["xyz".index(a.dimension)] = x
            elif a.op == "sketch.dimension":
                if driver := source.sketch_drivers.get(a.id):
                    data = driver.model_dump()
                    drive_dimension(data, a.dimension, x)
                    source.sketch_drivers[a.id] = SketchDriver.model_validate(data)
                else:
                    set_dimension(g["features"][a.id], a.dimension, x)
            else:
                op = FeatureDimension(
                    op=a.op,
                    id=a.id,
                    dimension=a.dimension,
                    section=a.section,
                    value={"value": x, "unit": "mm"},
                )
                update(g["features"][a.id], op)
        return source

    def verify(self, root, trial, built):
        walls = [
            Check(f"wall_mm.{key}", wall["limiting"]["mm"], wall["min_wall_mm"], True)
            for key, wall in built.get("profile_walls", {}).items()
        ]
        if not self.gaps:
            return walls
        return walls + [
            Check(f"gap_mm.{g.first}.{g.second}", distance, g.minimum_mm, True)
            for g, distance in zip(self.gaps, measured_gaps(root, self.gaps), strict=True)
        ]


def measured_gaps(root, pairs):
    """Measure the exported parts in their exact compiled world poses."""
    import cadquery as cq

    from .solids import location

    plan = json.loads((root / "plan.json").read_bytes())
    bodies = {}

    def body(name):
        if name not in bodies:
            if name not in plan["model"]["occurrences"]:
                raise ValueError(f"No occurrence named {name}")
            part = plan["model"]["occurrences"][name]["part"]
            shape = cq.importers.importStep(str(root / f"part-{part}.step")).val()
            if not shape.isValid() or len(shape.Solids()) != 1:
                raise ValueError("Gap requires a single valid solid per occurrence")
            bodies[name] = shape.moved(location(plan["placements"][name]))
        return bodies[name]

    return [body(g.first).distance(body(g.second)) for g in pairs]


def trial_intent(definition, parameters):
    """Preserve the pinned project's dependencies in the worker and on promotion."""
    from .project_intent import ProjectIntent, Quantity
    from .revisions import Read, read

    grid = definition.requirement
    if not isinstance(grid, NativeGrid):
        return None
    record = (
        read(Read(project=definition.project, branch=definition.branch, revision=definition.base))
        if definition.base
        else {}
    )
    if record.get("source", {}).get("swerve"):
        raise ValueError("Use a fitted study for a fitted base to retain engineering checks")
    if not grid.materials and not record.get("metadata"):
        return None
    intent = ProjectIntent.model_validate(record.get("metadata") or {})
    key = parameters["template"]
    if key in grid.materials:
        intent.materials = grid.materials[key]
    if intent.materials and set(intent.materials.parts) != set(grid.templates[key].graph["parts"]):
        raise ValueError("Provide complete material locks for each architecture")
    by_target = {
        binding.target: binding.parameter for binding in intent.parameter_bindings.values()
    }
    updated = set()
    for a, value in grid.assignments(parameters["values_mm"]):
        param = by_target.get((a.op, a.id, a.dimension, a.section))
        if not param:
            continue
        if param in updated or intent.parameters[param].family != "mm":
            raise ValueError("Use one study axis for each shared length parameter")
        updated.add(param)
        quantity = Quantity(value=value, unit="mm")
        if intent.active_configuration is not None:
            intent.configurations[intent.active_configuration].overrides[param] = quantity
        else:
            intent.parameters[param] = quantity
    return intent
