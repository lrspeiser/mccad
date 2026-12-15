"""Supervise isolated, bounded study workers for the current workspace."""

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from tempfile import NamedTemporaryFile

from pydantic import Field

from .api import outputs, worker_env
from .assembly_edit import Handle
from .assembly_jobs import TERMINAL, Job, execution_slot, status_path
from .design_search import MAX_TRIALS, execute, read_definition, require_base
from .revisions import Missing
from .study import digest
from .validation import Strict


class SubmitStudy(Strict):
    definition: Handle


class JobEvents(Job):
    cursor: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


class JobList(Strict):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


class RetryStudy(Job):
    trial_budget: int = Field(ge=1, le=MAX_TRIALS)


def save(path, value):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        staging = path.with_name(os.path.basename(file.name))
        try:
            json.dump(value, file, allow_nan=False)
            file.close()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def read(path):
    return json.loads(path.read_text())


def first_events(root):
    path = root / "study-events.json"
    if not path.is_file():
        raise Missing("study job does not exist")
    return read(path)


def latest(root):
    path = root / "latest-event.json"
    return read(path) if path.is_file() else first_events(root)[-1]


def history(root, cursor=0, limit=None):
    # Older jobs stored a single array. Keep that prefix immutable and page
    # subsequent atomic snapshots without rewriting prior CAD evidence.
    events = first_events(root)
    last = latest(root)["cursor"]
    end = last if limit is None else min(last, cursor + limit)
    return events[cursor:end] + [
        read(root / "events" / f"{i}.json") for i in range(max(cursor, len(events)) + 1, end + 1)
    ]


def event(root, **details):
    # One writer per job (supervisor, or its worker while the supervisor waits).
    path = root / "study-events.json"
    first = not path.is_file()
    cursor = 1 if first else latest(root)["cursor"] + 1
    entry = details | {"job": root.name, "cursor": cursor, "time": time.time()}
    if first:
        save(path, [entry])
    else:
        (root / "events").mkdir(exist_ok=True)
        save(root / "events" / f"{cursor}.json", entry)
        save(root / "latest-event.json", entry)
    return entry


def status(request):
    root = status_path(request.job)
    current = latest(root)
    if current["state"] not in TERMINAL:
        with (root / "study.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return current
            current = latest(root)
            if current["state"] not in TERMINAL:
                current = event(
                    root,
                    state="failed",
                    phase="interrupted",
                    progress=current["progress"],
                    error="The supervisor or worker exited before recording a result",
                )
    return current


def job_events(request):
    page = history(status_path(request.job), request.cursor, request.limit)
    return {"events": page, "cursor": page[-1]["cursor"] if page else request.cursor}


def job_list(request):
    paths = (outputs() / "jobs").glob("*/study-events.json")
    jobs = sorted(
        ((read(path)[0]["time"], path.parent.name) for path in paths),
        reverse=True,
    )
    page = jobs[request.offset : request.offset + request.limit]
    end = request.offset + len(page)
    return {
        "jobs": [status(Job(job=job)) for _, job in page],
        "next_offset": end if end < len(jobs) else None,
    }


def checkpoints(events):
    return {
        trial["id"]: trial
        for item in events
        for trial in item.get("checkpoint", [])
        if trial["state"] in ("passed", "failed")
    }


def queue(handle, retry=None):
    definition, link = read_definition(handle)
    payload = {
        "kind": "design_study",
        "definition": handle,
        "retry": retry,
        "input": link,
    }
    job = Job(job=digest(payload))
    root = status_path(job.job)
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    with (root / "submit.lock").open("a") as submit_lock:
        fcntl.flock(submit_lock, fcntl.LOCK_EX)
        if not (root / "study-events.json").is_file():
            require_base(definition)
            with (root / "study.lock").open("a") as active:
                fcntl.flock(active, fcntl.LOCK_EX)
                save(root / "study-request.json", payload)
                event(
                    root,
                    state="queued",
                    phase="queue",
                    progress=0,
                    input=link,
                    time_budget_s=definition.time_budget_s,
                    trial_budget=retry["trial_budget"] if retry else definition.trial_budget,
                    backend="local",
                    pareto_backend=definition.pareto_backend,
                    parent=retry["job"] if retry else None,
                )
                try:
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "mccad.study_jobs",
                            "supervise",
                            job.job,
                            str(active.fileno()),
                        ],
                        env=worker_env(),
                        start_new_session=True,
                        pass_fds=(active.fileno(),),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except OSError:
                    event(
                        root,
                        state="failed",
                        phase="launch",
                        progress=0,
                        error="Could not start study supervisor",
                    )
    return status(job)


def submit(request: SubmitStudy):
    return queue(request.definition)


def retry(request: RetryStudy):
    if status(request)["state"] not in {"failed", "cancelled"}:
        raise ValueError("Select a failed or cancelled study job")
    root = status_path(request.job)
    payload = read(root / "study-request.json")
    definition, _ = read_definition(payload["definition"])
    completed = checkpoints(history(root))
    if request.trial_budget > definition.trial_budget - len(completed):
        raise ValueError("Retry budget exceeds the remaining exact trials")
    return queue(payload["definition"], {"job": request.job, "trial_budget": request.trial_budget})


def cancel(request: Job):
    current = status(request)
    root = status_path(request.job)
    if current["state"] not in TERMINAL:
        (root / "cancel").touch()
    return current | {"cancel_requested": (root / "cancel").exists()}


def run(root):
    payload = read(root / "study-request.json")
    definition, link = read_definition(payload["definition"])
    retry = payload["retry"]
    initial = list(checkpoints(history(status_path(retry["job"]))).values()) if retry else []

    def progress(phase, percent, **extra):
        event(root, state="running", phase=phase, progress=percent, **extra)

    if initial:
        progress("resume", 5, checkpoint=initial)
    result = execute(
        definition,
        link,
        progress,
        initial=initial,
        supervised=True,
        additional_budget=retry["trial_budget"] if retry else None,
    )
    save(root / "study-answer.json", {"handle": result["handle"], "study": result["study"]})


def terminate(child):
    try:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=2)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait()


def supervise(root, active):
    slot = execution_slot(root)
    if slot is None:
        event(root, state="cancelled", phase="queue", progress=0)
        return
    first = first_events(root)[0]
    with (
        slot,
        (root / "worker.log").open("w") as log,
        subprocess.Popen(
            [sys.executable, "-m", "mccad.study_jobs", "run", root.name],
            stdout=log,
            stderr=log,
            env=worker_env(),
            start_new_session=True,
            pass_fds=(active, slot.fileno()),
        ) as child,
    ):
        deadline = time.monotonic() + first["time_budget_s"]
        while child.poll() is None:
            cancelled = (root / "cancel").exists()
            if cancelled or time.monotonic() >= deadline:
                terminate(child)
                event(
                    root,
                    state="cancelled" if cancelled else "failed",
                    phase="cancel" if cancelled else "deadline",
                    progress=latest(root)["progress"],
                    error=None if cancelled else "Study execution time budget exhausted",
                )
                return
            time.sleep(0.15)
        answer = root / "study-answer.json"
        if child.returncode or not answer.is_file():
            event(
                root,
                state="failed",
                phase="worker",
                progress=latest(root)["progress"],
                error=f"Study worker exited with code {child.returncode}",
            )
        else:
            result = read(answer)
            failed = bool(result["study"]["worker_errors"])
            event(
                root,
                state="failed" if failed else "complete",
                phase="result",
                progress=100,
                result=result,
                error="One or more exact trials could not be evaluated" if failed else None,
            )


if __name__ == "__main__":
    root = status_path(Job(job=sys.argv[2]).job)
    if sys.argv[1] == "run":
        run(root)
    else:
        try:
            supervise(root, int(sys.argv[3]))
        except (OSError, ValueError, RuntimeError) as error:
            event(root, state="failed", phase="supervisor", progress=0, error=str(error)[:500])
