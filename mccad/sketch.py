"""Dimensioned XY profiles that can be edited without replacing the feature."""

from typing import Literal

from pydantic import Field

from .revisions import Length
from .validation import Strict

DimensionName = Literal["x", "y", "width", "depth", "radius"]
LOCATION = {"x": ("origin", 0), "y": ("origin", 1)}
PROFILES = {
    "rectangle": ("rectangle_extrude", LOCATION | {"width": ("size", 0), "depth": ("size", 1)}),
    "circle": ("cylinder", LOCATION | {"radius": ("radius", None)}),
}


class Constraint(Strict):
    dimension: DimensionName
    value: Length


class SketchSolve(Strict):
    profile: Literal["rectangle", "circle"]
    constraints: list[Constraint] = Field(default_factory=list, max_length=24)
    z: Length
    height: Length


def set_dimension(feature, name, millimetres):
    operation = feature.get("op")
    locations = next((fields for kind, fields in PROFILES.values() if kind == operation), {})
    if name not in locations:
        raise ValueError(f"SKETCH_DIMENSION: {name} cannot be set on {operation}")
    field, index = locations[name]
    if index is None:
        feature[field] = millimetres
    else:
        vector = feature.get(field)
        if not isinstance(vector, list) or len(vector) <= index:
            raise ValueError(f"SKETCH_DIMENSION: invalid feature {field}")
        vector[index] = millimetres


def solve(request: SketchSolve):
    operation, locations = PROFILES[request.profile]
    values = {}
    conflicts = []
    for index, constraint in enumerate(request.constraints):
        name = constraint.dimension
        value = constraint.value.mm()
        if name not in locations:
            raise ValueError(f"SKETCH_DIMENSION: {name} cannot be used on {request.profile}")
        if name not in LOCATION and value <= 0:
            raise ValueError(f"SKETCH_DIMENSION: {name} must be positive")
        first_value, first_index = values.setdefault(name, (value, index))
        if value != first_value:
            conflicts.append({"dimension": name, "constraints": [first_index, index]})
    missing = [name for name in locations if name not in values]
    result = {
        "degrees_of_freedom": len(missing),
        "free_dimensions": missing,
        "conflicts": conflicts,
    }
    if conflicts or missing:
        return dict(result, status="inconsistent" if conflicts else "underconstrained")
    z, height = request.z.mm(), request.height.mm()
    if height <= 0:
        raise ValueError("SKETCH_DIMENSION: extrusion height must be positive")
    feature = {"op": operation, "origin": [0, 0, z], "height": height}
    if request.profile == "rectangle":
        feature["size"] = [0, 0]
    for name, (value, _) in values.items():
        set_dimension(feature, name, value)
    return dict(result, status="solved", feature=feature, units="mm")
