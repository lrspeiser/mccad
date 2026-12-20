import asyncio
from copy import deepcopy

import pytest

from examples.native_mates import fixture
from mccad.assembly_choice import AssemblyChoice, combine, compose, motion
from mccad.design_copy import DesignPin, load_design, stage_design
from mccad.packages import save
from mccad.project_parts import stored_result
from mccad.revisions import Missing, Read, read


def test_nested_joint_collision_on_reopened_solids(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    seed = asyncio.run(stage_design("Sensor guard", fixture(), {}))
    assert seed["option"]["ready"]
    actual = motion(*stored_result(seed["option"]["id"]))
    assert actual["at"].startswith("guard_hinge")
    assert {actual["collision"][k] for k in ("a", "b")} == {"arm", "stop"}


def test_subsystem_merge_protects_parent_and_blocks_bad_picks(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    folder = tmp_path / "desktop" / "conversations"

    def make(name, source, parent=None, kind="subsystem"):
        seed = asyncio.run(stage_design(name, source, {}))
        opt = seed["option"]
        assert opt["ready"]
        pin = DesignPin(
            project=seed["project"], branch="main", run=opt["id"], revision=opt["revision"]
        )
        row = {"project": pin.project, "title": name}
        if parent:
            row["designLink"] = parent.model_dump() | {"kind": kind}
        path = folder / pin.project
        path.mkdir(parents=True)
        save(path, "main.json", row)
        return pin

    original = fixture()
    # Place the stop well away from arm travel for the positive control.
    original["graph"]["parts"]["base"]["connectors"]["stop_mount"]["origin"] = [60, 60, 7]
    main = make("Assembly", original)
    arm = deepcopy(original)
    arm["graph"]["features"]["arm_stock"]["size"][0] = 35
    hinge = make("Hinge", arm, main)
    test = make("Test hinge", arm, hinge, "prototype")
    sensor = deepcopy(original)
    sensor["graph"]["features"]["head_stock"]["size"][0] = 10
    head = make("Head", sensor, main)

    def choose(*pins):
        return AssemblyChoice(**main.model_dump(), title="Final", selections=list(pins))

    check = asyncio.run(compose(choose(test, head)))
    assert check["status"] == "checked", check
    assert "sampled poses" in check["summary"]
    final = check["seed"]
    option = final["option"]
    pin = DesignPin(
        project=final["project"], branch="main", run=option["id"], revision=option["revision"]
    )
    features = load_design(pin)[0]["graph"]["features"]
    assert features["arm_stock"]["size"][0] == 35
    assert features["head_stock"]["size"][0] == 10
    assert load_design(main)[0]["graph"]["features"]["arm_stock"]["size"][0] == 34
    for design in (main, test, hinge, head, pin):
        with pytest.raises(Missing):
            read(Read(project=design.project))
    with pytest.raises(ValueError, match="only one"):
        combine(choose(hinge, test))
    with pytest.raises(ValueError, match="linked subsystem"):
        combine(choose(pin))
    with pytest.raises(ValueError, match="different design"):
        combine(choose(test.model_copy(update={"revision": "0" * 64})))
    sensor["graph"]["features"]["arm_stock"]["size"][1] = 7
    conflict = make("Conflicting head", sensor, main)
    bad = asyncio.run(compose(choose(test, conflict)))
    assert bad["status"] == "blocked" and "seed" not in bad
    assert "arm_stock" in bad["details"][0]
    save(
        tmp_path / "desktop",
        "file-trash.json",
        {"entries": [{"id": "design/" + hinge.project + "/main"}]},
    )
    with pytest.raises(ValueError, match="linked subsystem"):
        combine(choose(test))


def test_disconnect_and_floating_additions_do_not_pass():
    from mccad.assembly_choice import check_connections

    before = fixture()["graph"]
    after = deepcopy(before)
    del after["mates"]["fixed_stop"]
    with pytest.raises(ValueError, match="Lost a connection"):
        check_connections(before, after)
    after = deepcopy(before)
    after["occurrences"]["extra"] = after["occurrences"]["head"]
    with pytest.raises(ValueError, match="no connection"):
        check_connections(before, after)
    check_connections(before, before)


def test_missing_joint_solution_cannot_pass_as_static(monkeypatch, tmp_path):
    from mccad import assembly_motion_worker

    save(tmp_path, "plan.json", {"model": {"mates": {"hinge": {}}}})
    monkeypatch.setattr(assembly_motion_worker, "reopen", lambda root, plan: ({}, {}))
    with pytest.raises(ValueError, match="Missing joint solution"):
        assembly_motion_worker.check(tmp_path)
