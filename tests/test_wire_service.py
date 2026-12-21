"""Service screens are for a reversible fit trial, never a termination approval."""

import struct
from types import SimpleNamespace

import cadquery as cq
import numpy as np

from mccad.wire_service import free_span, print_samples, review
from mccad.wire_supports import pad


def test_access_and_print_frame(tmp_path):
    origin = np.array([40.0, 10.0, -5.0])
    direction = np.array([0.0, 0.0, 1.0])
    normal = np.array([1.0, 0.0, 0.0])
    stock = cq.Workplane().box(20, 40, 60).translate((30, 10, -5)).val()
    part = pad(origin, normal, direction, 14, 4, stock)
    mount = {
        "name": "pad_1",
        "base_mm": origin,
        "normal": normal,
        "direction": direction,
        "center_mm": origin + 14 * normal,
        "width_mm": 15,
        "cable": "line",
        "host": "stock",
    }
    record = {
        "mounts": [mount],
        "additions": {"pad_1": "p"},
        "devices": [],
        "routes": [{"name": "line", "target": "end", "length_mm": 100}],
        "release_ready": False,
    }
    line = np.linspace([54, 10, -45], [54, 10, 55], 101)
    scene = SimpleNamespace(
        nearby=lambda *_: [], rows={"stock": {"names": ["side"]}}, added={"pad_1": part}
    )
    assert free_span(line, []) == 100
    review(scene, record, {"line": line})
    assert record["service"]["paths"][0]["span_mm"] == 60
    assert mount["obstacles"] == []
    scene.added["other"] = cq.Workplane().box(5, 5, 5).translate((43, 28, -5)).val()
    review(scene, record, {"line": line})
    assert record["service"]["paths"][0]["status"] == "Tight access"
    assert record["service"]["paths"][0]["span_mm"] == 100
    assert mount["obstacles"] == ["other"]
    assert not record["release_ready"]
    rows = [{"id": "p", "ref": "a", "matrix": np.eye(4).tolist()}]
    print_samples(tmp_path, record, rows, {"a": part})
    blob = (tmp_path / "pad_1.stl").read_bytes()
    xyz = np.array([t[3:12] for t in struct.iter_unpack("<12fH", blob[84:])]).reshape(-1, 3)
    assert np.allclose(xyz.min(axis=0), [-7.5, -6, 0])
    assert np.allclose(xyz.max(axis=0), [7.5, 6, 8.8])


def test_blocked_and_unsupported_are_distinct():
    report = {
        "mounts": [],
        "devices": [],
        "routes": [
            {"name": "a", "target": "one", "length_mm": 30},
            {"name": "b", "target": "two", "blocked": "No approach"},
        ],
    }
    review(SimpleNamespace(added={}), report, {"a": np.array([[0, 0, 0], [0, 0, 30]])})
    blocked, free = report["service"]["paths"]
    assert blocked["status"] == "No path" and blocked["span_mm"] is None
    assert free["status"] == "No pad found" and free["span_mm"] == 30
