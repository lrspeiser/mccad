"""Background STEP jobs. The chat owns dispatch, and each job owns exactly one revision."""

import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from .session import change, current, folder, state

PENDING = {"queued", "starting", "writing", "checking"}


def row(data, revision):
    item = next((r for r in data["revisions"] if r["id"] == revision), None)
    if not item or not re.fullmatch(r"r\d+-[a-f0-9]{8}", item["path"]):
        raise ValueError("Unknown revision")
    return item


def eligible(item):
    return item["passed"] and item.get("audit", {}).get("ok", True)


def missed(job):
    if job["status"] not in PENDING:
        return False
    if time.time() - job["queued"] > 1800:
        return True
    if not job.get("pid"):
        return time.time() - job["queued"] > 45
    try:
        os.kill(job["pid"], 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def schedule(item):
    if not eligible(item):
        raise ValueError("Resolve the failed checks before exporting.")
    if item.get("receipt"):
        return item["receipt"]
    job = item.get("export")
    if not job or job["status"] not in PENDING or missed(job):
        job = item["export"] = {"id": uuid.uuid4().hex, "queued": time.time(), "status": "queued"}
    return {
        "revision": item["id"],
        "status": job["status"],
        "background": True,
        "message": "STEP requested. The app will show the file only after verification. You can finish this reply now.",
    }


def request(thread, token):
    def enqueue(s):
        current(s, token)
        item = row(s, s["active"])
        if item["turn"] != token:
            raise ValueError("Only export a passing revision of this turn")
        return schedule(item)

    return change(thread, enqueue)


def retry(thread, revision):
    def again(s):
        item = row(s, revision)
        job = item.get("export")
        if not job or not (job["status"] == "failed" or missed(job)):
            raise ValueError("Retry is only available for a failed job")
        return schedule(item)

    result = change(thread, again)
    launch(thread)
    return result


def cancel(s, token):
    for item in s["revisions"]:
        if item["turn"] == token and item.get("export", {}).get("status") in PENDING:
            item["export"].update(status="cancelled", finished=time.time())


def update_job(s, revision, key):
    item = row(s, revision)
    job = item.get("export", {})
    if job.get("id") != key or job.get("status") not in PENDING:
        raise ValueError("Superseded or stopped export")
    return item, job


def fail(thread, revision, key, exc):
    def update(s):
        job = row(s, revision).get("export", {})
        if job.get("id") == key and job.get("status") in PENDING:
            job.update(status="failed", finished=time.time(), error=str(exc)[:320])

    change(thread, update)


def start(thread, revision, key):
    def claim(s):
        job = row(s, revision).get("export", {})
        if job.get("id") != key or job.get("status") != "queued":
            return False
        job.update(status="starting", started=time.time())
        return True

    if not change(thread, claim):
        return
    app = os.getenv("MCCAD_EXECUTABLE")
    cmd = [app, "--studio-export"] if app else [sys.executable, "-m", "mccad.studio.exports"]
    try:
        # Do not hold the agent's or the client's stdio pipes open.
        with (folder(thread) / "step.log").open("ab") as log:
            proc = subprocess.Popen(
                [*cmd, thread, str(revision), key],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                close_fds=True,
            )
        import threading

        threading.Thread(target=proc.wait, daemon=True).start()
    except OSError as exc:
        fail(thread, revision, key, exc)


def launch(thread, snapshot=None):
    for item in (snapshot or state(thread))["revisions"]:
        job = item.get("export", {})
        if job.get("status") == "queued":
            start(thread, item["id"], job["id"])


def build(item, scratch, checking):
    import cadquery as cq

    from .design import assembly
    from .stock import digest

    groups = assembly(item)
    frame = scratch / "frame.step"
    file = scratch / "drivebase.step"
    cq.exporters.export(
        cq.Compound.makeCompound(
            [shape for name, shape, _, _ in groups if name.startswith("rail-")]
        ),
        str(frame),
    )
    design = cq.Assembly(name="KitBot replacement drivebase")
    count = 0
    for name, shape, loc, color in groups:
        design.add(shape, name=name, color=cq.Color(color), loc=loc)
        count += len(shape.Solids())
    design.export(str(file), exportType="STEP")
    checking()
    rails = cq.importers.importStep(str(frame)).solids().vals()
    if len(rails) != 4 or not all(t.isValid() for t in rails):
        raise ValueError("Frame STEP failed four-solid readback")
    back = cq.importers.importStep(str(file)).solids().vals()
    if len(back) != count:
        raise ValueError(f"STEP solids changed, {len(back)} instead of {count}")
    return {
        "revision": item["id"],
        "sha256": digest(file),
        "solids": len(back),
        "frame_solids": len(rails),
        "readback": "Solid count and separate frame validity checked",
        "scope": "Drivebase layout with original battery group held as reserved space. Battery supports, upper frame, fasteners and dynamic fit still need work.",
    }


def run(thread, revision, key):
    def begin(s):
        item, job = update_job(s, revision, key)
        if job["status"] != "starting":
            raise ValueError("Job already claimed")
        job.update(status="writing", pid=os.getpid(), writing=time.time())
        return item

    try:
        item = change(thread, begin)
    except ValueError:
        return
    try:
        dest = folder(thread) / item["path"]

        def checking():
            def mark(s):
                _, job = update_job(s, revision, key)
                job.update(status="checking", checking=time.time())

            change(thread, mark)

        with tempfile.TemporaryDirectory(dir=dest, prefix=".step-") as tmp:
            scratch = Path(tmp)
            receipt = build(item, scratch, checking)

            def publish(s):
                rev, job = update_job(s, revision, key)
                if (
                    rev["turn"] != item["turn"]
                    or not eligible(rev)
                    or rev["parameters"] != item["parameters"]
                ):
                    raise ValueError("Revision no longer qualifies for export")
                for file in ["frame.step", "drivebase.step"]:
                    (scratch / file).replace(dest / file)
                job.update(status="ready", finished=time.time())
                rev["receipt"] = {**receipt, "file": str(dest / "drivebase.step")}

            change(thread, publish)
    except Exception as exc:  # noqa: BLE001 - An isolated worker must report every failure.
        fail(thread, revision, key, exc)


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]), sys.argv[3])
