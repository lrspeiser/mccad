"""Offline tests. Do not call a model or require the installed desktop app."""

import hashlib
import itertools
import shutil

import pytest

from examples.blind_integrate import coordinate, spacing, unseal
from examples.blind_seat import dump, model
from examples.blind_team import register


def test_shared_space_order_spacing_and_optimal_travel():
    blocks = [
        {"id": str(j), "x": x, "width": w} for j, (x, w) in enumerate([(-3, 3), (0, 5), (0, 4)])
    ]
    ranges = {"0": [-15, -5], "1": [-4, 6], "2": [9, 16]}
    adjusted = coordinate(blocks[::-1], ranges)
    assert [a["id"] for a in adjusted] == ["0", "1", "2"]
    assert min(p["gap"] for p in spacing(adjusted)) >= 8

    def cost(xs):
        moves = [abs(x - b["x"]) for x, b in zip(xs, blocks, strict=True)]
        return sum(moves), sum(x * x for x in moves), xs

    combos = itertools.product(*(range(lo, hi + 1) for lo, hi in ranges.values()))
    expected = min(cost(xs) for xs in combos if xs[1] - xs[0] >= 12 and xs[2] - xs[1] >= 13)
    assert cost(tuple(b["x"] for b in adjusted)) == expected
    assert blocks[1]["x"] == 0


def test_infeasible_layout_does_not_relax_the_limits():
    with pytest.raises(ValueError, match="No feasible solution"):
        coordinate([{"id": "one", "x": 340, "width": 50}], {"one": [333, 340]})
    with pytest.raises(ValueError, match="No feasible solution"):
        coordinate([{"id": k, "x": 0, "width": 50} for k in "ab"], {"a": [0, 0], "b": [0, 0]})


def test_private_assembly_only_contains_own_fixture():
    graph = model([{"id": "d01", "width": 50, "depth": 32, "height": 8, "x": -308}])["graph"]
    assert set(graph["occurrences"]) == {"rail", "d01"}
    assert graph["occurrences"]["d01"]["origin"] == [-333, -379, 111]
    assert all(k.startswith(("rail_", "d01_")) for k in graph["features"])


def test_unseal_requires_all_branches_distinct_sessions_and_matching_archive(tmp_path):
    import json

    core = tmp_path / "core"
    core.mkdir()
    dump(core / "base.json", {"revision": "abc"})
    (core / "rail.mccad").write_bytes(b"empty")
    register(tmp_path)
    for j in range(1, 11):
        key = f"d{j:02d}"
        path = tmp_path / key
        if j == 10:
            with pytest.raises(AssertionError):
                unseal(tmp_path)
        shutil.copyfile(core / "base.json", path / "pinned.json")
        (path / "proposal.mccad").write_bytes(key.encode())
        dump(
            path / "sealed.json",
            {
                "base": "abc",
                "digest": hashlib.sha256(key.encode()).hexdigest(),
                "block": {"id": key},
            },
        )
        dump(path / "turn.json", {"session": key, "tools": ["inspect_rail", "submit_block"]})
    assert len(unseal(tmp_path)[1]) == 10
    turn = tmp_path / "d09/turn.json"
    original = json.loads(turn.read_text())
    for edit in [{"session": "d10"}, {"tools": ["read_peer"]}]:
        dump(turn, original | edit)
        with pytest.raises(AssertionError):
            unseal(tmp_path)
    dump(turn, original)
    (tmp_path / "d04/proposal.mccad").write_bytes(b"modified")
    with pytest.raises(AssertionError):
        unseal(tmp_path)
