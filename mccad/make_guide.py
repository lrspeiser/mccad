"""Assembly drafts scoped to one local CAD result. Quantities always come from the BOM."""

import hashlib
import json
import os
import time
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .design_workflow import WorkflowProject, store
from .packages import save
from .print_bed import saved_profile
from .project_parts import Token, json_file, result_parts, stored_result
from .validation import Strict

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=480)]
Keys = Annotated[list[Line], Field(min_length=1, max_length=256)]


class GuideTarget(WorkflowProject):
    run: Token


class GuideStart(GuideTarget):
    confirm: Literal[True]


class Instruction(Strict):
    items: Keys
    route: Literal["make", "buy", "stock", "reference", "review"]
    detail: Line


class AssemblyMethod(Strict):
    # Optional on disk to keep older guides distinct from confirmed hand-only steps.
    tools: list[Line] | None = Field(
        default=None,
        max_length=20,
        description="All tools, fixtures and gauges needed now. [] means hand assembly only.",
    )
    insert_from: Literal["-X", "+X", "-Y", "+Y", "-Z", "+Z"] | None = Field(
        default=None,
        description="Starting side in fixed CAD coordinates, not direction of travel. -Z starts below and moves up. Omit for non-linear or unknown insertions.",
    )
    requires: list[Line] = Field(
        default_factory=list,
        max_length=1024,
        description="Occurrence IDs that must already be fitted before this step.",
    )


class Step(AssemblyMethod):
    title: Line
    items: Keys
    occurrences: list[Line] | None = Field(default=None, max_length=4096)
    add_occurrences: list[Line] | None = Field(default=None, max_length=4096)
    print_step: bool = False
    action: Line
    check: Line


class Guide(Strict):
    purpose: Line
    supplies: list[Line] = Field(max_length=40)
    instructions: list[Instruction] = Field(min_length=1, max_length=256)
    steps: list[Step] = Field(min_length=1, max_length=100)
    limits: list[Line] = Field(min_length=1, max_length=24)


class Operation(AssemblyMethod):
    """A short operation key expands only against the exact pinned product BOM."""

    title: Line
    action: Line
    check: Line
    batches: list[int] = Field(default_factory=list, max_length=100)
    install: list[Line] = Field(default_factory=list, max_length=1024)
    context: list[Line] = Field(default_factory=list, max_length=1024)


class Section(Strict):
    operations: list[Operation] = Field(min_length=1, max_length=100)
    instructions: list[Instruction] = Field(default_factory=list, max_length=256)
    limits: list[Line] = Field(default_factory=list, max_length=24)
    supplies: list[Line] = Field(default_factory=list, max_length=40)
    purpose: Line = "Prototype assembly review"


def sizing(model, items):
    from collections import defaultdict
    from math import ceil

    groups = defaultdict(list)
    for row in items:
        for key in row["occurrences"]:
            frame = model.get("occurrences", {}).get(key, {}).get("frame") or "base"
            groups[frame].append(key)
    count = sum(map(len, groups.values()))
    size = max(4, ceil(count / 64))
    batches = [
        (frame, sorted(keys)[i : i + size])
        for frame, keys in sorted(groups.items())
        for i in range(0, len(keys), size)
    ]
    return {
        "max_steps": 100,
        "types": len(items),
        "pieces": count,
        "proposed_pages": len(batches),
        "batches": [
            {"id": i, "frame": frame, "install": keys} for i, (frame, keys) in enumerate(batches, 1)
        ],
        "scope": "Packing estimate only. Reorder by access, split by side or use exact install IDs. Combine related batches to stay within 100 operations.",
    }


UNDECIDED = "Sourcing undecided. Check material, interface and stock dimensions against this CAD before purchase or fabrication."


def expand(section, items, plan, prior=None):
    by_key = {key: row["id"] for row in items for key in row["occurrences"]}
    batches = {r["id"]: r["install"] for r in plan["batches"]}
    steps = list(prior.steps if prior else [])
    for op in section.operations:
        extra = set(op.batches) - batches.keys()
        if extra:
            raise ValueError(f"steps[{len(steps)}].batches: unknown batches {sorted(extra)}")
        additions = op.install + [key for i in op.batches for key in batches[i]]
        shown = additions + op.context
        if not shown or set(shown) - by_key.keys():
            raise ValueError(
                f"steps[{len(steps)}].install/context: supply existing occurrences, check {sorted(set(shown) - by_key.keys())}"
            )
        steps.append(
            Step(
                title=op.title,
                items=sorted({by_key[k] for k in shown}),
                occurrences=shown,
                add_occurrences=additions,
                tools=op.tools,
                insert_from=op.insert_from,
                requires=op.requires,
                action=op.action,
                check=op.check,
            )
        )
    # Later sections may replace automatic placeholders, never an explicit choice.
    instructions = [
        row
        for row in (prior.instructions if prior else [])
        if not (row.route == "review" and row.detail == UNDECIDED)
    ] + section.instructions
    covered = {k for row in instructions for k in row.items}
    missing = sorted({row["id"] for row in items} - covered)
    if missing:
        instructions.append(
            Instruction(
                items=missing,
                route="review",
                detail=UNDECIDED,
            )
        )
    return Guide(
        purpose=prior.purpose if prior else section.purpose,
        steps=steps,
        instructions=instructions,
        limits=list(dict.fromkeys([*(prior.limits if prior else []), *section.limits]))
        or ["Dry fit only. Hardware, motion and loads need independent review."],
        supplies=list(dict.fromkeys([*(prior.supplies if prior else []), *section.supplies])),
    )


def snapshot(request, *, read_printer=True):
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Make guides use a local workspace")
    root, manifest = stored_result(request.run)
    if (
        manifest.get("branch", "main") != request.branch
        or manifest.get("iteration_phase")
        or manifest.get("status") not in {"preview", "exploratory"}
        or not manifest.get("revision")
    ):
        raise ValueError("Open a completed CAD preview or saved revision on this branch")
    bill = result_parts(root, manifest, False)
    if bill["project"] != request.project or bill["run"] != request.run:
        raise ValueError("This CAD result belongs to a different project")
    items = [
        {
            k: row[k]
            for k in ("id", "item", "quantity", "method", "occurrences", "vendor", "sku", "note")
            if k in row
        }
        for row in bill["items"]
    ]
    if not items or len(items) > 256 or len({row["id"] for row in items}) != len(items):
        raise ValueError("Open an assembly with 1–256 unique parts-list entries")
    profile = saved_profile() if read_printer else None
    with store(request) as state:
        record = state.get("make_guides", {}).get(request.run)
        pin = {
            "revision": manifest["revision"],
            "brief_version": state["brief_version"],
            "review_version": state.get("review_version"),
        }
        original = record
        draft = state.get("guide_drafts", {}).get(request.run)
        partial = bool(
            draft
            and all(draft[k] == v for k, v in pin.items())
            and draft.get("base") == (record or {}).get("saved_at")
        )
        if partial:
            record = draft
        current = record and all(record[k] == v for k, v in pin.items())
        reason = None
        if current:
            if not record.get("step_scope") and any(len(item["occurrences"]) > 1 for item in items):
                reason = "Refresh this older guide to show the exact parts for each step."
            if reason:
                current = False
        evidence = state.get("evidence", {})
        linked = next(
            (
                c
                for c in (state.get("review") or {}).get("concepts", [])
                if evidence.get(c["id"], {}).get("run") == request.run
                and evidence[c["id"]].get("review_version") == state.get("review_version")
                and state.get("review_brief_version") == state["brief_version"]
            ),
            None,
        )
        data = {
            "run": request.run,
            **pin,
            "status": manifest["status"],
            "items": items,
            "checks": manifest.get("brief_checks"),
            "overlaps": manifest.get("interference_count"),
            "partial": partial,
            "draft_updated_at": record["saved_at"] if partial else None,
            "guide": record["guide"] if current else None,
            "guide_id": hashlib.sha256(
                json.dumps([record, profile], sort_keys=True).encode()
            ).hexdigest()
            if current and not partial
            else None,
            "stale": bool(record and not current),
            "stale_reason": reason,
            "printer_profile": profile,
            "saved_at": original["saved_at"] if original else None,
            "concept": {
                k: linked[k] for k in ("name", "approach", "manufacturing", "release_blockers")
            }
            if linked
            else None,
        }

        from .material_review import basis

        review = state.get("material_reviews", {}).get(request.run)
        key = basis(data)
        data["material_key"] = key
        data["materials"] = review["groups"] if review and review["key"] == key else None
        data["materials_stale"] = bool(review and not data["materials"])
        return data


def make_guide_read(request: GuideTarget) -> dict[str, object]:
    """Read one CAD result's parts, model checks and current draft assembly guide. No generation or purchase."""
    return snapshot(request)


def viewer_make_guide(request: GuideStart) -> dict[str, object]:
    """Press Generate build guide for the open CAD via one real CAD Chat turn. Requires user authorization and confirm=true. No orders or CAD changes. Poll viewer_context for the receipt, then project_chat_progress and make_guide_read."""
    from .viewer import enqueue

    snapshot(request)
    return enqueue("make_guide", **request.model_dump(exclude={"confirm"}))


def validate(guide, items, *, partial=False):
    required = {row["id"]: row["method"] for row in items}
    seen = set()
    assembly = set()
    for instruction in guide.instructions:
        for key in instruction.items:
            if key not in required or key in seen:
                raise ValueError(f"Use a known parts-list ID exactly once in instructions: {key}")
            seen.add(key)
            if required[key] in {"make", "buy", "stock"} and instruction.route not in {
                required[key],
                "review",
            }:
                raise ValueError(
                    f"Keep the assigned {required[key]} route for {key} or flag for review"
                )
            if instruction.route != "reference":
                assembly.add(key)
    if missing := required.keys() - seen:
        raise ValueError("Missing sourcing instructions for " + ", ".join(sorted(missing)))
    groups = {row["id"]: set(row["occurrences"]) for row in items}
    used = set()
    shown = set()
    added = set()
    for step in guide.steps:
        if len(set(step.items)) != len(step.items) or set(step.items) - seen:
            raise ValueError(f"Use unique parts-list IDs in step {step.title}")
        allowed = [groups[key] for key in step.items if groups[key]]
        if step.occurrences is None:
            if any(len(group) > 1 for group in allowed):
                raise ValueError(f"Specify exact occurrences for repeated parts in {step.title}")
            selection = set().union(*allowed)
        else:
            selection = set(step.occurrences)
            if len(selection) != len(step.occurrences) or selection - set().union(*allowed):
                raise ValueError(f"Duplicate or unrelated occurrence in {step.title}")
            if any(group.isdisjoint(selection) for group in allowed):
                raise ValueError(
                    f"Include at least one occurrence of each listed part in {step.title}"
                )
        if missing := set(step.requires) - added:
            raise ValueError(f"Fit prerequisite parts before {step.title}: {sorted(missing)[:12]}")
        if step.insert_from is not None:
            if not step.add_occurrences or not selection.difference(step.add_occurrences):
                raise ValueError("An insertion needs added parts and a receiving part in view")
            for phrase, side in [("from below", "-Z"), ("from above", "+Z")]:
                if phrase in step.action.casefold() and step.insert_from != side:
                    raise ValueError(f"Starting face conflicts with {phrase} in {step.title}")
        if step.add_occurrences is not None:
            additions = set(step.add_occurrences)
            if len(additions) != len(step.add_occurrences) or additions - selection:
                raise ValueError(
                    f"Use unique additions from this step's occurrences in {step.title}"
                )
            if duplicate := added & additions:
                raise ValueError(f"Duplicate additions in {step.title}: {sorted(duplicate)}")
            added.update(additions)
            if additions and step.print_step:
                raise ValueError("Use an empty add_occurrences list when printing")
        shown.update(selection)
        used.update(step.items)
    if partial:
        return
    if missing := assembly - used:
        raise ValueError("Missing assembly steps for " + ", ".join(sorted(missing)))

    if missing := set().union(*(groups[key] for key in assembly)) - shown:
        raise ValueError("Missing assembly occurrences: " + ", ".join(sorted(missing)[:12]))


def target(context):
    return GuideTarget(project=context.project, branch=context.branch, run=context.viewed_run)


def pin(data):
    return {
        k: data[k]
        for k in (
            "run",
            "revision",
            "brief_version",
            "review_version",
            "saved_at",
        )
    }


def register(server, context, path):
    request = target(context)

    @server.tool()
    def read_make_parts() -> dict[str, object]:
        """Read exact BOM IDs, quantities, occurrences, fixed sourcing choices, matched concept and review limits for the visible model. Read before save_make_guide."""
        data = snapshot(request)
        root, manifest = stored_result(request.run)
        model = json_file(root, manifest, "plan.json", {}).get("model", {})
        data["sizing"] = sizing(model, data["items"])
        save(path, "make-sizing.json", data["sizing"])
        data["placements"] = {
            name: {
                k: v
                for k, v in instance.items()
                if k in {"part", "frame", "origin", "rotation", "translation", "transform"}
            }
            for name, instance in model.get("occurrences", {}).items()
        }
        save(path, "make-pin.json", pin(data))
        return data

    @server.tool()
    def save_make_guide(
        guide: Guide | None = None,
        section: Section | None = None,
        more: bool = False,
        append: bool = False,
    ) -> dict[str, object]:
        """Max 100 steps total. For large assemblies use section instead of guide. Supply sourcing instructions in the first section. Each operation specifies batches from sizing or install IDs and optional previously fitted context IDs. Set more=true to show validated pages immediately. Set append=true on subsequent sections. End with append=true, more=false for full coverage checks. Stage the draft for Make. Each items array uses exact BOM id strings. Cover every ID once in instructions. Group identical sourcing. Explain stock/material, process or purchase spec, and checks. Reference means gauge, tooling or context, not a purchase. Supplies are unmodeled consumables or tools only. Order steps by physical access and cover every non-reference ID. Include tools on EVERY step (including fixtures, counter-holds and gauges, [] only for hands alone). Give verified sizes or specify what must be measured. For a straight insertion specify insert_from as the starting CAD face, e.g. -Z from below, +Z from above. Derive this from the mating geometry, head/stop, bore and tool access, never exploded spacing. Name the same face in the action. For a turn, curved path or unknown approach omit insert_from and give a manual check. Specify requires for already fitted supports or prerequisites. Split opposite approaches into separate steps. Check the sequence in reverse for trapped parts and obstructed tools. Never claim a clear path solely from the assembled pose. One illustrated page per operation. Use a brief verb-led title, a concrete action with an orientation landmark and destination, and a visible or tactile check. Distinguish temporary fit tests from final placement. Use only relevant context and hardware in each illustration. For each step give exact occurrences from read_make_parts for the parts used in that step, including the specific copies of repeated hardware. Set add_occurrences to only the copies being fitted now, excluding supports and hardware already in position. Use [] when inspecting, preparing, printing, tightening or testing. Separate repeated operations on different sides. Set print_step=true for each 3D printing step. Use machine-independent part files. Do not require a printer or invent presets. Describe needed orientation and fit checks. List unresolved dimensions, unsupported motion and safety limitations. Never invent tolerances, supplier numbers or verified results."""
        if not (path / "make-pin.json").is_file():
            raise ValueError("Read the current parts first")
        data = snapshot(request)
        if pin(data) != json.loads((path / "make-pin.json").read_bytes()):
            raise ValueError("The design changed. Read the parts again.")
        if (section is None) == (guide is None):
            raise ValueError("Provide either section or guide")
        previous = None
        if append:
            if not data["partial"] or not section:
                raise ValueError("Append a section to an existing draft")
            previous = Guide.model_validate(data["guide"])
        if section:
            guide = expand(
                section,
                data["items"],
                json.loads((path / "make-sizing.json").read_bytes()),
                previous,
            )
        validate(guide, data["items"], partial=more)
        if more:
            with store(request, write=True) as state:
                drafts = state.setdefault("guide_drafts", {})
                if (
                    drafts.get(request.run, {}).get("saved_at") != data["draft_updated_at"]
                    or state["brief_version"] != data["brief_version"]
                    or state.get("review_version") != data["review_version"]
                    or state.get("make_guides", {}).get(request.run, {}).get("saved_at")
                    != data["saved_at"]
                ):
                    raise ValueError("The draft changed. Read the parts again.")
                drafts[request.run] = {
                    **pin(data),
                    "step_scope": 1,
                    "saved_at": time.time(),
                    "base": data["saved_at"],
                    "guide": guide.model_dump(exclude_defaults=True),
                }
                state["version"] += 1
            return {
                "run": request.run,
                "partial": True,
                "steps": len(guide.steps),
                "remaining_pages": 100 - len(guide.steps),
                "next": "Visible draft. Continue with append=true and the next section.",
            }
        save(
            path,
            "make-draft.json",
            {
                "pin": pin(data),
                "draft_updated_at": data["draft_updated_at"],
                "guide": guide.model_dump(exclude_defaults=True),
            },
        )
        return {
            "run": request.run,
            "lines": len(data["items"]),
            "steps": len(guide.steps),
            "staged": True,
            "next": "Finish now. The guide opens in Assembly automatically. Do not post another set of steps.",
        }


def publish(context, path):
    draft = path / "make-draft.json"
    if not draft.is_file():
        raise ValueError("No build guide was saved. Retry from Make or check the parts list.")
    payload = json.loads(draft.read_bytes())
    request = target(context)
    data = snapshot(request)
    guide = Guide.model_validate(payload["guide"])
    validate(guide, data["items"])
    with store(request, write=True) as state:
        guides = state.setdefault("make_guides", {})
        old = guides.get(request.run, {})
        if (
            pin(data) != payload["pin"]
            or state.get("guide_drafts", {}).get(request.run, {}).get("saved_at")
            != payload.get("draft_updated_at")
            or old.get("saved_at") != data["saved_at"]
            or state["brief_version"] != data["brief_version"]
            or state.get("review_version") != data["review_version"]
        ):
            raise ValueError("The review or guide changed. Regenerate from Make.")
        state.get("guide_drafts", {}).pop(request.run, None)
        guides[request.run] = {
            **pin(data),
            "step_scope": 1,
            "saved_at": time.time(),
            "guide": guide.model_dump(exclude_defaults=True),
        }
        # On first publication, retain pre-guide suggestions only if the exact
        # BOM, brief and all sourcing routes still match. An edited guide always
        # invalidates the previous materials review.
        review = state.get("material_reviews", {}).get(request.run)
        if not old and review and review["key"] == data["material_key"]:
            from .material_review import basis

            routes = {k: row.route for row in guide.instructions for k in row.items}
            previous = {
                k: "make" if row["route"] in {"print", "machine", "cut", "form"} else row["route"]
                for row in review["groups"]
                for k in row["items"]
            }
            if previous and previous == routes:
                review["key"] = basis({**data, "saved_at": guides[request.run]["saved_at"]})
        state["version"] += 1
    return f"Draft assembly guide · {len(guide.steps)} steps for this version."


def viewer_cad_version(request: GuideTarget) -> dict[str, object]:
    """Select a completed version in CAD Chat for the open project. Inspection only for older CAD. No commit, restore, model call or changes to messages."""
    from .viewer import enqueue

    root, manifest = stored_result(request.run)
    from .design_review import project

    if (
        project(root, manifest) != (request.project, request.branch)
        or manifest.get("iteration_phase")
        or manifest.get("status") not in {"preview", "exploratory"}
        or not manifest.get("revision")
    ):
        raise ValueError("Choose a completed CAD version in this project and branch")
    return enqueue("cad_version", **request.model_dump())
