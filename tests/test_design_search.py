"""Search evidence stays reproducible and survives a disconnected caller."""

import json
import time
from pathlib import Path

import pytest

from mccad.assembly_jobs import Job
from mccad.change import Accept, accept
from mccad.design_search import (
    MaterializeCandidate,
    StudyDefinition,
    StudyPage,
    screen,
    study_define,
    study_materialize,
    study_results,
)
from mccad.revisions import Missing, Read, StaleHead, read
from mccad.study_jobs import (
    JobEvents,
    JobList,
    RetryStudy,
    SubmitStudy,
    cancel,
    job_events,
    job_list,
    retry,
    status,
    submit,
)

TERMINAL = {"complete", "failed", "cancelled"}


def study(tmp_path, monkeypatch, name, **overrides):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    brief = json.loads(Path(f"examples/synthesis/{name}.json").read_text())
    return StudyDefinition(project=brief["project"], requirement=brief["requirement"], **overrides)


def wait(job):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        current = status(job)
        if current["state"] in TERMINAL:
            return current
        time.sleep(0.1)
    cancel(job)
    pytest.fail("study job did not finish")


def test_screen_fixed_budget(tmp_path, monkeypatch):
    ranked = study(tmp_path, monkeypatch, "support", trial_budget=3)
    all_rows, frontier, summary = screen(ranked)
    rows, uniform_front, uniform = screen(ranked.model_copy(update={"strategy": "uniform"}))
    assert (all_rows, frontier) == (rows, uniform_front)
    assert len({row["id"] for row in rows}) == summary["screened"] == 416
    assert set(summary["architectures"]) == {"plate", "tee", "channel", "box"}
    assert len(uniform["planned_trials"]) == len(summary["planned_trials"]) == 3
    assert uniform["planned_trials"] != summary["planned_trials"]
    bounded = screen(ranked.model_copy(update={"screen_budget": 30}))[2]
    assert bounded["screened"] == 30 and bounded["budget_reached"]


def test_checked_study_requires_separate_commit(tmp_path, monkeypatch):
    definition = study(tmp_path, monkeypatch, "compute", trial_budget=1)
    request = SubmitStudy(definition=study_define(definition)["handle"])
    job = Job(job=submit(request)["job"])
    assert submit(request)["job"] == job.job
    current = wait(job)
    assert current["state"] == "complete", current
    handle = current["result"]["handle"]
    report = study_results(StudyPage(handle=handle, view="verified"))
    chosen = report["rows"][0]
    assert chosen["exact"]["state"] == "passed"
    assert (tmp_path / "v2" / chosen["exact"]["asset"]["run"] / "assembly.step").is_file()
    with pytest.raises(Missing):
        read(Read(project=definition.project))
    with pytest.raises(ValueError, match="passed all exact checks"):
        study_materialize(MaterializeCandidate(handle=handle, candidate="a" * 24))
    selected = MaterializeCandidate(handle=handle, candidate=chosen["id"])
    preview = study_materialize(selected)
    assert preview["can_commit"]
    applied = accept(
        Accept(
            project=definition.project,
            preview=preview["handle"],
            revision=preview["revision"],
        )
    )
    assert applied["revision"] == read(Read(project=definition.project))["revision"]
    with pytest.raises(StaleHead):
        study_materialize(selected)
    assert job_list(JobList())["jobs"][0]["job"] == job.job
    first = job_events(JobEvents(job=job.job, limit=2))
    rest = job_events(JobEvents(job=job.job, cursor=first["cursor"]))
    assert [e["cursor"] for e in first["events"] + rest["events"]] == list(
        range(1, current["cursor"] + 1)
    )


def test_cancel_retries_under_explicit_budget(tmp_path, monkeypatch):
    definition = study(tmp_path, monkeypatch, "compute", trial_budget=1)
    request = SubmitStudy(definition=study_define(definition)["handle"])
    job = Job(job=submit(request)["job"])
    assert cancel(job)["cancel_requested"]
    assert wait(job)["state"] == "cancelled"
    with pytest.raises(ValueError, match="remaining exact trials"):
        retry(RetryStudy(job=job.job, trial_budget=2))
    resumed = retry(RetryStudy(job=job.job, trial_budget=1))
    assert resumed["job"] != job.job
    assert wait(Job(job=resumed["job"]))["state"] == "complete"
