"""Offline contract checks. Live timing goes through the packaged Studio test user."""

import asyncio
import math

import pytest

from mccad.studio import ink, move, preview, session, tools, turn


@pytest.fixture
def marked(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    monkeypatch.setattr(turn, "start", lambda *_: None)
    s = session.state("movement")
    spec = dict(
        preview.catalog("kitbot")["base"], vendor="x2i", battery_x=30, battery_y=180, battery_yaw=90
    )
    view = preview.project(s, spec)
    s["active"] = 1
    s["revisions"].append(
        {"id": 1, "turn": "first", "parameters": spec, "plan": view["plan"], "passed": True}
    )
    session.change("movement", lambda data: data.update(s))
    return s


def loop(box):
    x, y, _, u, v, _ = box
    return [
        [
            0.5 + ((u + x) / 2 + 0.52 * (u - x) * math.cos(i * math.pi / 24)) / 840,
            0.5 - ((y + v) / 2 + 0.51 * (v - y) * math.sin(i * math.pi / 24)) / 840,
        ]
        for i in range(49)
    ]


def request(s, text="Move it two inches.", box=None):
    points = loop(box or s["revisions"][0]["plan"]["battery"]["case"])
    return session.Message(
        thread="movement",
        text=text,
        provider="gpt",
        background=True,
        ink=[session.Stroke(revision=1, view="top", points=points, targets=["rail-3"])],
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "Move it two inches",
        "Shift the battery by 50.8 mm.",
        "Nudge that 5.08cm",
        'Slide it 2"',
        "Move the circled battery tray 2 in.",
    ],
)
def test_exact_units(phrase):
    assert move.parse(phrase) == (50.8, None)


@pytest.mark.parametrize(
    "phrase",
    [
        "Do not move it two inches.",
        "Move it to 2 in.",
        "Move it two feet",
        "Where should I move it two inches?",
        "Move it two inches and rotate it.",
    ],
)
def test_unsupported_commands_skip_fast_path(phrase):
    assert move.parse(phrase) is None


def test_rank_ignores_hit_hints_and_refuses_wrong_object(marked):
    plan = marked["revisions"][0]["plan"]
    for i, box in enumerate(plan["module_bounds"]):
        assert ink.rank(loop(box), plan)["part"] == f"module-{i}"
        with pytest.raises(move.Clarify, match="module"):
            move.propose(marked, request(marked, box=box))
    assert ink.rank(loop(plan["battery"]["case"])[:27], plan) is None


def test_clarify_keeps_chat_unmodified(marked):
    result = session.studio_chat(request(marked))
    assert result["status"] == "clarify" and "toward the frame center" in result["directions"]
    assert session.state("movement") == marked


def test_center_translation_and_scoped_review(marked):
    res = session.studio_chat(request(marked, "Move it two inches toward the frame center."))
    s = session.state("movement")
    quick = s["turns"][-1]["preview"]
    m = quick["move"]
    assert s["active"] == 1 and m["part"] == "battery"
    assert math.dist(m["from"], m["to"]) == pytest.approx(50.8)
    assert math.hypot(*m["from"]) - math.hypot(*m["to"]) == pytest.approx(50.8)
    assert quick["parameters"] == marked["revisions"][0]["parameters"] | m["patch"]
    assert "read-only" in session.brief(s)
    for mode, names in (
        ("model", {"inspect_cad", "verify_mounts"}),
        ("apply", {"apply_marked_move"}),
    ):
        server = tools.server_for("movement", res["id"], mode)
        assert {t.name for t in asyncio.run(server.list_tools())} == names
    session.studio_control("movement", "cancel")
    with pytest.raises(ValueError, match="cancelled"):
        tools.server_for("movement", res["id"], "apply")
    assert session.state("movement")["active"] == 1


def test_relative_motion_rejects_stale_origin(marked):
    req = request(marked, "Move it down 2 inches.")
    assert move.propose(marked, req)["move"]["to"] == [30, 129.2]
    req.ink[0].revision = 9
    with pytest.raises(move.Clarify):
        move.propose(marked, req)
    with pytest.raises(move.Clarify):
        move.propose(marked, request(marked, "Move it 200 mm toward the center."))
    with pytest.raises(move.Clarify):
        move.propose(marked, request(marked, "Move it 0 mm right."))


def test_bundled_motion_replay():
    import json
    from pathlib import Path

    page = Path(move.__file__).with_name("move-recorded.html").read_text()
    runs = json.loads(page.split("const runs=", 1)[1].split(";\n", 1)[0])
    assert {r["reviewer"] for r in runs} == {"gpt-6.3-astra", "claude-opus-5-5"}
    for r in runs:
        assert r["classifier"] == ink.model()["name"]
        assert math.dist(r["from"], r["to"]) == pytest.approx(50.8)
        assert r["measured"]["occurrences"] == 40 and r["measured"]["delta_xyz_mm"][2] == 0
        assert r["oldGap"] < r["gap"] and r["gap"] > 8
        assert r["visible"] < r["checked"] < r["ready"]
        assert r["visible"] < r["total"] < 5000
        assert len(r["pictures"]) == 6
        assert r["solids"] == 430 and len(r["sha256"]) == 64
