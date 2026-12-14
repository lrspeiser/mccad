"""Typed commands for part connectors and native assembly mates."""

from typing import Annotated, Literal

from pydantic import Field

from .project_intent import Name
from .validation import Strict

Vector = Annotated[list[float], Field(min_length=3, max_length=3)]
Rotation = Annotated[list[Vector], Field(min_length=3, max_length=3)]


class Connector(Strict):
    origin: Vector
    rotation: Rotation | None = Field(default=None, exclude_if=lambda value: value is None)


class Endpoint(Strict):
    occurrence: Name
    connector: Name


class Coordinate(Strict):
    value: float
    limits: Annotated[list[float], Field(min_length=2, max_length=2)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class Fixed(Strict):
    kind: Literal["fixed"]


class Hinge(Strict):
    kind: Literal["hinge"]
    angle: Coordinate


class Slider(Strict):
    kind: Literal["slider"]
    axial: Coordinate


class Concentric(Strict):
    kind: Literal["concentric"]
    angle: Coordinate
    axial: Coordinate


class Planar(Strict):
    kind: Literal["planar"]
    x: Coordinate
    y: Coordinate
    angle: Coordinate


class Mate(Strict):
    parent: Endpoint
    child: Endpoint
    joint: Annotated[Fixed | Hinge | Slider | Concentric | Planar, Field(discriminator="kind")]
    check_only: bool = False


class AssemblyOp(Strict):
    id: Name


class SetConnector(AssemblyOp):
    op: Literal["assembly.connector.set"]
    part: Name
    value: Connector


class PlaceFrame(AssemblyOp):
    op: Literal["assembly.frame.place"]
    origin_mm: Vector
    rotation: Rotation | None = None


class SetMate(AssemblyOp):
    op: Literal["assembly.mate.set"]
    value: Mate


class DriveMate(AssemblyOp):
    op: Literal["assembly.mate.drive"]
    values: dict[Literal["x", "y", "angle", "axial"], float] = Field(min_length=1, max_length=3)


class RemoveMate(AssemblyOp):
    op: Literal["assembly.mate.remove"]


def update_assembly_graph(graph, action):
    if isinstance(action, PlaceFrame):
        frame = graph.get("frames", {}).get(action.id)
        if frame is None:
            raise ValueError(f"FRAME_UNKNOWN: {action.id}")
        frame["origin"] = action.origin_mm
        if action.rotation is not None:
            frame["rotation"] = action.rotation
        return
    if isinstance(action, SetConnector):
        parts = graph["parts"]
        if action.part not in parts:
            raise ValueError(f"MATE_PART: unknown part {action.part}")
        parts[action.part].setdefault("connectors", {})[action.id] = action.value.model_dump()
        return

    mates = graph.setdefault("mates", {})
    if isinstance(action, SetMate):
        mates[action.id] = action.value.model_dump()
    elif action.id not in mates:
        raise ValueError(f"MATE_UNKNOWN: {action.id}")
    elif isinstance(action, RemoveMate):
        del mates[action.id]
    else:
        joint = mates[action.id]["joint"]
        for coordinate, value in action.values.items():
            if coordinate not in joint:
                raise ValueError(f"MATE_COORDINATE: {action.id} has no {coordinate} coordinate")
            joint[coordinate]["value"] = value


def allow_free_placement(graph, occurrence):
    for name, mate in graph.get("mates", {}).items():
        if not mate.get("check_only") and mate["child"]["occurrence"] == occurrence:
            raise ValueError(f"MATED_OCCURRENCE: {occurrence} is driven by {name}; edit its mate")
