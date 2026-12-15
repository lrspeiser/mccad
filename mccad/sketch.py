"""Editable XY profiles and constraint diagnostics."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .revisions import Length, model_process
from .sketch_driver import SketchDriver, driven_path, solve_driver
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


ID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Coordinate = Annotated[float, Field(ge=-5000, le=5000)]


class Line(Strict):
    kind: Literal["line"]
    start: ID
    end: ID


class Arc(Strict):
    kind: Literal["arc"]
    start: ID
    via: ID
    end: ID


class Anchor(Strict):
    kind: Literal["x", "y"]
    point: ID
    value: Coordinate


class Offset(Strict):
    kind: Literal["dx", "dy"]
    first: ID
    second: ID
    value: Coordinate


class Alignment(Strict):
    kind: Literal["horizontal", "vertical", "coincident"]
    first: ID
    second: ID


class PathSketch(Strict):
    points: list[ID] = Field(min_length=2, max_length=64)
    segments: list[Annotated[Line | Arc, Field(discriminator="kind")]] = Field(
        min_length=2, max_length=64, description="One closed ordered loop with shared point IDs"
    )
    constraints: dict[ID, Annotated[Anchor | Offset | Alignment, Field(discriminator="kind")]] = (
        Field(default_factory=dict, max_length=256, description="Named constraints in mm")
    )


class ProfileLoop(Strict):
    profile: Literal["rectangle", "circle", "path"]
    constraints: list[Constraint] = Field(default_factory=list, max_length=24)
    path: PathSketch | None = None
    driver: SketchDriver | None = Field(
        default=None,
        description="Optional nonlinear path solver. Put all constraints here and keep path.constraints empty. To keep them editable store the returned driver in source.sketch_drivers by feature name.",
    )

    @model_validator(mode="after")
    def profile_fields(self):
        if self.driver and (not self.path or self.path.constraints):
            raise ValueError("Put all driven path constraints in driver.constraints")
        if self.profile == "path" and (self.path is None or self.constraints):
            raise ValueError("Path profiles need path points, segments and any constraints")
        if self.profile != "path" and self.path is not None:
            raise ValueError("Path fields require profile=path")
        return self


class SketchSolve(ProfileLoop):
    z: Length
    height: Length


def set_dimension(feature, name, millimetres):
    operation = feature.get("op")
    if operation == "sketch_extrude":
        relation = feature["path"]["constraints"].get(name)
        if relation is None or relation["kind"] not in {"x", "y", "dx", "dy"}:
            raise ValueError(f"SKETCH_DIMENSION: {name} is not a named length")
        relation["value"] = millimetres
        return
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
    if request.driver:
        result = solve_driver(request.path.points, request.driver)
        if result["status"] != "solved":
            return result
        path = driven_path(request.path.model_dump(), result)
        compiled = model_process(
            {"path": path, "z": request.z.mm(), "height": request.height.mm()}, "--solve-sketch"
        )
        if compiled["status"] != "solved":
            return compiled
        return compiled | result | {"driver": request.driver.model_dump()}
    if request.path is not None:
        return model_process(
            {"path": request.path.model_dump(), "z": request.z.mm(), "height": request.height.mm()},
            "--solve-sketch",
        )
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
