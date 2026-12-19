"""A team can propose geometry, but only the lead owns the project preview."""

import asyncio
from uuid import uuid4

import pytest

from mccad import design_team as team
from mccad.desktop_chat import Prompt
from mccad.model_usage import TurnUsage
from mccad.revisions import Write


def plan():
    return team.Plan(
        interfaces="mm world axes. +Z up, mount on the plane at z=0.",
        jobs=[team.Assignment(name=n, design="Build one small foot.") for n in ("left", "right")],
    )


def graph(name, x=0):
    return {
        "version": "model.v1",
        "unit": "mm",
        "features": {name + "_block": {"op": "box", "origin": [0, 0, 0], "size": [5, 5, 5]}},
        "parts": {name + "_part": {"body": name + "_block", "density_kg_m3": 1000}},
        "occurrences": {name: {"part": name + "_part", "origin": [x, 0, 0]}},
    }


def test_turn_permission():
    prompt = Prompt(
        action="prompt",
        text="Build this",
        provider="codex",
        turn=uuid4().hex,
        context={"project": "a-design"},
        agent_mode=True,
    )
    assert not team.enabled(prompt)
    prompt.parallel_design = True
    assert team.enabled(prompt)
    assert not team.enabled(prompt.model_copy(update={"agent_mode": False}))
    assert not team.enabled(prompt.model_copy(update={"model": "other"}))


def test_only_one_assignment(tmp_path):
    with pytest.raises(ValueError, match="distinct"):
        team.Plan(interfaces=plan().interfaces, jobs=[plan().jobs[0]] * 2)
    team.start(tmp_path, plan())
    with pytest.raises(ValueError, match="already"):
        team.start(tmp_path, plan())
    assert asyncio.run(team.results(tmp_path, 0))["pending"] == ["left", "right"]


def test_parallel_proposals_and_integration(tmp_path, monkeypatch):
    events = []

    async def run():
        barrier = asyncio.Barrier(2)

        async def generate(binary, env, work, job, usage):
            await barrier.wait()
            usage({"output": 123})
            if job.name == "right":
                raise TimeoutError
            return team.Proposal(notes="needs checks", graph=graph(job.name, -10))

        monkeypatch.setattr(team, "generate", generate)
        team.start(tmp_path, plan())
        await asyncio.wait_for(
            team.supervise(tmp_path, None, {}, lambda kind, **kw: events.append((kind, kw))), 5
        )
        return await team.results(tmp_path, 0)

    data = asyncio.run(run())
    assert not data["pending"]
    assert data["components"]["right"]["status"] == "failed"
    assert data["components"]["left"]["status"] == "compiled", data
    assert [k for k, v in events].count("model_usage") == 2
    assert {v["state"] for k, v in events if k == "design_worker"} == {"running", "done", "failed"}
    core = Write(
        project="demo", key="test", source={"kind": "custom.v1", "graph": graph("central")}
    )
    combined = team.merge(tmp_path, core, ["left"], {})
    assert set(combined.source.graph["occurrences"]) == {"central", "left"}
    assert core.source.graph == graph("central")
    with pytest.raises(ValueError, match="Duplicate"):
        team.merge(tmp_path, combined, ["left"], {})
    with pytest.raises(ValueError, match="Review"):
        team.merge(tmp_path, core, ["right"], {})
    with pytest.raises(ValueError, match="existing"):
        team.merge(tmp_path, core, ["left"], {"occurrences": {"invalid": {}}})
    adapted = team.merge(
        tmp_path, core, ["left"], {"occurrences": graph("left", -16)["occurrences"]}
    )
    assert adapted.source.graph["occurrences"]["left"]["origin"][0] == -16
    assert combined.source.graph["occurrences"]["left"]["origin"][0] == -10


def test_cancel_all(tmp_path, monkeypatch):
    stopped = []

    async def run():
        barrier = asyncio.Barrier(3)

        async def generate(binary, env, work, job, usage):
            try:
                await barrier.wait()
                await asyncio.Future()
            finally:
                stopped.append(job.name)

        monkeypatch.setattr(team, "generate", generate)
        team.start(tmp_path, plan())
        task = asyncio.create_task(team.supervise(tmp_path, None, {}, lambda *args, **kwargs: None))
        await asyncio.wait_for(barrier.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert set(stopped) == {"left", "right"}
    assert not list(tmp_path.glob("team-output-*"))


def test_token_snapshots():
    run = TurnUsage()
    prior = {
        "total": {"inputTokens": 1500, "outputTokens": 100},
        "last": {"inputTokens": 320, "outputTokens": 50},
    }
    assert run.update(prior)["input"] == 320
    assert run.update(prior)["input"] == 320
    latest = run.update(
        {"total": {"inputTokens": 1660, "outputTokens": 121}, "last": {"inputTokens": 160}}
    )
    assert (latest["input"], latest["output"], latest["peak"]) == (480, 71, 320)
    assert TurnUsage(fresh=True).update(prior)["input"] == 1500
