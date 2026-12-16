"""A local comparison of retested layouts. Never generates or approves CAD."""

import json
import re
from pathlib import Path

from pydantic import Field

from .assembly_edit import Handle
from .design_workflow import WorkflowProject, workflow_read
from .goal_model import STAGES, assemble
from .goals import load_goal


class CompareLayouts(WorkflowProject):
    handle: Handle
    deck_mm: float | None = Field(None, ge=0, le=100_000)
    opening_mm: float | None = Field(None, gt=0, le=100_000)


def _concepts(doc, candidates):
    # Only attach prose that actually names a single finalist. Never match by order.
    if not doc.get("review") or doc.get("brief_version") != doc.get("review_brief_version"):
        return {}
    linked = {}
    for concept in doc["review"]["concepts"]:
        keys = set(re.findall(r"(?<![\w-])\d\d(?:-\d\d){3}(?![\w-])", concept["approach"]))
        if len(keys) != 1 or not keys <= candidates:
            continue
        key = keys.pop()
        linked[key] = (
            None
            if key in linked
            else {name: concept[name] for name in ("name", "approach", "benefits", "tradeoffs")}
        )
    return {k: v for k, v in linked.items() if v}


def _height_hint(notes, pattern):
    """Only prefill an unambiguous mm value. It stays an editable assumption."""
    values = {float(v) for note in notes for v in re.findall(pattern, note, re.IGNORECASE)}
    if len(values) == 1:
        value = values.pop()
        if 0 < value <= 100_000:
            return value
    return None


def compare_data(request):
    meta, req, _ = load_goal(request.handle)
    if (req.project, req.branch) != (request.project, request.branch):
        raise ValueError("This study belongs to a different project or branch")
    summary = meta["summary"]
    finalists = summary.get("finalists") or []
    if len(finalists) < 2:
        raise ValueError("This study needs at least two retested layouts to compare")
    doc = workflow_read(WorkflowProject(project=req.project, branch=req.branch))
    concepts = _concepts(doc, {r["id"] for r in finalists})
    layouts = []
    for r in finalists:
        indices = [(int(i), int(n)) for i, n in r["id"].split("-")]
        row = assemble(req.study, indices)
        if row["rejected"] or row["totals"] != r["totals"] or row["id"] != r["id"]:
            raise ValueError("Saved layout no longer matches the study")
        layouts.append(
            {
                "id": r["id"],
                "name": r["name"],
                "parts": row["parts"],
                "totals": row["totals"],
                "holdout": r["holdout"],
                "concept": concepts.get(r["id"]),
            }
        )
    first = next((r for r in layouts if r["id"] == summary.get("decision")), layouts[0])
    others = [r for r in layouts if r["id"] != first["id"]]

    def difference(r):
        # Prefer a second documented proposal, then a controlled one-stage change.
        changed = sum(first["parts"][k] != r["parts"][k] for k in STAGES)
        return (not r["concept"], changed, r["parts"]["storage"] == first["parts"]["storage"])

    second = min(others, key=difference)
    deck, opening = request.deck_mm, request.opening_mm
    if deck is None and opening is None:
        deck = _height_hint(req.study.assumptions, r"(?<![\d.,-])(\d+(?:\.\d+)?)\s*mm deck datum\b")
        opening = _height_hint(
            req.study.evidence,
            r"\d+(?:\.\d+)?\s*[×x]\s*(\d+(?:\.\d+)?)\s*mm (?:trench |overhead )?opening\b",
        )
    return {
        "run": meta["run"],
        "base": req.base,
        "initial": [first["id"], second["id"]],
        "title": req.study.title,
        "mission": req.study.mission.model_dump(),
        "item": req.study.item,
        "duration": summary["duration_s"],
        "status": summary["status"],
        "sensitive": summary.get("step_warning", False),
        "simulated": summary["simulated"],
        "assumptions": req.study.assumptions,
        "gap": req.study.gap_mm,
        "layouts": layouts,
        "deck": deck,
        "opening": opening,
    }


def viewer_goal_compare(request: CompareLayouts) -> dict[str, object]:
    """Return a self-contained, offline HTML comparison of a project's pinned flow finalists.
    Optional deck and overhead opening dimensions in mm are scenario inputs only.
    """
    data = compare_data(request)
    view = Path(__file__).with_name("studio") / "compare.html"
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    return {
        "run": data["run"],
        "base": data["base"],
        "initial": data["initial"],
        "html": view.read_text(encoding="utf8").replace("/*STUDY*/", payload),
    }
