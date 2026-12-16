import hashlib
import json
import shutil
import sqlite3
import sys
import zipfile

import pytest

from mccad import components, trash
from mccad.revisions import ledger


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data))
    return path


def prepare(root, *keys):
    file = save(
        root / "desktop/file-trash.json",
        {"entries": [{"id": key} for key in keys], "restoredReviews": []},
    )
    return file, {"expected_ids": list(keys), "confirm": True}


def test_trash_is_scoped(tmp_path, monkeypatch):
    root = tmp_path
    monkeypatch.setenv("MCCAD_OUT", str(root))
    index, args = prepare(root, "design/box/main")
    desktop = root / "desktop"
    one = {"project": "box"}
    other = {"project": "left"}
    run = "d" * 32
    turn = "f" * 32
    original = save(root / "original.step", one)
    cache = save(root / "desktop/conversations/left/main.json", other)
    sharing = root / "sharing"
    other_link = save(sharing / ("b" * 64 + ".json"), other)
    device = save(sharing / "owner.key", {})
    paths = [
        save(sharing / ("a" * 64 + ".json"), one),
        save(sharing / ("a" * 64 + ".snapshot"), {}),
        save(desktop / "conversations/box/main.json", one),
        save(desktop / "briefs/box/main.md", one),
        save(desktop / "chat-history.json", one),
        save(desktop / "chats" / turn / "context.json", one),
        save(desktop / "traces" / "trace.jsonl", {"turn": turn}),
        save(desktop / "sketches" / turn / "ink.json", one),
        save(root / "agent-sessions" / turn / "context.json", one),
        save(desktop / "engineering" / run / "check.json", one),
        save(root / "v2" / run / "provenance.json", one),
        save(root / "v2" / run / "manifest.json", {"revision": "123"}),
        save(root / "v2" / run / "model.step", one),
        save(desktop / "panel-activity" / (trash.digest("box/main") + ".json"), one),
    ]
    with ledger() as db:
        db.execute("INSERT INTO revisions VALUES(1,'box','id','key','sha','{}')")
        db.execute("INSERT INTO revision_commands VALUES('box','key','sha','id')")
        db.execute("INSERT INTO revisions VALUES(2,'left','id2','key','sha','{}')")
    with sqlite3.connect(desktop / "inventory.sqlite") as db:
        db.execute("CREATE TABLE counts(scope TEXT)")
        db.executemany(
            "INSERT INTO counts VALUES (?)", [("design/box/main",), ("design/left/main",)]
        )
    a = {"id": "a" * 64, "extension": ".pdf"}
    b = {"id": "b" * 64, "extension": ".pdf"}
    for ext in (".pdf", ".pages.json"):
        paths.append(save(root / "workflow-files" / (a["id"] + ext), one))
        save(root / "workflow-files" / (b["id"] + ext), other)
    with sqlite3.connect(root / "workflows.sqlite") as db:
        db.execute("CREATE TABLE workflow(project TEXT,branch TEXT,body TEXT)")
        for project, attachments in [("box", [a, b]), ("left", [b])]:
            db.execute(
                "INSERT INTO workflow VALUES(?,'main',?)",
                (project, json.dumps({"attachments": attachments})),
            )
    with pytest.raises(ValueError):
        trash.empty_trash(root, root / "studio", expected_ids=args["expected_ids"], confirm=False)
    with pytest.raises(ValueError):
        trash.empty_trash(root, root / "studio", expected_ids=["design/left/main"], confirm=True)
    # Failure after files were staged must roll back both paths and SQL.
    with monkeypatch.context() as patch:

        def fail(*args):
            raise OSError("disk full")

        patch.setattr(trash, "replace", fail)
        with pytest.raises(OSError, match="disk full"):
            trash.empty_trash(root, root / "studio", **args)
    with ledger() as db:
        assert db.execute("SELECT count(*) FROM revisions").fetchone()[0] == 2
    assert all(path.exists() for path in paths)
    assert trash.empty_trash(root, root / "studio", **args)["deleted"] == 1
    assert json.loads(index.read_bytes())["entries"] == []
    assert not any(path.exists() for path in paths)
    assert other_link.exists() and device.exists()
    assert cache.exists() and original.exists()
    assert len(list((root / "workflow-files").iterdir())) == 2
    with ledger() as db:
        assert db.execute("SELECT project FROM revisions").fetchone()[0] == "left"
        assert not list(db.execute("SELECT * FROM revision_commands"))
    with sqlite3.connect(root / "workflows.sqlite") as db:
        assert list(db.execute("SELECT project FROM workflow")) == [("left",)]
    with sqlite3.connect(desktop / "inventory.sqlite") as db:
        assert list(db.execute("SELECT scope FROM counts")) == [("design/left/main",)]


def test_branch_and_link_protection(tmp_path, monkeypatch):
    root = tmp_path / "store"
    monkeypatch.setenv("MCCAD_OUT", str(root))
    with ledger() as db:
        for i, rev in enumerate(("base", "part", "merged", "experiment")):
            record = [
                {},
                {"parent": "base"},
                {"parent": "base", "merge_parent": "part"},
                {"parent": "part"},
            ][i]
            db.execute(
                "INSERT INTO revisions VALUES(?,'desk',?,?,'sha',?)",
                (i, rev, rev, json.dumps(record)),
            )
        db.executemany(
            "INSERT INTO revision_branches VALUES('desk',?,?,'base')",
            [("main", "merged"), ("alt", "experiment")],
        )
    _, args = prepare(root, "design/desk/main")
    with pytest.raises(ValueError, match="branches"):
        trash.empty_trash(root, root / "studio", **args)
    _, args = prepare(root, "design/desk/alt")
    original = save(tmp_path / "outside/desk/alt.json", {})
    link = root / "desktop/conversations"
    link.symlink_to(tmp_path / "outside", target_is_directory=True)
    with pytest.raises(ValueError, match="linked"):
        trash.empty_trash(root, root / "studio", **args)
    link.unlink()
    trash.empty_trash(root, root / "studio", **args)
    assert original.exists()
    with ledger() as db:
        assert {r[0] for r in db.execute("SELECT revision FROM revisions")} == {
            "merged",
            "part",
            "base",
        }
        assert {r[0] for r in db.execute("SELECT name FROM revision_branches")} == {"main"}


def test_step_import_lifetime(tmp_path):
    studio = tmp_path / "boards-store"
    source = "a" * 32
    raw = save(studio / "imports" / (source + ".step"), {})
    cache = save(studio / "imports" / source / "geometry.bin", {})
    for name in ("board1", "board2"):
        save(
            studio / "boards" / name / "state.json", {"source": source, "job": {"status": "ready"}}
        )
    for name in ("board1", "board2"):
        project = "step-" + trash.digest(str(studio / name))[:32]
        placement = save(
            tmp_path / "placement-chats/desktop/conversations" / project / "main.json",
            {"project": project},
        )
        _, args = prepare(tmp_path, "step/" + project)
        trash.empty_trash(tmp_path, studio, **args)
        assert not placement.exists() and not (studio / "boards" / name).exists()
        assert raw.exists() == cache.exists() == (name == "board1")


def test_verified_install_and_repair(tmp_path, monkeypatch):
    archive = tmp_path / "pinned.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("part.py", b"pass")
    pack = {
        "modules": ["part"],
        "sha256": components.checksum(archive),
        "size": archive.stat().st_size,
        "filename": archive.name,
        "label": "Test",
        "files": {"part.py": [hashlib.sha256(b"pass").hexdigest(), 4, 0o644]},
    }

    def loader():
        return components.LibraryLoader(
            {"tag": "test", "packs": {"geometry": pack}}, tmp_path / "cache"
        )

    monkeypatch.setattr(sys, "path", sys.path.copy())

    def corrupt(url, dest, size):
        dest.write_bytes(b"damaged")

    monkeypatch.setattr(components, "download", corrupt)
    with pytest.raises(RuntimeError, match="checksum"):
        loader().ensure("geometry")
    assert not loader().directory("geometry").exists()
    calls = []

    def fetch(url, dest, size):
        calls.append(url)
        shutil.copy(archive, dest)

    monkeypatch.setattr(components, "download", fetch)
    install = loader().ensure("geometry")
    assert loader().ensure("geometry") == install and len(calls) == 1
    (install / "part.py").write_text("evil")
    assert loader().ensure("geometry") == install and len(calls) == 2
    assert (install / "part.py").read_text() == "pass"
    (install / "injected.py").write_text("evil")
    loader().ensure("geometry")
    assert len(calls) == 3 and not (install / "injected.py").exists()
