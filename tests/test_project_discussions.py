import asyncio
import json
import math

import pytest
from pydantic import ValidationError

from mccad import simulator_modules as modules
from mccad.chat_agent import report_tool
from mccad.chat_tools import Context, profile
from mccad.project_chat import ProjectChatRead, read_project_chat
from mccad.project_discussions import discussion_index


def test_scoped_conversations(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    topic = "custom-" + "1" * 32
    folder = tmp_path / "desktop" / "conversations" / "fixture"
    folder.mkdir(parents=True)
    data = {
        "project": "fixture",
        "branch": "proto",
        "revision": "f" * 64,
        "topicDrafts": {topic: "private draft"},
        "customChats": [{"id": topic, "name": "Rim fit"}],
        "messages": [
            {"role": "user", "text": "target 12 N", "topic": topic},
            {"role": "assistant", "text": "two screws", "topic": "purchasing"},
        ],
    }
    (folder / "proto.json").write_text(json.dumps(data))
    (folder / "main.json").write_text(
        json.dumps({"project": "fixture", "messages": [{"role": "user", "text": "wrong branch"}]})
    )
    pin = Context(project="fixture", branch="proto", discussion_topic="design", viewed_run="c" * 32)
    path = tmp_path / ("a" * 32)
    path.mkdir()
    (path / "context.json").write_text(pin.model_dump_json())
    assert discussion_index(pin)[0]["name"] == "Order Parts"
    assert (
        read_project_chat(ProjectChatRead(project="fixture", branch="proto", topic=topic))[
            "messages"
        ]
        == data["messages"][:1]
    )
    with pytest.raises(ValidationError):
        ProjectChatRead(project="fixture", topic="../other")

    async def run():
        server = profile(path)

        async def call(tool_name, **args):
            result = await server.call_tool(tool_name, args)
            return result[1]

        rows = await call("read_project_discussions", topic="Rim fit")
        assert rows["viewed_run"] == "c" * 32 and rows["messages"][0]["text"] == "target 12 N"
        assert rows["chats"][topic] == "Rim fit"
        assert "private draft" not in str(rows) and "wrong branch" not in str(rows)
        assert not (await call("read_project_discussions", search="wrong branch"))["messages"]
        first = await call("write_project_chat", name="Rim fit", text="Check again")
        second = await call(
            "write_project_chat",
            name="Wear trials",
            text="Compare two loads",
            purpose="Check whether   the hinge wears out.",
        )
        assert second["purpose"] == "Check whether the hinge wears out."
        assert first["topic"] == topic and second["topic"] != topic
        assert second["topic"].startswith("custom-")
        events = []
        report_tool(
            "write_project_chat", second, lambda event, **fields: events.append((event, fields))
        )
        assert events == [("thread_post", second)]
        from mcp.server.fastmcp.exceptions import ToolError

        for name in ["Wear trials", "Design", "Order Parts", "https://example.org"]:
            with pytest.raises(ToolError):
                await call("write_project_chat", name=name, text="no")
        # FastMCP drops unknown fields. Neither the project nor the desktop
        # permission setting can be overridden by model arguments.
        scoped = await call("read_project_discussions", project="other", branch="main")
        assert "target 12 N" in str(scoped) and "wrong branch" not in str(scoped)
        monkeypatch.setattr(modules, "cache_dir", lambda: tmp_path / "modules")
        monkeypatch.setattr(modules, "download", lambda _: pytest.fail("unexpected download"))
        with pytest.raises(ToolError, match="Enable"):
            await call(
                "run_simulator",
                case={"engine": "simpy", "units": 1, "station_seconds": [1]},
                allow_download=True,
            )
        (path / "inline-only.json").write_text("{}")
        assert "write_project_chat" not in {t.name for t in await profile(path).list_tools()}

    asyncio.run(run())


def test_module_validation_and_pins(tmp_path, monkeypatch):
    monkeypatch.setattr(modules, "cache_dir", lambda: tmp_path)
    item = modules.MODULES["simpy"]
    assert modules.catalog(include_research=True)["integration_guide"].count("| [") >= 30
    invalid = {"case": {"engine": "elsewhere", "url": "https://example.org"}}
    with pytest.raises(ValidationError):
        modules.Simulation.model_validate(invalid)
    with pytest.raises(ValidationError):
        modules.Line(engine="simpy", units=1, station_seconds=[math.inf])
    case = modules.Line(engine="simpy", units=10, station_seconds=[25, 45, 15])
    (tmp_path / (item.sha256 + ".whl")).write_bytes(b"wrong")
    assert modules.cached(item) is None
    with pytest.raises(ValueError, match="Enable"):
        modules.run_case(case)

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def geturl(self):
            return item.url

        def read(self, size):
            return b"invalid download"

    monkeypatch.setattr(modules, "urlopen", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError, match="integrity"):
        modules.run_case(case, True)
    assert modules.cached(item) is None


@pytest.mark.parametrize("engine", ["pymunk", "simpy"])
def test_local_solver_matches_independent_reference(engine, monkeypatch, tmp_path):
    module = modules.MODULES[engine]
    wheel = modules.cached(module)
    if not module.supported() or wheel is None:
        pytest.skip("Install this reviewed module first. Tests never initiate downloads.")
    monkeypatch.setattr(modules, "cache_dir", lambda: tmp_path)
    (tmp_path / (module.sha256 + ".whl")).write_bytes(wheel)
    if engine == "simpy":
        result = modules.run_case(
            modules.Line(engine="simpy", units=10, station_seconds=[25, 45, 15])
        )
        assert result["elapsed_seconds"] == 25 + 45 + 15 + 9 * 45
    else:
        case = modules.Lever(
            engine="pymunk",
            effort_arm_mm=100,
            contact_arm_mm=8,
            gap_mm=0.2,
            force_n=12,
            mass_kg=0.115,
        )
        result = modules.run_case(case)
        theta = math.asin(0.2 / 8)
        assert abs(result["contact_deg"] - math.degrees(theta)) < 0.003
        assert (
            abs(result["time_ms"] - 1000 * math.sqrt(2 * theta * 0.115 * 0.1**2 / 3 / (12 * 0.1)))
            < 0.003
        )
        assert modules.run_case(case.model_copy(update={"gap_mm": 0.0}))["time_ms"] == 0
    assert result["installation"] == "verified local cache"


def test_mac_uses_only_matching_bundled_native_bridge(tmp_path):
    from zipfile import ZipFile

    root = tmp_path / "Engine"
    bindings = tmp_path / "solver"
    with ZipFile(tmp_path / "module.whl", "w") as wheel:
        wheel.writestr("pymunk/__init__.py", "# bindings")
        wheel.writestr(modules.PYMUNK_NATIVE, "wheel native")
    with ZipFile(tmp_path / "module.whl") as wheel:
        with pytest.raises(ValueError, match="Missing signed Pymunk"):
            modules.extract_solver(wheel, "pymunk", bindings, root)
        assert not (bindings / modules.PYMUNK_NATIVE).exists()
        bridge = modules.native_bridge(root)
        assert modules.MODULES["pymunk"].sha256 in bridge.parts
        bridge.parent.mkdir(parents=True)
        bridge.write_bytes(b"packaged native")
        modules.extract_solver(wheel, "pymunk", bindings, root)
        assert (bindings / modules.PYMUNK_NATIVE).resolve() == bridge
        assert (bindings / "pymunk" / "__init__.py").read_text() == "# bindings"
