"""Verify affine bounds, stated process models and exact CAD provenance."""

import math

import pytest

from examples.project_transfer import fixture
from mccad.metrology import GeometryQuery, geometry_query
from mccad.revisions import Write, commit
from mccad.tolerance import (
    ToleranceEvaluate,
    ToleranceQuantity,
    ToleranceStack,
    ToleranceStatistics,
    evaluate_stack,
    tolerance_evaluate,
)
from mccad.tolerance_math import statistical_model

DRAWING = {"kind": "drawing", "record": "Test fixture drawing C"}
ASSUMED = {"kind": "assumption", "record": "Illustrative process capability"}


def quantity(name, nominal, low, high, process=None):
    return ToleranceQuantity.model_validate(
        {
            "id": name,
            "nominal": {"basis": "specified", "nominal_mm": nominal, "evidence": DRAWING},
            "lower_offset_mm": low,
            "upper_offset_mm": high,
            "tolerance_evidence": DRAWING,
            "process": process,
        }
    )


def test_affine_corners_are_sign_aware_and_include_boundary():
    pitch = quantity("pitch", 76.4, -0.2, 0.2)
    width = quantity("width", 64, -0.35, 0.35)
    stack = ToleranceStack(id="gap", coefficients={"pitch": 1, "width": -1}, min_mm=11.85)
    result = evaluate_stack(stack, {"pitch": pitch, "width": width}, {"pitch": 76.4, "width": 64})
    assert result["nominal_mm"] == 12.4
    assert result["worst_case"] == {
        "min_mm": 11.85,
        "max_mm": 12.95,
        "passed": True,
        "margin_mm": 0.0,
    }
    assert result["sensitivity"][0] == {
        "quantity": "width",
        "coefficient": -1,
        "span_mm": 0.7,
        "offset_at_min_mm": 0.35,
        "offset_at_max_mm": -0.35,
    }


def test_correlated_normal_and_singular_corner():
    def normal(name, sigma):
        return quantity(
            name,
            20,
            -1,
            1,
            {
                "distribution": "normal",
                "sigma_mm": sigma,
                "mean_offset_mm": 0.0,
                "evidence": ASSUMED,
            },
        )

    case = ToleranceStack(id="end_gap", constant_mm=15, coefficients={"a": 1, "b": -1}, min_mm=14.9)

    def study(rho):
        return ToleranceStatistics.model_validate(
            {
                "dependence": "correlated_normal",
                "correlations": [{"first": "a", "second": "b", "rho": rho, "evidence": ASSUMED}],
            }
        )

    result = statistical_model([normal("a", 0.1), normal("b", 0.2)], study(0.5)).evaluate(case, 15)
    assert result["method"] == "analytic_normal"
    assert result["standard_deviation_mm"] == pytest.approx(math.sqrt(0.03))
    assert result["within_limits_fraction"] == pytest.approx(0.718148569)
    perfect = statistical_model([normal("a", 0.2), normal("b", 0.2)], study(1)).evaluate(case, 15)
    assert perfect["standard_deviation_mm"] == 0
    assert perfect["central_95_mm"] == [15, 15]
    assert perfect["within_limits_fraction"] == 1

    impossible = ToleranceStatistics.model_validate(
        {
            "dependence": "correlated_normal",
            "correlations": [
                {"first": a, "second": b, "rho": v, "evidence": ASSUMED}
                for a, b, v in [("a", "b", 0.9), ("a", "c", 0.9), ("b", "c", -0.9)]
            ],
        }
    )
    with pytest.raises(ValueError, match="positive semidefinite"):
        statistical_model([normal(name, 0.2) for name in "abc"], impossible)


def test_bounded_distribution_is_reproducible_and_has_sampling_interval():
    uniform = quantity("roundness", 10, -1, 1, {"distribution": "uniform", "evidence": ASSUMED})
    config = ToleranceStatistics(dependence="independent", seed=731, samples=50_000)
    case = ToleranceStack(id="limit", coefficients={"roundness": 1}, max_mm=10.5)
    report = statistical_model([uniform], config).evaluate(case, 10)
    assert report == statistical_model([uniform], config).evaluate(case, 10)
    assert report["method"] == "seeded_monte_carlo"
    assert report["within_limits_fraction"] == pytest.approx(0.75, abs=0.01)
    assert report["central_95_mm"] == pytest.approx([9.05, 10.95], abs=0.012)
    assert (
        report["sample_fraction_ci95"][0]
        < report["within_limits_fraction"]
        < report["sample_fraction_ci95"][1]
    )


def test_pinned_native_stack_publishes_actual_measurements(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    record = commit(Write(project="stack-proof", key="native-plate", source=fixture()))
    source = {"kind": "native", "project": "stack-proof", "revision": record["revision"]}
    subjects = geometry_query(GeometryQuery(source=source))["items"]
    front = subjects[0]["reference"]
    request = {
        "source": source,
        "quantities": [
            {
                "id": "pitch",
                "nominal": {"basis": "specified", "nominal_mm": 60.4, "evidence": DRAWING},
                "lower_offset_mm": -0.2,
                "upper_offset_mm": 0.2,
                "tolerance_evidence": DRAWING,
            },
            {
                "id": "width",
                "nominal": {"basis": "cad", "metric": "span", "first": front, "axis": "x"},
                "lower_offset_mm": -0.35,
                "upper_offset_mm": 0.35,
                "tolerance_evidence": DRAWING,
            },
        ],
        "stacks": [{"id": "gap", "coefficients": {"pitch": 1, "width": -1}, "min_mm": 12.0}],
    }
    with pytest.raises(ValueError, match="each varying statistical quantity"):
        ToleranceEvaluate.model_validate(request | {"statistics": {"dependence": "independent"}})
    report = tolerance_evaluate(ToleranceEvaluate.model_validate(request))
    assert report["source"]["revision"] == record["revision"]
    assert report["quantities"][1]["nominal_mm"] == pytest.approx(48.0)
    assert report["geometry_step_sha256"] == report["bundle"]["sha256"]["assembly.step"]
    assert report["stack_checks"][0]["nominal_check"]["passed"]
    assert not report["worst_case_checks_passed"]
    assert report["bundle"]["tolerance_review"]["failed"] == 1
    assert "tolerance-review.json" in report["bundle"]["sha256"]


def test_tolerance_schema_keeps_project_requirement_quantities():
    from mccad.contract import definition

    schemas = definition()["components"]["schemas"]
    assert set(schemas["Quantity"]["properties"]) == {"value", "unit"}
    assert "nominal" in schemas["ToleranceQuantity"]["properties"]
    assert schemas["ToleranceEvaluate"]["properties"]["quantities"]["items"] == {
        "$ref": "#/components/schemas/ToleranceQuantity",
    }
