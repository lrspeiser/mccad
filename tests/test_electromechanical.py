import asyncio
import json
from uuid import uuid4

import pytest

from examples.electromechanical_gate import PROJECT, replay
from mccad.chat_tools import Context, turn_path
from mccad.delivery import BundleRef
from mccad.desktop_chat import Apply, apply
from mccad.electromechanical import electromechanical_commit, translated
from mccad.packages import save, sha
from mccad.project_archive import restore_file
from mccad.revisions import Read, read, sign


def test_synchronized_review_apply_and_restore(tmp_path, monkeypatch, capsys):
    workspace = tmp_path / "board-workspace"
    trace = asyncio.run(replay(workspace))
    selected = trace["selected"]
    assert trace["accepted"]["revision"] == selected["revision"]
    assert selected["electromechanical"]["fit"]["issue_count"] == 0
    assert {"harness.cir", "pcb-bom.csv", "mechanical.step", "part-bracket.step"} <= selected[
        "sha256"
    ].keys()
    assert trace["swapped"]["can_commit"] is False and trace["trapped"]["can_commit"] is False

    monkeypatch.setenv("MCCAD_OUT", str(workspace))
    run = selected["run"]
    result_folder = workspace / "v2" / run
    handle = run + "." + sign(run + ":" + sha(result_folder / "manifest.json"))
    turn = uuid4().hex
    folder = turn_path(turn)
    folder.mkdir(parents=True)
    context = Context(project=PROJECT, base=selected["base"])
    save(folder, "context.json", context.model_dump())
    save(
        folder,
        f"option-{run}.json",
        {"kind": "electromechanical", "revision": selected["revision"], "handle": handle},
    )
    apply(Apply(action="apply", turn=turn, option=run))
    events = [json.loads(row) for row in capsys.readouterr().out.splitlines()]
    assert events[-1] == {"event": "published", "run": run}

    affected = result_folder / "part-bracket.step"
    affected.write_bytes(affected.read_bytes() + b"corrupted fixture")
    with pytest.raises(ValueError, match="missing or changed"):
        electromechanical_commit(BundleRef(handle=handle))
    assert read(Read(project=PROJECT))["revision"] == selected["revision"]

    archive = trace["archive"]
    native = workspace / "v2" / archive["run"] / archive["name"]
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "recipient"))
    assert restore_file(native)["head"] == selected["revision"]
    assert (
        read(Read(project=PROJECT))["metadata"]["electronics"]["board_sha256"]
        == trace["accepted"]["board_sha256"]
    )


def test_board_translation_is_applied_in_the_part_local_basis():
    quarter_turn = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
    assert translated([3, 4, 5], [10, 0, 0], quarter_turn) == [3, -6, 5]
