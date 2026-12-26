"""The file picker grants scope. Chat and external MCP may only consume it."""

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from mccad import project_sources as ps
from mccad.cad_ingest import UploadSource, upload_path
from mccad.chat_tools import profile
from mccad.design_workflow import WorkflowProject


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    for key in ("MCCAD_PROJECTS", "MCCAD_TEAM"):
        monkeypatch.delenv(key, raising=False)
    root = tmp_path / "CAD"
    root.mkdir()
    return WorkflowProject(project="bracket"), root


def connect(scope, path, provider="Google Drive"):
    return ps.configure(
        {"scope": scope.model_dump(), "operation": "connect", "provider": provider}, path
    )["connected"]["source"]


def test_folder_isolation_and_disconnect(setup):
    scope, root = setup
    folder = root / "drawings"
    folder.mkdir()
    private = root.parent / "private.txt"
    private.write_text("other folder")
    (folder / "notes.md").write_text("ok\n" + "é" * 10005)
    (folder / "parts.csv").write_text("a,b")
    for name in [".env.json", "credentials.json", "run.py", "customer-secrets.txt"]:
        (folder / name).write_text("excluded")
    (folder / "alias.txt").symlink_to(private)
    (folder / "outside").symlink_to(root.parent)
    key = connect(scope, root)

    def request(operation="read", path="drawings/notes.md", **kw):
        return ps.SourceQuery(action=operation, source=key, path=path, **kw)

    assert str(root) not in json.dumps(ps.connections(scope))
    page = ps.access(scope, request("browse", "drawings"))
    assert sorted(r["name"] for r in page["entries"]) == ["notes.md", "parts.csv"]
    first = ps.access(scope, request())
    assert first["next_offset"] == 10000
    rest = ps.access(scope, request(offset=first["next_offset"], expected_sha256=first["sha256"]))
    assert rest["untrusted_text"] == "é" * 8
    (folder / "notes.md").write_text("updated")
    with pytest.raises(ValueError, match="changed"):
        ps.access(scope, request(expected_sha256=first["sha256"]))
    for path in [
        "drawings/alias.txt",
        "drawings/outside/private.txt",
        "../private.txt",
        "drawings/credentials.json",
        "drawings/.env.json",
        "/private.txt",
        "drawings/run.py",
    ]:
        with pytest.raises(ValueError):
            ps.access(scope, request(path=path))
    for other in [
        WorkflowProject(project="other"),
        WorkflowProject(project="bracket", branch="alt"),
    ]:
        assert ps.connections(other) == []
        with pytest.raises(ValueError, match="not connected"):
            ps.access(other, request())
    ps.configure({"operation": "disconnect", "source": key, "scope": scope.model_dump()})
    with pytest.raises(ValueError, match="not connected"):
        ps.access(scope, request())
    assert (folder / "notes.md").read_text() == "updated"


def test_stage_real_single_step(setup):
    scope, root = setup
    item = root / "frame.stp"
    item.write_bytes(Path("website/assets/fixture-clear.step").read_bytes())
    key = connect(scope, item, "CAD exports")
    q = ps.SourceQuery(action="stage", source=key)
    staged = ps.access(scope, q)
    assert staged["next_tool"] == "cad_import"
    ref = UploadSource(**staged["registered"])
    assert (upload_path(ref) / "source.step").read_bytes() == item.read_bytes()
    with pytest.raises(ValueError, match="single file"):
        ps.access(scope, q.model_copy(update={"path": "other.step"}))
    item.rename(root / "old.stp")
    item.write_bytes(b"new")
    with pytest.raises(ValueError, match="replaced"):
        ps.access(scope, q)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com.evil.test/org/a",
        "http://github.com/org/repo",
        "https://name@github.com/org/a",
        "https://github.com/org/repo?token=test",
        "https://github.com/org/repo/tree/main/x/%2e%2e/other",
        "https://github.com/org/repo/issues/1",
    ],
)
def test_only_scoped_github_locations(url):
    with pytest.raises(ValueError):
        ps.parse_github(url)


def test_git_folder_snapshot_and_refresh(setup, monkeypatch):
    scope, _ = setup
    revisions = ["a" * 40, "b" * 40]

    def entry(name, sha, mode="040000", kind="tree"):
        return {"path": name, "sha": sha, "mode": mode, "type": kind}

    class Client:
        revision = revisions[0]

        def api(self, path, raw=False):
            assert path.startswith("/repos/org/example/")
            tail = path.removeprefix("/repos/org/example/")
            if tail == "commits/main":
                return {"sha": self.revision, "commit": {"tree": {"sha": self.revision}}}
            if tail in ["git/trees/" + s for s in revisions]:
                return {"tree": [entry("part", "c" * 40 if tail.endswith("a") else "d" * 40)]}
            if tail.startswith("git/trees/"):
                return {
                    "tree": [
                        entry(
                            "spec.md",
                            "e" * 40 if tail.endswith("c") else "f" * 40,
                            "100644",
                            "blob",
                        ),
                        entry("alias.md", "0" * 40, "120000", "blob"),
                        entry("submodule", "1" * 40, "160000", "commit"),
                    ]
                }
            assert raw and tail.startswith("git/blobs/")
            return b"v1" if tail.endswith("e") else b"v2"

        def close(self):
            pass

    monkeypatch.setattr(ps, "github_client", lambda expected=None: (Client(), "42"))
    req = {
        "scope": scope.model_dump(),
        "operation": "connect",
        "provider": "GitHub",
        "url": "https://github.com/org/example/tree/main/part",
    }
    key = ps.configure(req)["connected"]["source"]
    assert len(ps.access(scope, ps.SourceQuery(action="browse", source=key))["entries"]) == 1
    Client.revision = revisions[1]
    query = ps.SourceQuery(action="read", source=key, path="spec.md")
    assert ps.access(scope, query)["untrusted_text"] == "v1"
    assert ps.configure(req)["connected"]["source"] == key
    assert len(ps.connections(scope)) == 1
    assert ps.access(scope, query)["untrusted_text"] == "v2"


def test_chat_bound_to_own_project(setup, tmp_path):
    scope, root = setup
    (root / "readme.md").write_text("test read")
    key = connect(scope, root)
    (tmp_path / "context.json").write_text(scope.model_dump_json())
    server = profile(tmp_path)

    async def exercise():
        assert "project_sources" in {t.name for t in await server.list_tools()}
        args = {"action": "read", "path": "readme.md", "source": key}
        result = await server.call_tool("project_sources", {"request": args})
        assert "test read" in str(result)
        for extra in [{"action": "connect"}, {"project": "other"}, {"url": "https://example.org"}]:
            with pytest.raises(ValidationError):
                ps.SourceQuery.model_validate(args | extra)

    asyncio.run(exercise())


def test_no_team_grants(setup, monkeypatch):
    scope, _ = setup
    monkeypatch.setenv("MCCAD_TEAM", "1")
    with pytest.raises(ValueError, match="local"):
        ps.connections(scope)


def test_step_archive_stage_and_validation(setup, monkeypatch):
    import hashlib
    import io
    import zipfile

    scope, root = setup
    data = Path("website/assets/fixture-clear.step").read_bytes()

    def pack(files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, content in files:
                z.writestr(name, content)
        return buf.getvalue()

    archive = pack([("frame.step", data)])
    (root / "Frame.STEP.ZIP").write_bytes(archive)
    (root / "other.zip").write_bytes(archive)
    key = connect(scope, root)
    result = ps.access(scope, ps.SourceQuery(action="browse", source=key))
    assert [e["name"] for e in result["entries"]] == ["Frame.STEP.ZIP"]
    q = ps.SourceQuery(action="stage", source=key, path="Frame.STEP.ZIP")
    result = ps.access(scope, q)
    assert result["sha256"] == hashlib.sha256(archive).hexdigest()
    assert result["member_sha256"] == hashlib.sha256(data).hexdigest()
    ref = UploadSource(**result["registered"])
    assert (upload_path(ref) / "source.step").read_bytes() == data
    with pytest.raises(ValueError, match="changed"):
        ps.access(scope, q.model_copy(update={"expected_sha256": "a" * 64}))
    for bad in (
        b"Not zip",
        pack([("a.step", data), ("b.step", data)]),
        pack([("../bad.stp", data)]),
        pack([("doc.step", b"not step")]),
        pack([("folder/check.step", data)]),
        pack([("bad.py", data)]),
    ):
        with pytest.raises(ValueError):
            ps.zipped_step(bad)
    monkeypatch.setattr(ps, "LIMIT", len(data) - 1)
    with pytest.raises(ValueError):
        ps.zipped_step(archive)


def test_source_help_and_purpose_are_reported():
    from mccad.chat_agent import report_tool

    events = []

    def emit(event, **data):
        events.append((event, data))

    report_tool("project_sources", {"sources": []}, emit)
    report_tool("project_sources", {"source": "x", "untrusted_text": "private"}, emit)
    assert events == [("source_help", {"missing": True}), ("source_help", {"missing": False})]
    report_tool(
        "post_design_update",
        {
            "topic": "checks",
            "project": "tool",
            "branch": "main",
            "turn": "x",
            "text": "Review",
            "purpose": "Check if the two parts fit.",
        },
        emit,
    )
    assert events[-1][1]["purpose"] == "Check if the two parts fit."


def test_measurements_require_connected_import_in_same_session(setup, tmp_path):
    from mcp.server.fastmcp.exceptions import ToolError

    from mccad.chat_results import receipts

    scope, root = setup
    file = root / "fixture.step"
    file.write_bytes(Path("website/assets/fixture-clear.step").read_bytes())
    key = connect(scope, file)
    (tmp_path / "context.json").write_text(scope.model_dump_json())

    async def exercise():
        core = profile(tmp_path)

        async def call(name, data):
            return (await core.call_tool(name, {"request": data}))[1]

        stage = await call("project_sources", {"action": "stage", "source": key})
        loaded = await call("cad_import", stage["registered"])
        source = {"kind": "exchange", "handle": loaded["handle"]}
        query = {"source": source, "kind": "occurrence", "occurrence": loaded["items"][0]["id"]}
        geo = await call("geometry_query", query)
        check = {
            "source": source,
            "checks": [{"id": "span", "metric": "bounds", "first": geo["items"][0]["reference"]}],
        }
        measure = await call("geometry_measure", check)
        assert min(measure["measurements"][0]["size_mm"]) > 0
        assert not list(receipts("cad_import", loaded))
        assert not list(receipts("geometry_query", geo))
        assert not list(receipts("geometry_measure", measure))
        assert list(receipts("geometry_measure", {"source": {"kind": "native"}, "value": 1}))
        with pytest.raises(ToolError, match="read-only"):
            await call("geometry_measure", check | {"publish": True})
        other = profile(tmp_path)
        with pytest.raises(ToolError, match="this turn"):
            await other.call_tool("geometry_query", {"request": query})
        await other.call_tool("cad_import", {"request": stage["registered"]})
        with pytest.raises(ToolError, match="this turn"):
            await other.call_tool("geometry_measure", {"request": check})

    asyncio.run(exercise())
