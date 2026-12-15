"""Spatial regressions use synthetic measurements and deliberately imperfect observations."""

import asyncio
import json
import shutil

import numpy as np
import pytest
from pydantic import ValidationError

from examples.contact_lab import material, mechanical
from mccad.contact_model import identify
from mccad.drive_trade import search
from mccad.dynamic_studies import CompressionTest, MultiCamera, PowerTrain, Transfer3D
from mccad.multiview import camera, triangulate


def test_contact_observations(tmp_path):
    m = CompressionTest.model_validate(material())
    result = identify(m, tmp_path)
    assert result["provenance"] == "synthetic"
    assert result["material"]["exponent"] == pytest.approx(1.45)
    assert result["material"]["force_at_ten_percent_n"] == pytest.approx(22)
    assert result["material"]["sliding_mu"] == pytest.approx(0.35)
    assert result["rebound_mae_mm"] < 0.35
    with pytest.raises(ValueError, match="rebound"):
        identify(m.model_copy(update={"rebounds": [[3, 4]]}), tmp_path)
    with pytest.raises(ValueError, match="increasing"):
        identify(m.model_copy(update={"force_curve": [[1, 2], [2, 1], [3, 5]]}), tmp_path)
    with pytest.raises(ValidationError):
        CompressionTest.model_validate(material() | {"mass_kg": float("inf")})


def test_drive_concept(tmp_path):
    m = PowerTrain.model_validate(mechanical())
    fail = search(m.model_copy(update={"motor_nm": 0.00001}), tmp_path)
    assert not fail["selected"] and not (tmp_path / "drive.step").exists()
    first = search(m, tmp_path)
    assert 0 < first["feasible"] < first["screened"] == 288
    assert first["cad"]["solids"] == 4 and first["selected"]["rpm"] == 300
    assert first["failed_checks"]["deflection"] > 0
    assert first["selected"]["demand_nm"] > 0.35


def test_rays_and_error_checks():
    mats = [
        np.array([[600.0, 0, 320, -600 * x], [0, 600, 180, 0], [0, 0, 1, 0]]) for x in [-70, 70]
    ]
    cams = [camera(m) for m in mats]
    points = [(p @ [10, 5, 660, 1])[:2] / 660 for p in mats]
    got = triangulate(cams, points, 1.0, 5.0)
    assert np.allclose(got["xyz_mm"], [10, 5, 660])
    assert triangulate(cams, points, 1.0, 30.0)["reason"] == "weak baseline"
    assert triangulate(cams, [points[0], None], 1.0, 5.0)["reason"] == "insufficient views"
    assert (
        triangulate(cams, [points[0], points[1] + [0.0, 10.0]], 1.0, 5.0)["reason"]
        == "reprojection"
    )
    assert triangulate(cams, points[::-1], 1.0, 5.0)["reason"] == "behind camera"
    with pytest.raises(ValueError):
        camera(np.zeros((3, 4)))
    v = {"handle": "0" * 32 + "." + "1" * 64, "projection": mats[0].tolist()}
    with pytest.raises(ValidationError, match="independent"):
        MultiCamera(views=[v, v])


def test_inputs_and_budgets():
    handle = "a" * 32 + "." + "b" * 64
    with pytest.raises(ValidationError, match="exactly one"):
        Transfer3D(
            handle=handle,
            passages=handle,
            roller_radius_mm=5,
            roller_center_d=1,
            crown_mm=1,
            speed_ratio=1,
            torque_nm=1,
        )
    from mccad.spatial_transfer import paired

    reference = [{"passed": n} for n in [1, 2, 3, 0]]
    other = [{"passed": n} for n in [2, 1, 3, 2]]
    contrast = paired(reference, other, [{"pair": i // 2} for i in range(4)])
    assert contrast["matched_blocks"] == 2 and contrast["wins"] == 1 and contrast["ties"] == 1
    assert contrast["delta"] == 2


@pytest.mark.skipif(
    not all(shutil.which(f) for f in ["ffmpeg", "ffprobe"]), reason="FFmpeg pair required"
)
def test_multiview_mcp(tmp_path):
    pytest.importorskip("cv2")
    from examples.contact_lab import run

    result = asyncio.run(run(tmp_path / "work", tmp_path / "out"))
    assert result["valid"] == 114 and result["unknown"] == list(range(65, 71))
    assert (
        json.loads((tmp_path / "out" / "material.json").read_bytes())["provenance"] == "synthetic"
    )
