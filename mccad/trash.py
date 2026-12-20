"""Permanently remove only objects owned by the current, confirmed Mac Trash."""

import fcntl
import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path

NAME = r"[a-z][a-z0-9_-]{0,47}"
RUN = r"[a-f0-9]{32}"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def scope(record):
    return record.get("project"), record.get("branch") or "main"


def checked(path):
    if not path.is_absolute() or ".." in path.parts or path.resolve() != path:
        raise ValueError(f"Cannot empty Trash through a linked or invalid path ({path.name})")
    return path


def read(file):
    return json.loads(file.read_bytes()) if checked(file).exists() else {}


def replace(file, data):
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as stream:
        stream.write(data)
    Path(stream.name).replace(file)


def step_files(studio, projects, paths, locks):
    if not projects:
        return set()
    removed, shared, threads, missing = set(), set(), set(), set(projects)
    for file in checked(studio / "boards").glob("*/state.json"):
        thread = file.parent.name
        project = "step-" + digest(str(studio / thread))[:32]
        if project not in projects:
            shared.add(read(file)["source"])
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread):
            raise ValueError("Invalid STEP board identifier")
        lock = locks.enter_context(checked(file.parent / "lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = read(file)
        if (state.get("job") or {}).get("status") in {"reading", "checking", "exporting"}:
            raise ValueError("Finish or cancel the STEP board job before emptying Trash")
        removed.add(state["source"])
        missing.remove(project)
        threads.add(thread)
        paths.update([file.parent, studio / "chats" / thread])
    if missing:
        raise ValueError("Switch to the original STEP storage folder or restore the missing board")
    for source in removed - shared:
        if re.fullmatch(RUN, source):
            paths.update([studio / "imports" / source, studio / "imports" / (source + ".step")])
    return threads


def revisions(db, designs, runs, protected):
    """Keep every revision reachable from a surviving branch, including restore sources."""
    for project in {p for p, _ in designs}:
        branches = {b for p, b in designs if p == project}
        heads = dict(
            db.execute(
                "SELECT name,revision FROM cad.revision_branches WHERE project=?", (project,)
            )
        )
        if "main" in branches and heads.keys() - branches:
            raise ValueError(f"Move all branches of {project} to Trash together, or restore main")
        records = {
            rev: json.loads(raw)
            for rev, raw in db.execute(
                "SELECT revision,record FROM cad.revisions WHERE project=? ORDER BY seq", (project,)
            )
        }
        if records:
            heads.setdefault("main", next(reversed(records)))

        def ancestry(names, heads=heads, records=records):
            stack = [heads[b] for b in names if b in heads]
            seen = set()
            while stack:
                rev = stack.pop()
                if rev not in seen:
                    seen.add(rev)
                    row = records[rev]
                    stack.extend(
                        row[k] for k in ("parent", "merge_parent", "restored_from") if row.get(k)
                    )
            return seen

        if "main" in branches:
            deleted = records.keys()
            db.execute("DELETE FROM cad.project_imports WHERE project=?", (project,))
        else:
            deleted = ancestry(branches) - ancestry(heads.keys() - branches)
        for branch in branches:
            args = (project, branch)
            for (handle,) in db.execute(
                "SELECT handle FROM cad.review_receipts WHERE project=? AND branch=?", args
            ):
                runs.add(handle.partition(".")[0])
            for table in ("review_sources", "review_receipts", "branch_imports"):
                db.execute(f"DELETE FROM cad.{table} WHERE project=? AND branch=?", args)
            db.execute("DELETE FROM cad.revision_branches WHERE project=? AND name=?", args)
        for table in ("revision_commands", "revisions"):
            db.executemany(
                f"DELETE FROM cad.{table} WHERE project=? AND revision=?",
                ((project, rev) for rev in deleted),
            )
    protected.update(
        row[0].partition(".")[0] for row in db.execute("SELECT handle FROM cad.review_receipts")
    )


def workflow(db, workspace, keys, paths, protected):
    removed, keep = set(), set()
    for p, b, raw in db.execute("SELECT project,branch,body FROM flow.workflow"):
        deleting = (p, b) in keys
        if not deleting:
            protected.update(re.findall(RUN, raw))
        for item in json.loads(raw).get("attachments", []):
            name = item["id"] + item["extension"]
            if not re.fullmatch(r"[a-f0-9]{64}\.[a-zA-Z0-9]+", name):
                raise ValueError("Invalid attachment in project storage")
            bucket = removed if deleting else keep
            bucket.add(name)
            if name.endswith(".pdf"):
                bucket.add(item["id"] + ".pages.json")
    db.executemany("DELETE FROM flow.workflow WHERE project=? AND branch=?", keys)
    paths.update(workspace / "workflow-files" / file for file in removed - keep)


def local_files(workspace, keys, steps, runs, protected, threads, paths):
    desktop = workspace / "desktop"
    placement = workspace / "placement-chats" / "desktop"
    turns = set()
    # Drop local links and cached ciphertext, never the peer or GitHub copy.
    for file in checked(workspace / "sharing").glob("*.json"):
        if re.fullmatch(r"[0-9a-f]{64}", file.stem) and scope(read(file)) in keys:
            paths.update([file, file.with_suffix(".snapshot")])
    for base in (desktop, placement):
        for project, branch in keys:
            if (base == placement) != (project in steps):
                continue
            paths.update(
                [
                    base / "conversations" / project / (branch + ".json"),
                    base / "briefs" / project / (branch + ".md"),
                ]
            )
        for file in checked(base / "conversations").glob("*/*.json"):
            if file not in paths:
                protected.update(re.findall(RUN, checked(file).read_text()))
        active = base / "chat-history.json"
        if scope(read(active)) in keys:
            paths.add(active)
        for folder, record in ((base / "chats", "context.json"), (base / "sketches", "ink.json")):
            for file in checked(folder).glob("*/" + record):
                if re.fullmatch(RUN, file.parent.name) and scope(read(file)) in keys:
                    paths.add(file.parent)
                    if record == "context.json":
                        turns.add(file.parent.name)
    for file in checked(workspace / "agent-sessions").glob("*/context.json"):
        if re.fullmatch(RUN, file.parent.name) and scope(read(file)) in keys:
            paths.add(file.parent)
    for file in checked(desktop / "traces").glob("*.jsonl"):
        with checked(file).open() as stream:
            if json.loads(stream.readline() or "{}").get("turn") in turns:
                paths.add(file)
    for file in checked(workspace / "v2").glob("*/manifest.json"):
        if not re.fullmatch(RUN, file.parent.name):
            continue
        data = read(file)
        owner = read(file.parent / "provenance.json").get("project") or data.get("project")
        if (owner, data.get("branch") or "main") in keys:
            runs.add(file.parent.name)
    if runs & protected:
        raise ValueError(
            "A review is still referenced by another project. Restore it or remove the reference first."
        )
    for run in runs:
        if not re.fullmatch(RUN, run):
            raise ValueError("Invalid saved review identifier")
        paths.update([workspace / "v2" / run, desktop / "engineering" / run])
    for name in ("present.json", "selection.json"):
        if read(desktop / name).get("run") in runs:
            paths.add(desktop / name)
    active = checked(desktop / "active-placement")
    if active.exists() and active.read_text().strip() in threads:
        paths.add(active)
    panels = (
        [f"{p}/{b}" for p, b in keys]
        + ["step/" + t for t in threads]
        + ["result/" + r for r in runs]
    )
    for suffix in (".json", ".results"):
        paths.update(desktop / "panel-activity" / (digest(key) + suffix) for key in panels)


def commit(db, index, previous, updated, paths):
    # Rename on the same filesystem. A failed move, write or commit restores
    # the original files while SQLite rolls its attached databases back.
    moved = []
    trash_dirs = {}
    wrote = False
    try:
        for path in sorted(paths):
            if not checked(path).exists():
                continue
            if path.parent not in trash_dirs:
                trash_dirs[path.parent] = Path(tempfile.mkdtemp(prefix=".purge-", dir=path.parent))
            target = trash_dirs[path.parent] / path.name
            path.rename(target)
            moved.append((path, target))
        if index.read_bytes() != previous:
            raise ValueError("Trash changed during removal")
        replace(index, json.dumps(updated).encode())
        wrote = True
        db.commit()
    except BaseException:
        if wrote:
            replace(index, previous)
        for path, target in reversed(moved):
            target.rename(path)
        for directory in trash_dirs.values():
            directory.rmdir()
        raise
    for directory in trash_dirs.values():
        try:
            shutil.rmtree(directory)
        except OSError as error:
            raise RuntimeError(
                f"Project removed, but disk cleanup failed for {directory}"
            ) from error
    for original, _ in moved:
        if original.parent.parent.name in {"briefs", "conversations"}:
            # Remove empty project-named directories. Surviving branches keep theirs.
            try:
                original.parent.rmdir()
            except OSError:
                pass
    return len(moved)


def empty_trash(workspace, studio, *, expected_ids, confirm):
    try:
        return _empty_trash(workspace, studio, expected_ids=expected_ids, confirm=confirm)
    except (sqlite3.Error, KeyError, TypeError) as error:
        raise ValueError("Cannot verify project records. Check storage and retry.") from error


def _empty_trash(workspace, studio, *, expected_ids, confirm):
    index = checked(workspace / "desktop" / "file-trash.json")
    previous = index.read_bytes()
    saved = json.loads(previous)
    ids = [entry["id"] for entry in saved["entries"]]
    if confirm is not True or not ids or ids != expected_ids or len(ids) != len(set(ids)):
        raise ValueError("Trash changed or removal was not confirmed")
    snapshot = read(index.with_name("files.json")).get("library", {})
    if snapshot.get("active") in ids or set(ids).intersection(
        row["id"] for row in snapshot.get("files", [])
    ):
        raise ValueError("Close the active file before emptying Trash")
    native, steps, runs, paths, protected = set(), set(), set(), set(), set()
    for key in ids:
        if found := re.fullmatch(f"design/({NAME})/({NAME})", key):
            native.add(found.groups())
        elif found := re.fullmatch(f"step/(step-{RUN})", key):
            steps.add(found[1])
        elif found := re.fullmatch(f"review/({RUN})", key):
            runs.add(found[1])
        else:
            raise ValueError("Unknown Trash entry. Restore it and try again")
    keys = native | {(p, "main") for p in steps}
    with ExitStack() as locks, closing(sqlite3.connect(":memory:", timeout=5)) as db, db:
        sharing = checked(workspace / "sharing")
        if sharing.is_dir():
            lock = locks.enter_context(checked(sharing / ".workspace.lock").open("ab"))
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Finish project sharing before emptying Trash") from exc
        threads = step_files(studio, steps, paths, locks)
        stores = {
            "cad": "v2/designs.sqlite",
            "flow": "workflows.sqlite",
            "stock": "desktop/inventory.sqlite",
        }
        attached = set()
        for alias, name in stores.items():
            path = checked(workspace / name)
            if path.exists():
                for suffix in ("-wal", "-shm", "-journal"):
                    checked(Path(str(path) + suffix))
                db.execute(f"ATTACH DATABASE ? AS {alias}", (str(path),))
                attached.add(alias)
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        if "cad" in attached:
            revisions(db, native, runs, protected)
        if "flow" in attached:
            workflow(db, workspace, keys, paths, protected)
        local_files(workspace, keys, steps, runs, protected, threads, paths)
        if "stock" in attached:
            for (name,) in list(db.execute("SELECT DISTINCT scope FROM stock.counts")):
                parts = name.split("/")
                if name in ids or (
                    len(parts) == 3
                    and (
                        (parts[0] == "step" and parts[1] in threads)
                        or (parts[0] == "design" and parts[1] in runs)
                    )
                ):
                    db.execute("DELETE FROM stock.counts WHERE scope=?", (name,))
        count = commit(db, index, previous, saved | {"entries": []}, paths)
    return {"deleted": len(ids), "removed_paths": count}
