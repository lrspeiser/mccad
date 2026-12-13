import pytest

from examples.project_transfer import fixture, intent
from mccad.change import Accept, accept, preview
from mccad.desktop_project import open_file
from mccad.packages import materialize
from mccad.project_archive import write_archive
from mccad.project_setup import (
    ProjectConfigure,
    ProjectCreate,
    RequirementEdits,
    configure_project,
    create_project,
    read_requirements,
    update_requirements,
)
from mccad.revisions import Conflict, Materialize, Read, StaleHead, Write

PROJECT = "fixture-setup"


def approval(draft):
    return Accept(project=PROJECT, revision=draft["revision"], preview=draft["handle"])


def test_blank_project_previews_and_round_trips(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "design"))
    request = ProjectCreate(project=PROJECT, key="start", metadata=intent())
    blank = create_project(request)
    assert blank["geometry"] == "empty" and blank["parent"] is None
    assert create_project(request) == blank
    with pytest.raises(Conflict):
        create_project(ProjectCreate(project=PROJECT, key="another"))
    package = materialize(Materialize(project=PROJECT, revision=blank["revision"]))
    assert package["status"] == "empty"
    assert "assembly.step" not in package["sha256"] and "assembly.glb" not in package["sha256"]

    pinned = {"project": PROJECT, "base": blank["revision"]}
    target = intent()["requirements"]["service_gap"] | {
        "comparison": "equal",
        "priority": "required",
        "target": {"value": 12.5, "unit": "mm"},
        "tolerance": {"value": 0.25, "unit": "mm"},
    }
    change = update_requirements(
        RequirementEdits(**pinned, key="target", set={"service_gap": target})
    )
    competing = configure_project(
        ProjectConfigure(**pinned, key="units", settings={"display_unit": "in"})
    )
    accepted = accept(approval(change))
    assert accepted["changed"] == ["project.metadata"]
    assert accepted["model_sha256"] == blank["model_sha256"]
    assert accept(approval(change)) == accepted
    with pytest.raises(StaleHead):
        accept(approval(competing))
    assert read_requirements(Read(project=PROJECT))["requirements"]["service_gap"] == target
    assert read_requirements(Read(project=PROJECT, revision=blank["revision"]))["requirements"] == (
        blank["metadata"]["requirements"]
    )

    path = tmp_path / "blank.mccad"
    write_archive(Read(project=PROJECT), path)
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "reopened"))
    loaded = open_file(path, None)
    assert loaded["imported_head"] == accepted["revision"] and loaded["geometry"] == "empty"
    assert read_requirements(Read(project=PROJECT))["requirements"]["service_gap"] == target

    solid = accept(
        approval(
            preview(
                Write(project=PROJECT, base=accepted["revision"], key="solids", source=fixture())
            )
        )
    )
    assert solid["model_sha256"] != blank["model_sha256"]
    assert solid["metadata"] == accepted["metadata"]
    configured = configure_project(
        ProjectConfigure(
            project=PROJECT,
            base=solid["revision"],
            key="display",
            settings={
                "display_unit": "in",
                "parameters": {"nominal_gap": {"value": 12.5, "unit": "mm"}},
            },
        )
    )
    revised = accept(approval(configured))
    assert revised["model_sha256"] == solid["model_sha256"]
    assert revised["metadata"] == solid["metadata"] | {
        "display_unit": "in",
        "parameters": {"nominal_gap": {"value": 12.5, "unit": "mm"}},
    }
