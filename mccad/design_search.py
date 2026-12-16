"""Pinned studies, explainable screening and exact candidate verification."""

import json
import math
import multiprocessing
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, TypeAdapter, model_validator

from .api import outputs, worker
from .assembly_edit import Handle
from .change import preview
from .delivery import signed_bytes
from .native_grid import NativeGrid, trial_intent
from .packages import publish_files, save, verified_manifest
from .requirements import Candidate, Check
from .revisions import Branch, Project, Sha, Source, Write, ledger, require_head, sign
from .study import digest
from .study_pareto import cpu_frontier, metal_frontier, metal_runtime
from .synthesis import RequirementInput, verify_trial
from .validation import Strict

CandidateID = Annotated[str, Field(pattern=r"^[a-f0-9]{24}$")]
MAX_CANDIDATES = 16_384
MAX_TRIALS = 1024
MAX_WORKERS = 6


class StudyDefinition(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha | None = None
    requirement: Annotated[RequirementInput | NativeGrid, Field(discriminator="kind")]
    screen_budget: int = Field(default=4096, ge=1, le=MAX_CANDIDATES)
    trial_budget: int = Field(default=3, ge=1, le=MAX_TRIALS)
    parallel_trials: int = Field(default=2, ge=1, le=MAX_WORKERS)
    time_budget_s: int = Field(default=300, ge=1, le=1800)
    seed: int = Field(default=13, ge=0, le=2**32 - 1)
    strategy: Literal["ranked", "diverse", "uniform", "coverage"] = "ranked"
    pareto_backend: Literal["cpu", "metal"] = "cpu"
    objectives: list[str] | None = Field(default=None, min_length=1, max_length=8)

    @model_validator(mode="after")
    def available_objectives(self):
        if self.objectives and (
            len(set(self.objectives)) != len(self.objectives)
            or set(self.objectives) - set(self.requirement.objectives)
        ):
            raise ValueError("Choose distinct objectives supported by the requirement")
        return self


class StudyPage(Strict):
    handle: Handle
    offset: int = Field(default=0, ge=0, le=MAX_CANDIDATES)
    limit: int = Field(default=25, ge=1, le=100)
    view: Literal["all", "pareto", "verified", "rejected", "verified_frontier"] = "all"


class MaterializeCandidate(Strict):
    handle: Handle
    candidate: CandidateID


def handles(link):
    run, checksum = link["run"], link["manifest_sha256"]
    return run + "." + sign(run + ":" + checksum)


def linked(handle, status=None):
    root, manifest, _, checksum = verified_manifest(handle)
    if status and manifest.get("status") != status:
        raise ValueError(f"Select a signed {status} artifact")
    return root, manifest, {"run": manifest["run"], "manifest_sha256": checksum}


def require_base(definition):
    with ledger() as db:
        require_head(db, definition.project, definition.branch, definition.base)


def study_capabilities():
    backends = ["cpu"]
    try:
        metal_runtime()
    except ValueError:
        pass
    else:
        backends.append("metal")
    return {
        "pareto_backends": backends,
        "max_screen_candidates": MAX_CANDIDATES,
        "max_exact_trials": MAX_TRIALS,
        "max_parallel_trials": MAX_WORKERS,
        "custom_grid": "native_grid.v1",
        "strategies": ["ranked", "diverse", "uniform", "coverage"],
    }


def study_define(definition: StudyDefinition):
    require_base(definition)
    if isinstance(definition.requirement, NativeGrid):
        grid = definition.requirement
        for name in grid.templates:
            trial_intent(
                definition,
                {"template": name, "values_mm": [axis.values_mm[0] for axis in grid.axes]},
            )
    if definition.pareto_backend == "metal":
        metal_runtime()
    data = definition.model_dump(mode="json")
    scope = {
        key: data[key]
        for key in (
            "project",
            "branch",
            "base",
            "strategy",
            "pareto_backend",
            "seed",
            "trial_budget",
            "screen_budget",
            "parallel_trials",
            "time_budget_s",
        )
    }
    root = outputs() / "v2"
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with TemporaryDirectory(dir=root) as folder:
        temporary = Path(folder)
        save(temporary, "study-definition.json", data)
        return publish_files(
            temporary,
            {"status": "study_definition", "definition_sha256": digest(data), "scope": scope},
        )


def read_definition(handle):
    root, manifest, link = linked(handle, "study_definition")
    data = json.loads(signed_bytes(root, manifest, "study-definition.json"))
    if digest(data) != manifest["definition_sha256"]:
        raise ValueError("Study definition changed")
    return StudyDefinition.model_validate(data), link


def pareto(candidates, columns, backend="cpu"):
    if not candidates:
        return set()
    scores = np.asarray([[row["objectives"][key] for key in columns] for row in candidates])
    mask = metal_frontier(scores) if backend == "metal" else cpu_frontier(scores)
    return {row["id"] for row, on_frontier in zip(candidates, mask, strict=True) if on_frontier}


def coverage(ranked, budget, objectives, kind):
    """Round-robin architectures, then maximize distance to prior objective vectors.

    Keep the best-scored material for each display stand shape. Uniform random
    sampling remains separate for baseline comparisons.
    """
    groups = {}
    seen = set()
    for row in ranked:
        if kind == "raise_display.v1":
            shape = digest({k: v for k, v in row["parameters"].items() if k != "wood"})
            if shape in seen:
                continue
            seen.add(shape)
        groups.setdefault(row["architecture"], []).append(row)
    vectors = {}
    distances = {}
    for name, group in groups.items():
        x = np.asarray(
            [
                row["parameters"]["values_mm"]
                if kind == "native_grid.v1"
                else [row["objectives"][k] for k in objectives]
                for row in group
            ],
            dtype=float,
        )
        scale = np.ptp(x, axis=0)
        vectors[name] = (x - x.min(axis=0)) / np.where(scale > 0, scale, 1)
        distances[name] = np.full(len(x), np.inf)
    picks = []
    while len(picks) < budget:
        before = len(picks)
        for name, group in groups.items():
            gap = distances[name]
            i = int(np.argmax(gap))
            if gap[i] < 0:
                continue
            picks.append(group[i])
            if len(picks) == budget:
                break
            x = vectors[name]
            np.minimum(gap, np.sum((x - x[i]) ** 2, axis=1), out=gap)
            gap[i] = -1
        if len(picks) == before:
            break
    return picks


def screen(definition):
    task = definition.requirement
    objectives = definition.objectives or list(task.objectives)
    candidates, seen, failures = [], set(), Counter()
    examined, duplicates = 0, 0
    for trial in task.candidates():
        examined += 1
        if len(trial.score) != len(task.objectives) or not all(
            math.isfinite(n) for n in trial.score
        ):
            raise ArithmeticError("Candidate objectives must be finite and match the requirement")
        if trial.id in seen:
            duplicates += 1
        else:
            seen.add(trial.id)
            evidence = [check.evidence() for check in trial.checks]
            failed = [check["metric"] for check in evidence if not check["passed"]]
            failures.update(set(failed))
            candidates.append(
                {
                    "id": trial.id,
                    "architecture": str(trial.parameters.get(task.architecture_key, task.kind)),
                    "parameters": trial.parameters,
                    "objectives": dict(zip(task.objectives, trial.score, strict=True)),
                    "checks": evidence,
                    "failed": failed,
                }
            )
        if examined >= definition.screen_budget:
            break
    eligible = [row for row in candidates if not row["failed"]]
    pareto_started = monotonic()
    frontier = pareto(eligible, objectives, definition.pareto_backend)
    pareto_s = monotonic() - pareto_started
    ranked = sorted(
        eligible, key=lambda row: (tuple(row["objectives"][key] for key in objectives), row["id"])
    )
    if definition.strategy == "coverage":
        selected = coverage(ranked, definition.trial_budget, objectives, task.kind)
    elif definition.strategy == "uniform":
        selected = ranked.copy()
        random.Random(definition.seed).shuffle(selected)
    elif definition.strategy == "diverse":
        representatives = {}
        for row in ranked:
            representatives.setdefault(row["architecture"], row)
        selected = list(representatives.values())
        represented = {row["id"] for row in selected}
        selected.extend(row for row in ranked if row["id"] not in represented)
    else:
        selected = ranked
    trials = [row["id"] for row in selected[: definition.trial_budget]]
    summary = {
        "screened": examined,
        "unique": len(candidates),
        "duplicates": duplicates,
        "eligible": len(eligible),
        "budget_reached": examined == definition.screen_budget,
        "objectives": objectives,
        "failed_by": dict(sorted(failures.items())),
        "architectures": dict(sorted(Counter(row["architecture"] for row in candidates).items())),
        "eligible_by_architecture": dict(
            sorted(Counter(row["architecture"] for row in eligible).items())
        ),
        "pareto_count": len(frontier),
        "pareto_backend": definition.pareto_backend if eligible else None,
        "pareto_s": pareto_s,
        "screen_backend": getattr(task, "backend", "cpu"),
        "planned_trials": trials,
    }
    return candidates, sorted(frontier), summary


def verify_candidate(definition, study_link, row):
    checks = [
        Check(item["metric"], item["actual"], item["limit"], item["operator"] == ">=")
        for item in row["checks"]
    ]
    trial = Candidate(
        row["parameters"],
        checks,
        tuple(row["objectives"][key] for key in definition.requirement.objectives),
    )
    started = monotonic()
    with TemporaryDirectory(dir=outputs() / "v2") as folder:
        root = Path(folder)
        try:
            task = definition.requirement
            intent = trial_intent(definition, trial.parameters)
            attempt, _, _, built = verify_trial(
                task, trial, root, metadata=intent.model_dump() if intent else None
            )
            if not (root / "robot.glb").is_file():
                worker("model_view", root)
        except (OSError, ValueError, RuntimeError, ArithmeticError, ImportError) as error:
            return {
                "id": row["id"],
                "state": "worker_error",
                "error": str(error)[:500],
                "duration_s": monotonic() - started,
            }
        state = "failed" if attempt["failed"] else "passed"
        save(
            root,
            "search-trial.json",
            row | {"attempt": attempt, "study": study_link, "state": state},
        )
        payload = publish_files(
            root,
            built
            | {
                "status": "study_trial",
                "project": definition.project,
                "branch": definition.branch,
                "search_trial": {
                    "definition": study_link,
                    "candidate": row["id"],
                    "state": state,
                    "architecture": row["architecture"],
                    "checks": attempt["verification"],
                    "objectives": row["objectives"],
                },
            },
        )
        _, _, asset = linked(payload["handle"], "study_trial")
        return {
            "id": row["id"],
            "state": state,
            "failed": attempt["failed"],
            "verification": attempt["verification"],
            "mass_g": built["mass_g"],
            "asset": asset,
            "duration_s": monotonic() - started,
        }


def _initialize_trial_worker():
    # Called only in a process owned by the cancellable job supervisor.
    from .api import INLINE_TRIAL

    INLINE_TRIAL.set(True)


def execute(
    definition, study_link, progress, *, initial=None, additional_budget=None, supervised=False
):
    started = monotonic()
    progress("screen", 0, completed=0)
    rows, frontier, summary = screen(definition)
    prior = initial or []
    attempts = {r["id"]: r for r in prior if r["state"] in ("passed", "failed")}
    index = {row["id"]: row for row in rows}
    queue = [key for key in summary["planned_trials"] if key not in attempts]
    if additional_budget is not None:
        queue = queue[:additional_budget]
    progress("screen", 20, completed=len(attempts), screened=summary["screened"])
    workers = min(definition.parallel_trials, len(queue))
    reuse = False
    if workers:
        reuse = (
            supervised
            and len(queue) > workers
            and definition.requirement.kind in {"raise_display.v1", "native_grid.v1"}
        )
        executor = (
            ProcessPoolExecutor(
                max_workers=workers,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_initialize_trial_worker,
            )
            if reuse
            else ThreadPoolExecutor(max_workers=workers)
        )
        with executor as pool:
            # Each batch stores its exact evidence before another batch starts.
            for start in range(0, len(queue), workers):
                batch = queue[start : start + workers]
                progress(
                    "exact_trials",
                    25 + 63 * start / len(queue),
                    completed=len(attempts),
                    reserve=batch,
                )
                futures = [
                    pool.submit(verify_candidate, definition, study_link, index[key])
                    for key in batch
                ]
                for completed, future in enumerate(as_completed(futures), start=start + 1):
                    trial = future.result()
                    attempts[trial["id"]] = trial
                    progress(
                        "exact_trials",
                        25 + 63 * completed / len(queue),
                        completed=len(attempts),
                        checkpoint=[trial],
                    )
    passed = [row for row in rows if attempts.get(row["id"], {}).get("state") == "passed"]
    verified_keys = summary["objectives"]
    if isinstance(definition.requirement, NativeGrid):
        verified_keys = (
            ["target_error", "mass_g"]
            if definition.requirement.rank_by == "target_error"
            else ["mass_g", "target_error"]
        )
        preferred = definition.requirement.preferred_wall_mm
        if preferred is not None:
            verified_keys.append("wall_shortfall_mm")
        summary["ranking_mass_resolution_g"] = 1e-6
        for row in rows:
            attempt = attempts.get(row["id"], {})
            if "mass_g" in attempt:
                # Moving a hole can change the last floating point digits of an
                # integral over identical volumes. Keep raw evidence independently.
                row["objectives"]["mass_g"] = round(attempt["mass_g"], 6)
                if preferred is not None:
                    walls = [
                        item["actual"]
                        for item in attempt["verification"]
                        if item["metric"].startswith("wall_mm.")
                    ]
                    if not walls:
                        raise ValueError("Missing profile evidence in a scored trial")
                    row["objectives"]["wall_shortfall_mm"] = round(
                        max(0, preferred - min(walls)), 6
                    )
    passed.sort(
        key=lambda row: (
            tuple(row["objectives"][name] for name in verified_keys),
            row["id"],
        )
    )
    outcome = "verified" if passed else "no_verified_candidate"
    summary.update(
        outcome=outcome,
        verified_by_architecture=dict(
            sorted(Counter(row["architecture"] for row in passed).items())
        ),
        verified_objectives=verified_keys,
        verified_frontier=sorted(pareto(passed, verified_keys)),
        worker_reuse=bool(workers and reuse),
        verified=len(passed),
        exact_attempts=len(attempts),
        worker_errors=sum(a["state"] == "worker_error" for a in attempts.values()),
        exact_workers=workers,
        elapsed_s=monotonic() - started,
        chosen=passed[0]["id"] if passed else None,
        strategy=definition.strategy,
        seed=definition.seed,
    )
    with TemporaryDirectory(dir=outputs() / "v2") as folder:
        root = Path(folder)
        save(
            root,
            "study-results.json",
            {
                "definition": study_link,
                "summary": summary,
                "pareto": frontier,
                "attempts": attempts,
                "limitations": list(definition.requirement.limitations),
            },
        )
        save(root, "study-definition.json", definition.model_dump(mode="json"))
        with (root / "study-candidates.jsonl").open("w", encoding="utf-8") as output:
            for row in rows:
                output.write(json.dumps(row, allow_nan=False) + "\n")
        return publish_files(
            root,
            {
                "status": "design_study",
                "study": summary,
                "definition": study_link,
                "project": definition.project,
                "branch": definition.branch,
            },
        )


def read_results(handle):
    root, manifest, _ = linked(handle, "design_study")
    result = json.loads(signed_bytes(root, manifest, "study-results.json"))
    if result["summary"] != manifest["study"]:
        raise ValueError("Study result summary changed")
    return root, manifest, result


def study_results(request: StudyPage):
    root, manifest, result = read_results(request.handle)
    candidates = [
        json.loads(line)
        for line in signed_bytes(root, manifest, "study-candidates.jsonl").splitlines()
    ]
    attempts = result["attempts"]
    frontier = set(result["pareto"])
    for row in candidates:
        key = row["id"]
        exact = attempts.get(key)
        if exact and "asset" in exact:
            exact = exact | {"handle": handles(exact["asset"])}
        row.update(pareto=key in frontier, exact=exact)
    if request.view == "pareto":
        candidates = [row for row in candidates if row["pareto"]]
    elif request.view == "verified":
        candidates = [
            row for row in candidates if row["exact"] and row["exact"]["state"] == "passed"
        ]
    elif request.view == "verified_frontier":
        verified_ids = set(result["summary"].get("verified_frontier", []))
        candidates = [row for row in candidates if row["id"] in verified_ids]
    elif request.view == "rejected":
        candidates = [
            row
            for row in candidates
            if row["failed"] or row["exact"] and row["exact"]["state"] != "passed"
        ]
    if request.view in {"verified", "verified_frontier"}:
        keys = result["summary"].get("verified_objectives", result["summary"]["objectives"])
        candidates.sort(key=lambda row: (tuple(row["objectives"][k] for k in keys), row["id"]))
    end = request.offset + request.limit
    return {
        "study": result["summary"],
        "rows": candidates[request.offset : end],
        "total": len(candidates),
        "next_offset": end if end < len(candidates) else None,
    }


def candidate_write(request: MaterializeCandidate):
    _, _, result = read_results(request.handle)
    exact = result["attempts"].get(request.candidate)
    if not exact or exact["state"] != "passed":
        raise ValueError("Select a candidate that passed all exact checks")
    definition, scope = read_definition(handles(result["definition"]))
    root, manifest, _ = linked(handles(exact["asset"]), "study_trial")
    trial = json.loads(signed_bytes(root, manifest, "search-trial.json"))
    if trial["state"] != "passed" or trial["study"] != scope or trial["id"] != request.candidate:
        raise ValueError("Candidate evidence belongs to a different study")
    source = TypeAdapter(Source).validate_json(signed_bytes(root, manifest, "source.json"))
    metadata = trial_intent(definition, trial["parameters"])
    if isinstance(definition.requirement, NativeGrid):
        from .design_checks import promote
        from .project_intent import ProjectIntent

        metadata = metadata or ProjectIntent()
        metadata.design_checks = promote(definition.requirement, metadata.design_checks)
    return Write(
        metadata=metadata,
        project=definition.project,
        branch=definition.branch,
        base=definition.base,
        key="study." + scope["manifest_sha256"][:16] + "." + request.candidate,
        source=source,
    )


def study_materialize(request: MaterializeCandidate):
    return preview(candidate_write(request))
