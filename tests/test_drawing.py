import base64
import io
import itertools
import math

import cadquery as cq
import pytest
from PIL import Image, ImageDraw, ImageFont

from mccad.change import Accept, accept
from mccad.design_workflow import AttachmentName, upload_attachment
from mccad.drawing import DrawingRef, DrawingRequest, drawing_inspect, drawing_preview
from mccad.project_pdf import PDFSearch, workflow_pdf_search
from mccad.sketch_chat import SketchInput, sketch_submit
from mccad.step_board import StepBoard, drawing_step
from mccad.studio.board import Command, handle


def test_constrained_profiles(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "step-block"
    vertices = [[40, 300], [40, 100], [140, 100], [140, 200], [460, 200], [460, 300], [40, 300]]
    lines = [
        {"tool": "line", "points": [a, b], "view": "front"} for a, b in itertools.pairwise(vertices)
    ]
    lines.extend(
        [
            {"tool": "box", "view": "top", "points": [[40, 140], [460, 360]]},
            {"tool": "oval", "view": "top", "points": [[235, 235], [265, 265]]},
            {
                "tool": "pen",
                "view": "side",
                "points": [[140, 300], [140, 100], [260, 100], [360, 190], [360, 300], [140, 300]],
            },
        ]
    )
    sketch = sketch_submit(SketchInput(project=project, width=500, height=500, strokes=lines))[
        "sketch"
    ]
    scope = {"project": project}

    def build(**edit):
        result = drawing_preview(DrawingRequest(**scope, edit=edit))
        assert result["can_commit"]
        shape = cq.importers.importStep(
            str(tmp_path / "v2" / result["run"] / "assembly.step")
        ).val()
        assert shape.isValid() and len(shape.Solids()) == 1
        return result, shape

    first, _ = build(sketch=sketch, values={"width": 84, "depth": 44, "height": 40, "diameter": 8})
    scope["viewed_run"] = first["run"]
    second, shape = build(feature="board_stock", values={"width": 120, "depth": 50, "height": 60})
    bounds = shape.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx([120, 50, 60])
    cylinder = (
        next(f for f in shape.Faces() if f.geomType() == "CYLINDER")._geomAdaptor().Cylinder()
    )
    assert (cylinder.Location().X(), cylinder.Location().Y(), cylinder.Radius()) == pytest.approx(
        [60, 25, 4]
    )
    scope.pop("viewed_run")
    scope["base"] = accept(
        Accept(project=project, revision=second["revision"], preview=second["handle"])
    )["revision"]
    assert drawing_inspect(DrawingRef(**scope))["features"]["board_stock"]["height"] == 60
    _, revised = build(feature="board_hole_1", values={"diameter": 12})
    assert shape.Volume() - revised.Volume() == pytest.approx(math.pi * 20 * 30)
    with pytest.raises(ValueError, match="edge"):
        build(feature="board_hole_1", values={"diameter": 60})
    with pytest.raises(ValueError):
        drawing_inspect(DrawingRef(**scope, viewed_run=first["run"]))


def test_step_markup(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    handle("demo", Command(op="open", source="sample"))
    pin = {"thread": "demo", "revision": 0}
    mark = {"tool": "line", "view": "top", "points": [[50, 170], [120, 245]], "label": "Cable slot"}
    result = drawing_step(StepBoard(**pin, strokes=[mark]))
    assert all(n > 0 for n in result["reference_mm"])
    image = Image.open(io.BytesIO(base64.b64decode(result["background_png"])))
    assert image.size == (2160, 720)
    for x in range(0, 2160, 720):
        assert image.crop((x, 0, x + 720, 720)).convert("L").getextrema()[0] < 200
    assert drawing_step(StepBoard(**pin, include_png=False))["strokes"][0]["label"] == "Cable slot"
    with pytest.raises(ValueError, match="revision"):
        drawing_step(StepBoard(thread="demo", revision=1))


def test_ocr_provenance(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    image = Image.new("RGB", (1200, 650), "white")
    ImageDraw.Draw(image).text(
        (50, 60), "Mounting bracket 125 mm", fill="black", font=ImageFont.load_default(size=64)
    )
    data = io.BytesIO()
    image.save(
        data, format="PDF", append_images=[Image.new("RGB", image.size, "white")], save_all=True
    )

    def recognize(blob, pages):
        assert pages == [1, 2]
        return {1: {"status": "ocr", "text": "Mounting bracket 125 mm"}, 2: {"status": "blank"}}

    monkeypatch.setattr("mccad.page_ocr.recognize", recognize)
    row = upload_attachment(AttachmentName(project="scan", filename="mount.pdf"), data.getvalue())[
        "attachments"
    ][0]
    assert row["ocr_pages"] == [1] and row["blank_pages"] == [2]
    req = PDFSearch(project="scan", id=row["id"], query="bracket")
    assert workflow_pdf_search(req)["matches"][0]["source"] == "ocr"
    assert workflow_pdf_search(req.model_copy(update={"page": 2}))["source"] == "blank"
