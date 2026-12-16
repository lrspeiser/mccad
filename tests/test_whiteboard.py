import base64
import io

import cadquery as cq
import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from mccad.agent_sessions import SessionTool, StartSession, agent_session_start, agent_session_tool
from mccad.design_workflow import AttachmentName, WorkflowProject, review_inputs, upload_attachment
from mccad.project_pdf import PDFSearch, workflow_pdf_search
from mccad.revisions import Missing
from mccad.sketch_chat import SketchInput, SketchRef, sketch_read, sketch_submit
from mccad.whiteboard import describe


def test_labels_and_projections(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    lines = [
        {
            "view": "front",
            "tool": "line",
            "points": [[30, 80], [270, 25]],
            "depth": 50,
            "end_depth": 200,
            "label": "Sloped return",
        },
        {"view": "side", "tool": "box", "points": [[70, 80], [240, 100]]},
        {"view": "top", "tool": "oval", "points": [[100, 50], [190, 190]], "depth": 150},
        {"view": "front", "tool": "text", "points": [[8, 10]], "label": "120 mm bracket"},
        {"view": "side", "tool": "arrow", "points": [[80, 280], [170, 100]], "label": "Mount"},
    ]
    spec = SketchInput(project="return", width=320, height=320, strokes=lines)
    result = sketch_submit(spec)
    assert result["mode"] == "whiteboard"
    data = sketch_read(SketchRef(project="return", sketch=result["sketch"], include_png=True))
    assert Image.open(io.BytesIO(base64.b64decode(data["png"]))).size == (960, 364)
    assert data["projections"][0] == {"side": [[50, 80], [200, 25]], "top": [[30, 269], [270, 119]]}
    assert data["projections"][1]["top"] == [[159.5, 79], [159.5, 249]]
    assert data["projections"][2]["front"] == [[100, 169], [190, 169]]
    assert data["projections"][3:] == [{}, {}]
    assert describe(data)["marks"][0]["label"] == "Sloped return"
    assert describe(data)["marks"][3]["label"] == "120 mm bracket"
    for invalid in ({"view": None}, {"depth": 320}, {"label_at": [405, 28]}, {"tool": "text"}):
        with pytest.raises(ValueError):
            sketch_submit(
                SketchInput(
                    project="return",
                    width=320,
                    height=320,
                    strokes=[lines[0] | invalid, *lines[1:]],
                )
            )


def test_three_view_step(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    strokes = [
        {"view": "top", "tool": "box", "points": [[50, 100], [449, 299]], "label": "100 mm wide"},
        {"view": "front", "tool": "box", "points": [[50, 175], [449, 274]]},
        {"view": "side", "tool": "box", "points": [[200, 175], [399, 274]]},
        {"view": "top", "tool": "text", "points": [[30, 30]], "label": "Example housing"},
        {"view": "side", "tool": "arrow", "points": [[120, 40], [260, 175]]},
    ]
    item = sketch_submit(SketchInput(project="block", width=500, height=500, strokes=strokes))
    session = agent_session_start(
        StartSession(
            project="block", sketch=item["sketch"], brief="Trace these three views, 100 mm wide."
        )
    )["session"]

    def call(name, **args):
        return agent_session_tool(SessionTool(session=session, tool=name, arguments=args))

    call(
        "set_brief_checks",
        contract={
            "checks": [
                {"kind": "span", "axis": "x", "label": "Width", "minimum": 99.9, "maximum": 100.1}
            ]
        },
    )
    report = call("sketch_preview", width_mm=100, label="Block")
    assert report["ready"] and report["image_check"]["status"] == "passed"
    solid = cq.importers.importStep(str(tmp_path / "v2" / report["id"] / "assembly.step")).val()
    bounds = solid.BoundingBox()
    assert solid.isValid() and (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx(
        (100, 50, 25), abs=0.01
    )


def pdf(n, locked=False):
    doc = PdfWriter()
    for i in range(n):
        page = doc.add_blank_page(width=540, height=700)
        if i == 0:
            continue
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        phrase = "Pilot diameter 13 mm" if i == n - 1 else "Dimensions only " * 10
        content.set_data(f"BT /F1 10 Tf 20 550 Td ({phrase}) Tj ET".encode())
        page[NameObject("/Contents")] = content
    if locked:
        doc.encrypt("secret")
    buf = io.BytesIO()
    doc.write(buf)
    return buf.getvalue()


def test_long_document(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    a = AttachmentName(project="mount", filename="Fixture.pdf")
    row = upload_attachment(a, pdf(166))["attachments"][0]
    assert row["pages"] == 166 and row["no_text_pages"] == [1] and row["truncated"]
    context, _ = review_inputs(WorkflowProject(project="mount"))
    assert context["sources"][0]["id"] == row["id"]
    assert "Pilot" not in row["text"]
    query = PDFSearch(project="mount", id=row["id"], query="pilot diameter")
    assert workflow_pdf_search(query)["matches"][0]["page"] == 166
    with pytest.raises(Missing):
        workflow_pdf_search(query.model_copy(update={"branch": "other"}))
    session = agent_session_start(StartSession(project="mount", brief="Check the pilot"))["session"]
    result = agent_session_tool(
        SessionTool(
            session=session, tool="search_project_pdf", arguments={"id": row["id"], "page": 166}
        )
    )
    assert "Pilot diameter 13 mm" in result["text"]
    (tmp_path / "workflow-files" / (row["id"] + ".pages.json")).write_text('["bad"]')
    assert workflow_pdf_search(query)["matches"][0]["page"] == 166
    with pytest.raises(ValueError, match="OCR"):
        upload_attachment(a, pdf(1))
    with pytest.raises(ValueError, match="password-protected"):
        upload_attachment(a, pdf(3, locked=True))


def test_whiteboard_and_pdf_http(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    from mccad.http import app

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "drawing-test")
    route = "/v2/workflow/pdf/search"
    project = {"project": "shelf"}
    with TestClient(app) as client:
        assert client.post(route, json=project).status_code == 401
        client.headers.update({"Authorization": "Bearer drawing-test"})
        attach = client.put("/v2/workflow/attachments/shelf/main/guide.pdf", content=pdf(166))
        assert attach.status_code == 200
        key = project | {"id": attach.json()["attachments"][0]["id"]}
        search = client.post(route, json=key | {"query": "pilot diameter"})
        assert search.json()["matches"][0]["page"] == 166
        assert "13 mm" in client.post(route, json=key | {"page": 166}).json()["text"]
        mark = {
            "view": "side",
            "tool": "line",
            "points": [[100, 80], [250, 80]],
            "label": "Shelf depth",
        }
        submit = client.post(
            "/v2/sketch/submit", json=project | {"width": 320, "height": 320, "strokes": [mark]}
        )
        assert submit.status_code == 200
        read = client.post("/v2/sketch/read", json=project | {"sketch": submit.json()["sketch"]})
        assert read.json()["strokes"][0]["label"] == "Shelf depth"
        assert read.json()["projections"][0]["top"] == [[159.5, 219], [159.5, 69]]
