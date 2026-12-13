import asyncio

import pytest

from examples.configuration_fixture import PROJECT, matching_plates, run, settings
from examples.project_transfer import width
from mccad.change import Accept, accept, preview
from mccad.model_tree import ModelTree, page_tree
from mccad.revision_graph import CreateBranch, create_branch
from mccad.revisions import Merge, Read, Restore, Write, commit, read


def approve(command):
    draft = preview(command)
    return accept(Accept(project=PROJECT, revision=draft["revision"], preview=draft["handle"]))


def test_configurations_reopen_signed_revisions_and_geometry(tmp_path):
    trace = asyncio.run(run(tmp_path / "fixture"))
    assert trace["variants"]["wide"]["can_commit"] is False
    assert (
        trace["variants"]["service"]["revision"]
        == trace["accepted"]
        == trace["reopened"]["revision"]
    )
    assert trace["step_measurements"]["stock"]["gap_mm"] == pytest.approx(24.2)
    assert trace["step_measurements"]["restored"]["widths_mm"] == pytest.approx([60, 60])


def test_configuration_survives_source_edit_merge_restore_and_unbinding(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    metadata = settings()
    base = commit(Write(project=PROJECT, key="base", source=matching_plates(), metadata=metadata))
    request = {"project": PROJECT, "base": base["revision"]}
    node = next(
        n for n in page_tree(ModelTree(project=PROJECT))["nodes"] if n["id"] == "feature.outline"
    )
    assert node["parameter_bindings"][0]["parameter"] == "plate_width"

    with pytest.raises(ValueError, match="BOUND_DIMENSION"):
        commit(Write(**request, key="direct", operations=[width(55)]))
    with pytest.raises(ValueError, match="CONFIGURATION_UNIT"):
        invalid = metadata | {
            "configurations": {"bad": {"overrides": {"plate_width": {"value": 1, "unit": "kg"}}}}
        }
        Write(**request, key="invalid", metadata=invalid)
    assert read(Read(project=PROJECT))["revision"] == base["revision"]

    create_branch(CreateBranch(project=PROJECT, name="placement", revision=base["revision"]))
    changed = commit(
        Write(
            **request,
            branch="placement",
            key="move",
            operations=[
                {
                    "op": "occurrence.place",
                    "id": "rear",
                    "origin_mm": [85, 0, 0],
                }
            ],
        )
    )
    selected = commit(
        Write(**request, key="select", metadata=metadata | {"active_configuration": "stock"})
    )
    merged = approve(
        Merge(
            project=PROJECT,
            key="merge",
            base=selected["revision"],
            source_branch="placement",
            source_head=changed["revision"],
        )
    )
    graph = merged["source"]["graph"]
    assert graph["features"]["outline"]["size"][0] == pytest.approx(50.8)
    assert graph["features"]["rear_outline"]["size"][0] == pytest.approx(50.8)
    assert graph["occurrences"]["rear"]["origin"][0] == 85
    assert merged["metadata"]["active_configuration"] == "stock"
    restored = approve(
        Restore(project=PROJECT, key="restore", base=merged["revision"], revision=base["revision"])
    )
    assert restored["source"] == base["source"]
    assert restored["metadata"] == base["metadata"]

    freed = commit(
        Write(
            project=PROJECT,
            base=restored["revision"],
            key="unbind",
            operations=[width(55)],
            metadata=metadata | {"parameter_bindings": {}},
        )
    )
    assert freed["source"]["graph"]["features"]["outline"]["size"][0] == 55


def test_parameters_convert_source_units_for_sketches_and_formed_features(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    model = {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "in",
            "features": {
                "plate": {
                    "op": "rectangle_extrude",
                    "origin": [0, 0, 0],
                    "size": [1, 1],
                    "height": 0.25,
                },
                "stop": {
                    "op": "draft_extrude",
                    "profile": [[0, 0], [2, 0], [2, 2], [0, 2]],
                    "z": 0,
                    "height": 0.25,
                    "taper_deg": 2,
                },
            },
            "parts": {name: {"body": name, "density_kg_m3": 2700} for name in ("plate", "stop")},
            "occurrences": {
                "plate": {"part": "plate", "origin": [0, 0, 0]},
                "stop": {"part": "stop", "origin": [3, 0, 0]},
            },
        },
    }
    metadata = {
        "parameters": {"span": {"value": 0.0381, "unit": "m"}},
        "parameter_bindings": {
            "plate": {
                "parameter": "span",
                "op": "sketch.dimension",
                "feature": "plate",
                "dimension": "width",
            },
            "stop": {
                "parameter": "span",
                "op": "feature.dimension",
                "feature": "stop",
                "dimension": "height",
            },
        },
    }
    accepted = commit(Write(project=PROJECT, key="inch", source=model, metadata=metadata))
    graph = accepted["source"]["graph"]
    assert graph["unit"] == "mm"
    assert graph["features"]["plate"]["size"] == [38.1, 25.4]
    assert graph["features"]["stop"]["height"] == pytest.approx(38.1)
