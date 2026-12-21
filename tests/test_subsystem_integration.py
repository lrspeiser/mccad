import asyncio
from pathlib import Path

import pytest

from examples.project_transfer import fixture
from mccad import subsystem
from mccad.assembly_choice import AssemblyChoice, compose
from mccad.change import Accept, accept, preview
from mccad.design_copy import DesignPin, stage_design
from mccad.integration import Board, Decision, Pinned, board, change, checked_pairs
from mccad.packages import save
from mccad.revisions import Conflict, Read, Write, read
from mccad.team import CURRENT, Actor, Forbidden


def pin(state):
    return {k: state[k] for k in ("project", "candidate", "revision", "version")}


def test_local_submission_goals_and_withdrawal(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    def stage(title):
        seed = asyncio.run(stage_design(title, fixture(), {}))
        return DesignPin(
            project=seed["project"],
            branch="main",
            run=seed["option"]["id"],
            revision=seed["option"]["revision"],
        )

    root = stage("Fixture")
    child = stage("Detector")

    def store(p, **kwargs):
        folder = tmp_path / "desktop" / "conversations" / p.project
        folder.mkdir(parents=True, exist_ok=True)
        save(folder, "main.json", {"project": p.project, "title": "Detector", **kwargs})

    store(root)
    link = root.model_dump() | {"kind": "subsystem", "submittedRuns": []}
    store(child, designLink=link)
    req = AssemblyChoice(**root.model_dump(), title="Review", selections=[child])
    private = asyncio.run(compose(req))
    assert private["status"] == "blocked" and "private" in private["details"][0]
    link.update(
        submittedRuns=[child.run],
        reviewGoals={
            "goal": "Protect the optical center",
            "targets": [{"occurrence": "rear", "axis": "x", "target_mm": 45.0}],
            "clearances": [{"first": "rear", "second": "front", "minimum_mm": 8.0}],
        },
    )
    store(child, designLink=link)
    result = asyncio.run(compose(req))
    assert result["status"] == "checked", result.get("details")
    state = result["review"]
    assert state["clearances"][0]["passed"]
    assert "target 45" in state["roles"][0]["changes"][0]
    held = change(
        Decision(
            **pin(state), subsystem=child.project + "/main", decision="hold", reason="Off center"
        )
    )
    lookup = Board(project=root.project, candidate=state["candidate"])
    assert board(lookup)["status"] == "held"
    with pytest.raises(Conflict, match="owner"):
        change(Pinned(**pin(held)))
    store(child, designLink=link | {"submittedRuns": []})
    assert board(lookup)["status"] == "stale"
    with pytest.raises(Conflict, match="changed"):
        change(
            Decision(
                **pin(held), subsystem=child.project + "/main", decision="accept", reason="Late"
            )
        )
    assert not board(Board(project=root.project))["approved"]


def test_review_owner_stale_replacement_and_direct_commit_guard(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "fixture"
    initial = preview(Write(project=project, key="start", source=fixture()))
    base = accept(Accept(project=project, preview=initial["handle"], revision=initial["revision"]))[
        "revision"
    ]
    start = {"project": project, "base": base}

    def actor(name):
        return Actor(Path(tmp_path), project, name, "editor")

    other = Write(
        **start,
        key="ordinary",
        operations=[{"op": "occurrence.place", "id": "rear", "origin_mm": [80, 0, 0]}],
    )
    earlier = preview(other)
    mark = CURRENT.set(actor("one"))
    try:
        payload = subsystem.Draft(
            project=project,
            subsystem="sensor",
            title="Sensor",
            goals={"goal": "Keep access"},
            change=other,
        )
        a = subsystem.save_draft(payload)
        CURRENT.set(actor("two"))
        assert not subsystem.drafts(subsystem.DraftQuery(project=project))["drafts"]
        CURRENT.set(actor("one"))
        subsystem.submit(subsystem.Submit(project=project, draft=a["draft"], action="submit"))
        with pytest.raises(Conflict, match="review in progress"):
            accept(Accept(project=project, preview=earlier["handle"], revision=earlier["revision"]))
        data = subsystem.integrate(subsystem.Combine(**start, drafts=[a["draft"]]))
        state = data["review"]
        assert read(Read(project=project))["revision"] == base
        vote = Decision(**pin(state), subsystem="sensor", decision="accept", reason="Enough room")
        CURRENT.set(actor("two"))
        with pytest.raises(Forbidden):
            change(vote)
        CURRENT.set(actor("one"))
        ready = change(vote)
        with pytest.raises(Conflict):
            change(vote)
        with pytest.raises(Forbidden):
            change(Pinned(**pin(ready)))
        newer = subsystem.save_draft(payload)
        subsystem.submit(
            subsystem.Submit(
                project=project, draft=newer["draft"], action="submit", replaces=a["draft"]
            )
        )
        CURRENT.set(Actor(tmp_path, project, "lead", "approver"))
        assert board(Board(project=project, candidate=state["candidate"]))["status"] == "stale"
        with pytest.raises(Conflict, match="submitted versions"):
            change(Pinned(**pin(ready)))
        assert read(Read(project=project))["revision"] == base
    finally:
        CURRENT.reset(mark)


def test_stricter_gap_wins():
    pairs = checked_pairs(
        [
            {"first": "arm", "second": "stop", "minimum_mm": 7},
            {"first": "stop", "second": "arm", "minimum_mm": 2},
        ]
    )
    assert len(pairs) == 1 and pairs[0]["minimum_mm"] == 7
