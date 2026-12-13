"""Deduplicated, cancellable jobs for large imported assembly edits."""

import fcntl
import json
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from pydantic import Field

from .api import outputs, worker_env
from .assembly_edit import AssemblyEdit, Digest
from .revisions import Missing
from .study import digest
from .validation import Strict

TERMINAL = {"complete", "cancelled", "failed"}


class SubmitJob(Strict):
    edit: AssemblyEdit
    attempt: int = Field(default=0, ge=0, le=10000)


class Job(Strict):
    job: Digest


def status_path(job):
    return outputs() / "jobs" / job


def write_status(root, state, **details):
    staging = root / "status.tmp"
    staging.write_text(json.dumps({"job": root.name, "state": state, **details}))
    staging.replace(root / "status.json")


def job_status(request):
    root = status_path(request.job)
    if not (root / "status.json").is_file():
        raise Missing("assembly job does not exist")
    return json.loads((root / "status.json").read_text())


def submit(request):
    job = digest(request.model_dump(mode="json"))
    root = status_path(job)
    root.mkdir(exist_ok=True, parents=True)
    with (root / "submit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (root / "status.json").is_file():
            (root / "request.json").write_text(request.edit.model_dump_json())
            write_status(root, "queued", progress=0)
            try:
                subprocess.Popen(
                    [sys.executable, "-m", "mccad.assembly_jobs", job],
                    env=worker_env(),
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                write_status(root, "failed", error="could not start assembly worker")
                raise
    return job_status(Job(job=job))


def cancel(request):
    root = status_path(request.job)
    current = job_status(request)
    if current["state"] not in TERMINAL:
        (root / "cancel").touch()
    return current | {"cancel_requested": (root / "cancel").exists()}


def execution_slot(root):
    """Poll a project-local pair of file locks, including while cancellation is requested."""
    while not (root / "cancel").exists():
        for index in range(2):
            slot = (root.parent / f"worker-{index}.lock").open("a")
            try:
                fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return slot
            except BlockingIOError:
                slot.close()
        time.sleep(0.15)
    return None


def worker(job):
    root = status_path(job)
    with (root / "execute.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if job_status(Job(job=job))["state"] in TERMINAL:
            return
        slot = execution_slot(root)
        if slot is None:
            write_status(root, "cancelled", progress=0)
            return
        result = root / "result.json"
        with (
            slot,
            (root / "request.json").open() as payload,
            TemporaryDirectory(dir=root) as stage,
            subprocess.Popen(
                [sys.executable, "-m", "mccad.assembly_edit", str(result)],
                stdin=payload,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=worker_env()
                | {
                    "MCCAD_ASSEMBLY_PROGRESS": str(root / "phase.json"),
                    "MCCAD_ASSEMBLY_STAGING": stage,
                },
            ) as child,
        ):
            write_status(root, "running", phase="load", progress=5)
            deadline = time.monotonic() + 1800
            while child.poll() is None:
                if (root / "cancel").exists() or time.monotonic() > deadline:
                    child.terminate()
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    cancelled = (root / "cancel").exists()
                    write_status(
                        root,
                        "cancelled" if cancelled else "failed",
                        error=None if cancelled else "worker timeout",
                    )
                    return
                phase = root / "phase.json"
                if phase.is_file():
                    write_status(root, "running", **json.loads(phase.read_text()))
                time.sleep(0.15)
            if child.returncode or not result.is_file():
                write_status(
                    root, "failed", error=f"assembly worker exited with code {child.returncode}"
                )
                return
            answer = json.loads(result.read_text())
            if "result" in answer:
                write_status(root, "complete", progress=100, result=answer["result"])
            else:
                write_status(root, "failed", error=answer.get("invalid") or answer.get("missing"))


if __name__ == "__main__":
    current = Job(job=sys.argv[1])
    try:
        worker(current.job)
    except (OSError, ValueError, RuntimeError) as exc:
        write_status(status_path(current.job), "failed", error=str(exc))
