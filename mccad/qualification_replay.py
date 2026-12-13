"""Serve a reproducible simulation and its CAD-linked trace to an agent."""

from typing import Literal

from pydantic import Field

from .assembly_edit import Digest
from .imports import home
from .mixtape_pin import SOURCE
from .packages import save
from .qualification import publish
from .revisions import Missing
from .tray_calibration import Trial, converged, run_trial
from .validation import Strict


class Replay(Strict):
    source: Digest
    seed: int = Field(ge=0, le=2**31 - 1)
    case: Literal["discharge", "abrupt_stop", "retention"] = "abrupt_stop"
    sliding: float = Field(default=0.55, ge=0.05, le=1.3)
    rolling_m: float = Field(default=0.004, ge=0, le=0.02)


def replay(request):
    if request.source != SOURCE or not (home(request.source) / "source.handle").is_file():
        raise Missing("Install the pinned Mixtape STEP to replay this tray study")
    trial = Trial(
        request.seed,
        request.sliding,
        request.rolling_m,
        stop=request.case != "discharge",
        gate_opens=request.case != "retention",
    )

    def build(root):
        coarse, model = run_trial(trial, trace=True)
        fine, fine_model = run_trial(trial, timestep=0.0005)
        save(root, "request.json", request.model_dump(mode="json"))
        save(root, "trace.json", coarse)
        save(root, "timestep-check.json", converged(coarse, fine))
        (root / "model.xml").write_text(model)
        (root / "model-fine.xml").write_text(fine_model)
        return {k: v for k, v in coarse.items() if k != "frames"} | {"source": request.source}

    return publish("mixtape-tray-replay", build)
