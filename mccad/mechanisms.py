"""Transport-independent contracts for analytical, name-free mechanism recognition."""

from typing import Literal

from pydantic import Field

from .assembly_edit import Digest, Handle
from .experiments import experiment, upstream
from .validation import Strict

Kind = Literal["parallel_row", "parallel_path", "coaxial_stack", "shaft_in_bore", "sphere_ring"]


class MechanismScan(Strict):
    source: Digest
    min_aspect: float = Field(
        default=2.5, ge=1, le=100, description="Minimum length / diameter for a long roller or rod"
    )
    similarity: float = Field(
        default=0.05,
        gt=0,
        le=0.2,
        description="Relative tolerance for repeated diameters and spans",
    )
    max_pitch_ratio: float = Field(
        default=5.0, ge=1, le=15, description="Maximum consecutive center pitch / diameter"
    )
    fit_ratio: float = Field(
        default=0.025,
        ge=0,
        le=0.1,
        description="Maximum diametral clearance / shaft diameter for coaxial fits",
    )


class MechanismQuery(Strict):
    handle: Handle
    kind: Kind | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=10, ge=1, le=50)


class MechanismMovie(Strict):
    handle: Handle
    groups: list[int] = Field(
        min_length=1,
        max_length=6,
        description="One to six zero-based candidate IDs returned by mechanism_review",
    )


def mechanism_recognize(request: MechanismScan) -> dict[str, object]:
    """Discover parallel rod or roller rows, coaxial stacks, fitted shafts and sphere rings from installed CAD alone. No label or rate inference. Use mechanism_review and mechanism_video with the returned handle."""
    return experiment(request, "mechanism-recognition")


def mechanism_review(request: MechanismQuery) -> dict[str, object]:
    """Page the matched geometry, measured clearances and alternative explanations from a signed mechanism_recognize run."""
    meta, read = upstream(request.handle, {"mechanism-recognition"})
    items = read("mechanisms.json")
    if request.kind:
        items = [g for g in items if g["kind"] == request.kind]
    return {
        "summary": meta["summary"],
        "matches": len(items),
        "items": items[request.offset : request.offset + request.limit],
    }


def mechanism_video(request: MechanismMovie) -> dict[str, object]:
    """Render measured geometry for selected mechanism IDs as an MP4 with an isolated, anonymized assembly GLB. No simulated motion. Requires tracking extra and ffmpeg."""
    if len(set(request.groups)) != len(request.groups) or min(request.groups) < 0:
        raise ValueError("Choose distinct, nonnegative candidate IDs")
    return experiment(request, "mechanism-video")
