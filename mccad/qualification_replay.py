"""Serve a reproducible simulation and its CAD-linked trace to an agent."""

from typing import Literal

from pydantic import Field, model_validator

from .assembly_edit import Digest, installed
from .imports import home
from .mixtape_pin import SOURCE
from .packages import save
from .qualification import publish
from .revisions import Missing
from .transport_contact import TransportTrial, simulate, stability
from .tray_calibration import Trial, converged, run_trial
from .validation import Strict


class Replay(Strict):
    source: Digest
    seed: int = Field(ge=0, le=2**31 - 1)
    case: Literal["discharge", "abrupt_stop", "retention", "transport"] = "abrupt_stop"
    sliding: float = Field(default=0.55, ge=0.05, le=1.3)
    rolling_m: float = Field(default=0.004, ge=0, le=0.02)
    transport: TransportTrial | None = None

    @model_validator(mode="after")
    def check_transport(self):
        if self.transport is not None and (
            self.case != "transport" or self.transport.seed != self.seed
        ):
            raise ValueError("transport parameters require the transport case with the same seed")
        return self


def replay(request):
    if request.source != SOURCE or not (home(request.source) / "source.handle").is_file():
        raise Missing("Install the pinned Mixtape STEP to replay this study")
    if request.case == "transport":
        return transport_replay(request)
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


def transport_replay(request):
    tree = installed(request.source)
    case = request.transport or TransportTrial(seed=request.seed)

    def persist(root):
        trace, xml = simulate(tree, case, facets=16, record=True)
        fine, fine_xml = simulate(tree, case, timestep=0.0005, facets=48)
        result = stability(trace, fine)
        save(root, "request.json", request.model_dump(mode="json"))
        save(root, "trace.json", trace)
        save(root, "stability.json", result)
        save(root, "contact-geometry.json", trace["contact_geometry"])
        (root / "model.xml").write_text(xml)
        (root / "model-fine.xml").write_text(fine_xml)
        return {
            "source": request.source,
            "case_sha256": trace["case_sha256"],
            "model_sha256": trace["model_sha256"],
            "final": trace["final"],
            "worst_contact": trace["worst_contact"],
            "stability": result,
            "scope": trace["scope"],
        }

    return publish("mixtape-transport-replay", persist)
