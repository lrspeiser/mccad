"""Discover stored robot revisions and derive a reviewable comparison setup."""

from pydantic import Field

from .cad_evidence import NativeCADSource, pin_cad
from .design_workflow import WorkflowProject
from .project_history import RevisionList, history
from .revisions import Sha
from .robot_compare import DriveSpec, RobotDesign, RobotModule


class RobotHistory(WorkflowProject):
    revision: Sha | None = None
    before: Sha | None = None
    limit: int = Field(default=8, ge=1, le=24)


def swerve_setup(pin, robot_id):
    """Only infer hardpoints after exact matching to the verified native generator."""
    from .payload import anchors
    from .swerve import OFFSET, Z, replay
    from .swerve_brief import SwerveInputs

    source = pin.record["source"]
    if not source.get("swerve"):
        return None
    _, trial = replay(
        SwerveInputs.model_validate(source["swerve"]),
        pin.record["plan"]["model"],
        source.get("swerve_candidate"),
    )
    p = trial.parameters
    x, y = p["width_mm"] / 2, p["depth_mm"] / 2
    module = None
    if cargo := p.get("payload"):
        module = RobotModule(
            members=sorted(k for k in pin.occurrences if k.startswith("cargo_")),
            seats=[f"cargo_post_{i}" for i in range(4)],
            target="cargo_reference",
            mount="belly",
            datum_mm=[x, y, Z],
            interface="cargo-" + str(anchors(cargo)[0]),
        )
    return RobotDesign(
        id=robot_id,
        source=NativeCADSource.model_validate(
            {k: v for k, v in pin.pin.items() if k != "model_sha256"}
        ),
        module=module,
        center_mm=[x, y, 0],
        track_mm=round(2 * (x - OFFSET), 3),
        wheelbase_mm=round(2 * (y - OFFSET), 3),
        drive=DriveSpec(extra_mass_per_corner_kg=2.2),
    ), p


def robot_inputs(request: RobotHistory) -> dict[str, object]:
    """List pinned candidate revisions. Return suggested robot_compare inputs for native swerve designs or occurrence names for manual interface mapping. Drive and corner mass are examples."""
    page = history(RevisionList.model_validate(request.model_dump()))
    for row in page["history"]:
        key = row["revision"]
        source = NativeCADSource(
            project=request.project, branch=request.branch, kind="native", revision=key
        )
        from .revisions import load

        if not load(source)["plan"]["placements"]:
            row["occurrences"] = 0
            continue
        pin = pin_cad(source)
        row["occurrences"] = len(pin.occurrences)
        if trial := swerve_setup(pin, "rev-" + key[:12]):
            robot, p = trial
            row["suggestion"] = robot.model_dump()
            label = f"{p['width_mm']:g} × {p['depth_mm']:g} mm frame"
            if cargo := p.get("payload"):
                label += f" · {cargo['post_mm']:g} mm posts"
            row["label"] = label
        else:
            row["source"] = source.model_dump()
            row["names"] = sorted(pin.occurrences)[:256]
    return page | {
        "assumptions": "Review each proposed drive and ground plane. Purchased wheel modules absent from native solids are modeled as 2.2 kg per corner. Supply measured constants when available."
    }
