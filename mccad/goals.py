"""Public goal tools. Use the same numerical routines from desktop chat, HTTP and MCP."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from pydantic import Field

from .api import outputs
from .assembly_edit import Handle
from .brief_checks import Contract
from .chat_iterations import DesignCheckpoint, checkpoint
from .experiments import upstream
from .goal_flow import DT, VERSION, diagnose, metrics, optimize, simulate
from .goal_model import (
    STAGES,
    Caps,
    Goal,
    GoalRequest,
    Mission,
    Stations,
    Storage,
    architectures,
    assemble,
    combinations,
    decompose,
    screen,
)
from .packages import publish_files, save
from .revisions import Write
from .validation import Strict

CandidateID = Annotated[str, Field(pattern=r"^[0-4][1-4](-[0-4][1-4]){3}$")]


class GoalRef(Strict):
    handle: Handle


class GoalChoice(GoalRef):
    candidate: CandidateID | None = None


class GoalPage(GoalRef):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=10, ge=1, le=40)


class GoalCross(GoalRef):
    first: CandidateID
    second: CandidateID
    inherit: list[str] = Field(min_length=1, max_length=3)


class GoalSweep(GoalChoice):
    deliver_seconds: list[Annotated[float, Field(gt=0, le=120, multiple_of=0.25)]] = Field(
        min_length=1, max_length=12
    )


class RevisionInputs(Strict):
    mission: Mission | None = None
    limits: Caps | None = None
    inlet: Stations | None = None
    storage: list[Storage] | None = Field(default=None, min_length=1, max_length=5)
    transfer: Stations | None = None
    outlet: Stations | None = None
    assumptions: list[str] | None = None
    evidence: list[str] | None = None
    gap_mm: float | None = None
    seed: int | None = None
    trials: int | None = None
    simulation_limit: int | None = None


class Reconsider(GoalRef):
    reason: str = Field(min_length=1, max_length=400)
    replace: RevisionInputs


def publish(req, summary, files, variant):
    parent = outputs() / "v2"
    parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=parent) as tmp:
        root = Path(tmp)
        save(root, "settings.json", req.model_dump())
        for name, data in files.items():
            save(root, name + ".json", data)
        return publish_files(
            root,
            {
                "variant": variant,
                "status": "review_only",
                "project": req.project,
                "branch": req.branch,
                "base": req.base,
                "summary": summary,
            },
        )


def load_goal(handle):
    meta, read = upstream(handle, {"goal-definition", "goal-optimization"})
    if meta["summary"]["model"] != VERSION:
        raise ValueError("Unsupported goal model revision")
    return meta, GoalRequest.model_validate(read("settings.json")), read


def selected(request):
    meta, req, _ = load_goal(request.handle)
    key = request.candidate or meta["summary"].get("decision")
    if not key:
        raise ValueError("Select an eligible candidate")
    indices = [(int(x), int(n)) for x, n in re.findall(r"(\d)(\d)", key)]
    try:
        row = assemble(req.study, indices)
    except IndexError as exc:
        raise ValueError("Unknown candidate in this study") from exc
    if row["rejected"]:
        raise ValueError("Candidate violates limits: " + ", ".join(row["rejected"]))
    return req, row


def goal_define(request: GoalRequest) -> dict[str, object]:
    """Pin an explicit flow objective, assumptions and candidate families without running trials."""
    return publish(
        request,
        {"model": VERSION, "count": combinations(request.study), "plan": decompose(request.study)},
        {},
        "goal-definition",
    )


def goal_decompose(request: GoalRef) -> dict[str, object]:
    """Break down a pinned goal into functions, options and verification needs."""
    _, req, _ = load_goal(request.handle)
    return decompose(req.study)


def system_model(request: GoalRef) -> dict[str, object]:
    """Inspect the exact editable inputs, units and finite buffer connections of a study."""
    _, req, _ = load_goal(request.handle)
    return {
        "settings": req.model_dump(),
        "path": list(STAGES),
        "buffers": ["storage.capacity", "mission.staging_slots"],
        "step_seconds": DT,
        "units": "seconds, items/s, stops/min, mm, W, kg and one consistent cost currency",
    }


def architecture_generate(request: GoalPage) -> dict[str, object]:
    """Page the complete module and lane cross product with all hard rejection reasons."""
    _, req, _ = load_goal(request.handle)
    rows = architectures(req.study)
    return {**screen(rows), "items": rows[request.offset : request.offset + request.limit]}


def architecture_combine(request: GoalCross) -> dict[str, object]:
    """Cross two candidates by taking named stages from the second. Recheck limits."""
    _, req, _ = load_goal(request.handle)
    if not set(request.inherit) < set(STAGES) or len(set(request.inherit)) != len(request.inherit):
        raise ValueError("Choose distinct inlet, storage, transfer or outlet stages")
    parents = {
        r["id"]: r for r in architectures(req.study) if r["id"] in (request.first, request.second)
    }
    if len(parents) != 2:
        raise ValueError("Select two different candidates in this study")
    parts = [
        parents[request.second if s in request.inherit else request.first]["parts"][s]
        for s in STAGES
    ]
    return assemble(req.study, [(p["index"], p["lanes"]) for p in parts])


def flow_analyze(request: GoalChoice) -> dict[str, object]:
    """Replay paired holdout trials and first-trial inventory for a candidate."""
    req, row = selected(request)
    g = req.study
    scores, stops, trace = simulate(g.mission, [row], g.seed, g.trials, partition=1, trace=True)
    return {
        "candidate": row,
        "holdout": metrics(scores[0], stops[0]),
        "columns": ["s", "accepted_input", "stored", "staged", "departed", "stops"],
        "trace": trace,
    }


def bottleneck_find(request: GoalChoice) -> dict[str, object]:
    """Run isolated capacity and stop interventions. Report ties or no detected leverage."""
    req, row = selected(request)
    return diagnose(req.study, row)[0]


def sensitivity_analyze(request: GoalSweep) -> dict[str, object]:
    """Sweep mission delivery time for one eligible design using the diagnostic scenarios."""
    req, row = selected(request)
    g = req.study
    cases = []
    for t in request.deliver_seconds:
        mission = Mission.model_validate({**g.mission.model_dump(), "deliver_s": t})
        s, j, _ = simulate(mission, [row], g.seed, g.trials, partition=2)
        cases.append({"deliver_s": t, "duration_s": mission.duration, **metrics(s[0], j[0])})
    return {"candidate": row["id"], "cases": cases}


def experiment_plan(request: GoalRef) -> dict[str, object]:
    """Return a reproducible test protocol, partitions, scoring rule and physical follow-ups."""
    meta, req, _ = load_goal(request.handle)
    g = req.study
    return {
        "version": VERSION,
        "seed": g.seed,
        "trials_per_design": g.trials,
        "partitions": {"search": 0, "holdout": 1, "diagnostic": 2},
        "rank_by": [
            g.mission.objective,
            "mean",
            "lower_decile",
            "lowest cost",
            "lowest mass",
            "id",
        ],
        "physical_checks": decompose(g)["decisions"],
        "interventions": meta["summary"].get("diagnosis"),
    }


def run(req, prior=None):
    summary, details = optimize(req.study)
    if prior:
        summary["revision"] = prior
    return publish(req, summary, details, "goal-optimization")


def design_optimize(request: GoalRequest) -> dict[str, object]:
    """Screen a discrete product flow design space, simulate a bounded subset, freeze finalists, retest and diagnose. Provisional only."""
    return run(request)


def decision_explain(request: GoalRef) -> dict[str, object]:
    """Show the pinned recommendation, independent retest, decision lineage and outstanding evidence."""
    meta, req, _ = load_goal(request.handle)
    return {"summary": meta["summary"], "plan": decompose(req.study), "run": meta["run"]}


def reconsider(request, *, base=None, use_current=False):
    meta, req, _ = load_goal(request.handle)
    patch = request.replace.model_dump(exclude_unset=True)
    data = req.study.model_dump()
    for k, v in patch.items():
        if v is None:
            continue
        if k in ("mission", "limits"):
            data[k].update(v)
        else:
            data[k] = v
    new = Goal.model_validate(data)
    if new == req.study and (not use_current or req.base == base):
        raise ValueError("Change at least one input or the pinned revision")
    changes = {
        k: {"before": v, "after": new.model_dump()[k]}
        for k, v in {**dict.fromkeys(new.model_dump()), **req.study.model_dump()}.items()
        if new.model_dump().get(k) != v
    }
    prior = {
        "source_run": meta["run"],
        "reason": request.reason,
        "changes": changes,
        "previous_decision": meta["summary"].get("decision"),
        "previous_finalist": next(iter(meta["summary"].get("finalists", [])), None),
        "previous_base": req.base,
        "previous_objective": req.study.mission.objective,
        "previous_mode": req.study.mission.mode,
    }
    return run(
        req.model_copy(update={"study": new, "base": base if use_current else req.base}), prior
    )


def decision_reconsider(request: Reconsider) -> dict[str, object]:
    """Patch selected mission or limit fields or replace full module lists, then rerun without modifying the prior study."""
    return reconsider(request)


def goal_layout(request: GoalChoice) -> dict[str, object]:
    """Build a review-only STEP and GLB of the selected module envelopes. No fabrication or automatic Apply."""
    req, row = selected(request)
    g = req.study
    graph = {"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}}
    x = 0.0
    for stage, p in row["parts"].items():
        length, width, height = p["size_mm"]
        graph["features"][stage] = {
            "op": "rectangle_extrude",
            "origin": [0, 0, 0],
            "size": [length, width],
            "height": height,
        }
        # Equivalent bulk density makes the CAD mass equal to the declared module budget.
        rho = p["mass_kg"] * 1e9 / (length * width * height)
        graph["parts"][stage] = {"body": stage, "density_kg_m3": min(100000, max(0.001, rho))}
        y = (row["totals"]["width_mm"] - width * p["lanes"] - g.gap_mm * (p["lanes"] - 1)) / 2
        for lane in range(p["lanes"]):
            graph["occurrences"][stage + "_" + str(lane + 1)] = {"part": stage, "origin": [x, y, 0]}
            y += width + g.gap_mm
        x += length + g.gap_mm
    checks = [
        {
            "kind": "span",
            "label": "Module envelope " + a,
            "axis": a,
            "minimum": row["totals"][k] - 0.01,
            "maximum": row["totals"][k] + 0.01,
        }
        for a, k in zip("xyz", ("length_mm", "width_mm", "height_mm"), strict=True)
    ]
    checks.append(
        {
            "kind": "external",
            "label": "Physical mechanisms and motion",
            "needed": "Only volume reservations. Verify actual parts, masses, interfaces and transport.",
        }
    )
    result = checkpoint(
        DesignCheckpoint(
            request=Write.model_validate(
                {
                    "project": req.project,
                    "branch": req.branch,
                    "base": req.base,
                    "key": "flow-" + request.handle.split(".")[0] + "-" + row["id"],
                    "metadata": {
                        "title": g.title + " · Module envelopes",
                        "intent": "Review-only packing study. Input mass budget only.",
                    },
                    "source": {"kind": "custom.v1", "graph": graph},
                }
            ),
            phase="placement",
            label="Space claim · " + row["id"] + " · concept only",
            checks=Contract.model_validate({"checks": checks}),
        )
    )
    return {
        **result,
        "candidate": row["id"],
        "study_run": request.handle.split(".")[0],
        "input_mass_kg": row["totals"]["mass_kg"],
        "scope": "Envelope density is illustrative and bounded by CAD limits. Use the input mass budget, never solid mass.",
    }


def goal_video(request: GoalRef) -> dict[str, object]:
    """Film frozen finalists, first holdout inventory and measured sensitivity as a signed MP4. Requires the tracking extra and ffmpeg."""
    from .goal_video import render

    meta, req, _ = load_goal(request.handle)
    if not meta["summary"].get("decision"):
        raise ValueError("Run an eligible optimization first")
    trial = flow_analyze(GoalChoice(handle=request.handle))
    row = meta["summary"]["finalists"][0]
    if row["holdout"] != trial["holdout"]:
        raise ValueError("This engine cannot reproduce the original retest. Rerun before filming.")
    with TemporaryDirectory(dir=outputs() / "v2") as tmp:
        root = Path(tmp)
        save(root, "replay.json", trial)
        info = render(meta["summary"], trial, root / "flow.mp4")
        return publish_files(
            root,
            {
                "status": "review_only",
                "variant": "goal-video",
                "project": req.project,
                "branch": req.branch,
                "summary": {
                    "film": info,
                    "source_run": meta["run"],
                    "candidate": row["id"],
                    "scope": "First retest replay of a discrete queue. No contact or hardware evidence.",
                },
            },
        )
