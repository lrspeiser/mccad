"""Bounded requirement -> search -> trial -> independent checks -> editable revision."""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from pydantic import Field, model_validator

from .access import Access
from .api import outputs
from .housing import Housing
from .installation import Installation
from .mounting import MountingPlate
from .packages import generate, publish, save, sha
from .requirements import Check, Requirement
from .revisions import Materialize, Project, Sha, Write, commit, load, prepare
from .service import Service, run_service
from .service_report import SCOPE
from .splice import Splice
from .stand import Riser
from .study import digest
from .support import Support
from .swerve import Swerve
from .topology import Transfer
from .validation import Strict

RequirementInput = Annotated[
    Support | Housing | MountingPlate | Installation | Riser | Transfer | Access | Splice | Swerve,
    Field(discriminator="kind"),
]


class Synthesize(Strict):
    project: Project
    base: Sha | None = None
    requirement: RequirementInput
    max_attempts: int = Field(default=6, ge=1, le=12)
    parallel_trials: int = Field(
        default=1, ge=1, le=3, description="Run complete batches, then select in score order"
    )
    screen_only: bool = False
    service: Service | None = Field(
        exclude_if=lambda x: x is None,
        default=None,
        description="Optional load and connection loss checks on installed instruments and equipment panels",
    )

    @model_validator(mode="after")
    def supported_service(self):
        if self.service:
            self.service.validate_task(self.requirement)
        return self


def rank(requirement: Requirement):
    failures = Counter()
    choices = []
    count = 0
    nearest = None
    for candidate in requirement.candidates():
        count += 1
        if len(candidate.score) != len(requirement.objectives) or not all(
            isfinite(x) for x in candidate.score
        ):
            raise ArithmeticError("invalid objective values")
        failed = [e for check in candidate.checks if not (e := check.evidence())["passed"]]
        if failed:
            failures.update({f["metric"] for f in failed})
            if nearest is None or len(failed) < len(nearest["failed"]):
                nearest = {"parameters": candidate.parameters, "failed": failed}
        else:
            choices.append(candidate)
    choices.sort(key=lambda c: (c.score, c.id))
    comparison = {}
    groups = (
        ("tube", "payload.thickness_mm")
        if isinstance(requirement, Swerve) and requirement.payload
        else requirement.compare_by
    )
    if groups:
        buckets = {}
        for c in choices:
            key = tuple(
                c.parameters["payload"]["thickness_mm"]
                if k == "payload.thickness_mm"
                else c.parameters[k]
                for k in groups
            )
            buckets.setdefault(key, c)
        comparison = {
            "best_per_group": [
                {"id": c.id, "parameters": c.parameters, "score": list(c.score)}
                for c in buckets.values()
            ],
            "grouped_by": list(groups),
        }
    return choices, {
        **comparison,
        "evaluated": count,
        "screen_passed": len(choices),
        "rejected_by": dict(sorted(failures.items())),
        "objectives_minimize_in_order": (
            ["fitted_mass_g", "tube_purchase_usd"]
            if isinstance(requirement, Swerve) and requirement.outfit
            else list(requirement.objectives)
        ),
        "shortlist": [
            {"id": c.id, "parameters": c.parameters, "score": list(c.score)} for c in choices[:5]
        ],
        "fewest_violations_example": None if choices else nearest,
    }


def verify_trial(task, trial, root, service=None, *, metadata=None):
    source, plan = prepare(task.source(trial), metadata=metadata)
    built = generate(
        root,
        source.model_dump(),
        plan,
        task.requires_spice,
        (metadata or {}).get("materials"),
        (metadata or {}).get("design_checks"),
    )
    checks = [
        Check("interferences", built["interference_count"], 0),
        Check("build_warnings", len(built["warnings"]), 0),
        Check("solid_mass_g", built["mass_g"], task.max_mass_g),
        *task.verify(root, trial, built),
    ]
    if saved := built.get("design_checks"):
        for index, row in enumerate(saved["checks"]):
            key = ".".join(["saved", row["code"], *row["targets"], str(index)])
            checks.append(Check(key, int(not row["passed"]), 0))
        if (root / "wiring.json").exists():
            wiring = json.loads((root / "wiring.json").read_text())
            for code in sorted({e["code"] for e in wiring["issues"]}):
                checks.append(
                    Check("harness." + code, sum(e["code"] == code for e in wiring["issues"]), 0)
                )
    if service:
        checks.extend(run_service(root, service, built))
    verified = [c.evidence() for c in checks]
    failures = [c["metric"] for c in verified if not c["passed"]]
    attempt = {
        "id": trial.id,
        "parameters": trial.parameters,
        "screen_checks": [c.evidence() for c in trial.checks],
        "verification": verified,
        "failed": failures,
        "assembly_step_sha256": sha(root / "assembly.step"),
    }
    if "service" in built:
        attempt["service"] = built["service"]
    if "motion" in built:
        attempt["motion"] = built["motion"]
    if "swerve" in built:
        attempt["swerve"] = built["swerve"]
    if "splice" in built:
        attempt["splice"] = built["splice"]
    return attempt, root, source, built


def synthesize(request: Synthesize):
    task = request.requirement
    choices, summary = rank(task)
    brief = request.model_dump()
    report = {
        "brief_sha256": digest(brief),
        "kind": task.kind,
        "screen": summary,
        "attempts": [],
        "limitations": list(task.limitations),
        "selected": None,
        "bundle": None,
    }
    if isinstance(task, Swerve) and task.outfit:
        from .outfit import LIMITS

        report["limitations"] = [
            *LIMITS,
            *(
                [
                    "The payload carrier uses nominal CAD envelopes and separate tray/post load screens. Loaded mass includes the reference payload. Straps, pan, complete joints and driving dynamics require physical verification."
                ]
                if task.payload
                else []
            ),
        ]
    if request.service:
        choices = request.service.trial_order(choices)
        report["limitations"].extend(SCOPE)
        summary["service_order"] = (
            "One candidate per sheet and support pattern per round, ordered within rounds by the original score. Service constraints apply to verification only."
        )
        summary["service_trials"] = [
            {
                "id": c.id,
                "rail_bolts": c.parameters.get("rail_bolts", 0),
                "stock": c.parameters.get("sheet_sku") or c.parameters["sheet"]["sku"],
            }
            for c in choices[: request.max_attempts]
        ]
    if not choices:
        return report | {"outcome": "no_screen_match"}
    if request.screen_only:
        return report | {"outcome": "screen_only"}

    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    limit = request.parallel_trials
    eligible = choices[: request.max_attempts]
    for start in range(0, len(eligible), limit):
        batch = eligible[start : start + limit]
        with ExitStack() as stack:
            with ThreadPoolExecutor(max_workers=limit) as pool:
                pending = [
                    pool.submit(
                        verify_trial,
                        task,
                        candidate,
                        Path(stack.enter_context(TemporaryDirectory(dir=directory))),
                        request.service,
                    )
                    for candidate in batch
                ]
                # Completion time never decides which candidate is selected.
                results = [future.result() for future in pending]
            from .rejected import retain

            for trial_result, folder, _, details in results:
                if trial_result["failed"]:
                    trial_result["checkpoint"] = retain(request, trial_result, folder, details)
            report["attempts"].extend(r[0] for r in results)
            winner = next((r for r in results if not r[0]["failed"]), None)
            if winner is None:
                continue
            attempt, root, source, built = winner
            report.update(outcome="selected", selected=attempt["id"])
            save(root, "brief.json", brief)
            save(root, "decision.json", {k: v for k, v in report.items() if k != "bundle"})
            # Only the accepted design may advance history. The ledger checks base and replay.
            rev = commit(
                Write(
                    project=request.project,
                    base=request.base,
                    key="synthesis." + report["brief_sha256"],
                    source=source,
                )
            )
            record = load(Materialize(project=request.project, revision=rev["revision"]))
            report["bundle"] = publish(root, record, built)
            return report
    return report | {
        "outcome": "budget_exhausted"
        if len(choices) > request.max_attempts
        else "all_trials_rejected"
    }
