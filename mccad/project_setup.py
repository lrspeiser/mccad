"""Start a native project and stage scoped changes to its design intent."""

import csv
import os
from typing import Literal

from pydantic import Field, model_validator

from .change import preview
from .design_checks import DesignChecks
from .project_history import project_open
from .project_intent import (
    Configuration,
    Interface,
    Label,
    Name,
    ParameterBinding,
    ProjectIntent,
    Quantity,
    Requirement,
    Text,
)
from .revisions import ROOT, Branch, Custom, Key, Project, Read, Sha, Write, commit, model_binary
from .team import CURRENT
from .team_transport import TOOLS
from .validation import Strict


class WorkspaceCapabilities(Strict):
    pass


def capabilities(_request: WorkspaceCapabilities):
    actor = CURRENT.get()
    with (ROOT / "contracts" / "mcp-roadmap.csv").open(newline="") as source:
        inventory = list(csv.DictReader(source))
    if actor:
        mode = "team"
        allowed = TOOLS[actor.role]
        names = set(allowed) | {"team_checkout"}
    else:
        mode = "desktop" if os.getenv("MCCAD_DESKTOP") == "1" else "headless"
        states = {"available", "desktop_only"} if mode == "desktop" else {"available"}
        names = {row["tool"] for row in inventory if row["status"] in states}
    tools = {
        row["tool"]: row["effect"]
        for row in inventory
        if row["tool"] in names and row["status"] != "planned"
    }
    try:
        model_binary()
        compiler_present = True
    except RuntimeError:
        compiler_present = False
    result = {
        "mode": mode,
        **({"project": actor.project, "role": actor.role} if actor else {}),
        "tools": tools,
        "model_schema": "model.v1",
        "compiler_present": compiler_present,
        "model_length_unit": "mm",
        "display_length_units": ["mm", "in"],
        "handedness": "right",
        "up_axis": "z",
        "native_archive": "mccad",
        "exchange_imports": ["step", "iges", "brep"],
    }
    if "study_define" in tools:
        from .design_search import study_capabilities

        result["design_study"] = study_capabilities()
    return result


class ProjectCreate(Strict):
    project: Project
    key: Key
    metadata: ProjectIntent = Field(default_factory=ProjectIntent)


class ProjectEdit(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha
    key: Key

    def pinned(self):
        return project_open(Read(project=self.project, branch=self.branch, revision=self.base))


class ProjectSettings(Strict):
    design_checks: DesignChecks | None = Field(
        default=None,
        exclude_if=lambda x: x is None,
        description="Persistent CAD requirements. Rechecked on every native preview and build. A complete replacement changes the project specification.",
    )
    title: Label | None = None
    intent: Text | None = None
    display_unit: Literal["mm", "in"] = "mm"
    interfaces: dict[Name, Interface] = Field(default_factory=dict, max_length=32)
    properties: dict[Name, Label] = Field(default_factory=dict, max_length=64)
    parameters: dict[Name, Quantity] = Field(default_factory=dict, max_length=64)
    parameter_bindings: dict[Name, ParameterBinding] = Field(default_factory=dict, max_length=128)
    configurations: dict[Name, Configuration] = Field(default_factory=dict, max_length=64)
    active_configuration: Name | None = None

    @model_validator(mode="after")
    def supplied(self):
        if not self.model_fields_set:
            raise ValueError("Supply project settings to change")
        return self


class ProjectConfigure(ProjectEdit):
    settings: ProjectSettings


class RequirementEdits(ProjectEdit):
    set: dict[Name, Requirement] = Field(default_factory=dict, max_length=64)
    remove: list[Name] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def disjoint(self):
        removed = set(self.remove)
        if len(removed) != len(self.remove) or removed & self.set.keys():
            raise ValueError("List a requirement at most once across set and remove")
        if not self.set and not removed:
            raise ValueError("Supply at least one requirement to set or remove")
        return self


def create_project(request: ProjectCreate):
    source = Custom(
        kind="custom.v1",
        graph={"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}},
    )
    accepted = commit(
        Write(project=request.project, key=request.key, source=source, metadata=request.metadata)
    )
    return project_open(Read(project=request.project, revision=accepted["revision"]))


def metadata_edit(request: ProjectEdit, current, proposed):
    metadata = ProjectIntent.model_validate(proposed)
    if current == metadata.model_dump():
        raise ValueError("Project metadata is unchanged")
    return Write(
        project=request.project,
        branch=request.branch,
        base=request.base,
        key=request.key,
        metadata=metadata,
    )


def preview_metadata(command):
    return preview(command) | {"metadata": command.metadata.model_dump()}


def configure_command(request: ProjectConfigure):
    if (
        "design_checks" in request.settings.model_fields_set
        and request.settings.design_checks is None
    ):
        raise ValueError("Supply the complete replacement specification for design_checks")
    existing = request.pinned()["metadata"] or {}
    return metadata_edit(
        request, existing, existing | request.settings.model_dump(exclude_unset=True)
    )


def configure_project(request: ProjectConfigure):
    return preview_metadata(configure_command(request))


def read_requirements(request: Read):
    pinned = project_open(request)
    metadata = pinned["metadata"] or {}
    return {
        "project": request.project,
        "branch": request.branch,
        "revision": pinned["revision"],
        "requirements": metadata.get("requirements", {}),
        "interfaces": metadata.get("interfaces", {}),
        **({"design_checks": metadata["design_checks"]} if metadata.get("design_checks") else {}),
    }


def update_requirements(request: RequirementEdits):
    existing = request.pinned()["metadata"] or {}
    requirements = existing.get("requirements", {}).copy()
    if missing := sorted(set(request.remove) - requirements.keys()):
        raise ValueError(f"Unknown requirements: {', '.join(missing)}")
    for name in request.remove:
        del requirements[name]
    requirements.update({name: value.model_dump() for name, value in request.set.items()})
    return preview_metadata(
        metadata_edit(request, existing, existing | {"requirements": requirements})
    )
