"""Bounded, page-addressable text for project PDF references."""

import hashlib
import io
import json
import re
from pathlib import Path
from uuid import uuid4

from pydantic import Field

from .design_workflow import FileID, WorkflowProject, blob, workflow_read
from .revisions import Conflict, Missing

MAX_PAGES = 600
MAX_CHARS = 4_000_000


class PDFSearch(WorkflowProject):
    id: FileID
    query: str = Field(default="", max_length=200)
    page: int | None = Field(default=None, ge=1, le=MAX_PAGES)
    offset: int = Field(default=0, ge=0, le=MAX_CHARS)
    limit: int = Field(default=5, ge=1, le=10)


def extract_pages(data):
    from pypdf import PdfReader

    try:
        doc = PdfReader(io.BytesIO(data), strict=False)
        if doc.is_encrypted and not doc.decrypt(""):
            raise ValueError("Unlock the password-protected PDF before attaching it.")
        if not 1 <= len(doc.pages) <= MAX_PAGES:
            raise ValueError(f"Attach a PDF with 1–{MAX_PAGES} pages or split it into sections.")
        pages = []
        total = 0
        for i, page in enumerate(doc.pages, 1):
            try:
                text = (page.extract_text() or "").strip()
            except Exception as exc:
                raise ValueError(
                    f"Could not read PDF page {i}. Re-export that page or split the PDF."
                ) from exc
            total += len(text)
            if total > MAX_CHARS:
                raise ValueError(
                    "PDF text exceeds 4 million characters. Split the PDF into sections."
                )
            pages.append(text)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Could not open this PDF. Export an unlocked PDF and try again.") from exc
    if not any(pages):
        raise ValueError(
            "No selectable PDF text. Run text recognition (OCR) or attach a page as a picture."
        )
    return pages


def cache_pages(file: Path, pages):
    encoded = json.dumps(pages, ensure_ascii=False).encode()
    tmp = file.with_suffix("." + uuid4().hex + ".tmp")
    try:
        tmp.write_bytes(encoded)
        tmp.replace(file.with_suffix(".pages.json"))
    finally:
        tmp.unlink(missing_ok=True)
    return hashlib.sha256(encoded).hexdigest()


def _read_pages(row):
    file = blob(row)
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["id"]:
        raise Conflict("The attachment bytes changed")
    cache = file.with_suffix(".pages.json")
    if row.get("index_sha256") and cache.is_file():
        encoded = cache.read_bytes()
        if hashlib.sha256(encoded).hexdigest() == row["index_sha256"]:
            return json.loads(encoded)
    return extract_pages(data)


def workflow_pdf_search(request: PDFSearch) -> dict[str, object]:
    """Read a PDF page (one-based) or search text across all pages. Use workflow_read for the attachment id."""
    row = next(
        (
            r
            for r in workflow_read(request)["attachments"]
            if r["id"] == request.id and r["media_type"] == "application/pdf"
        ),
        None,
    )
    if not row:
        raise Missing("Choose a PDF attached to this project and branch")
    pages = _read_pages(row)
    result = {
        "filename": row["filename"],
        "pages": len(pages),
        "no_text_pages": [i for i, s in enumerate(pages, 1) if not s],
    }
    if request.page is not None:
        if request.page > len(pages):
            raise ValueError(f"Choose a page between 1 and {len(pages)}")
        text = pages[request.page - 1]
        end = request.offset + 10_000
        return {
            **result,
            "page": request.page,
            "text": text[request.offset : end],
            "next_offset": end if end < len(text) else None,
        }
    query = " ".join(request.query.casefold().split())
    terms = set(re.findall(r"\w+", query))
    if not terms or len(terms) > 24:
        raise ValueError("Supply a search phrase of 1–24 words or a page number")
    matches = []
    for i, page in enumerate(pages, 1):
        text = " ".join(page.split())
        lower = text.casefold()
        hits = [lower.find(word) for word in terms if word in lower]
        if not hits:
            continue
        pos = lower.find(query)
        rank = (pos >= 0, len(hits), -i)
        start = max(0, (pos if pos >= 0 else min(hits)) - 360)
        matches.append((rank, {"page": i, "excerpt": text[start : start + 1200]}))
    matches.sort(reverse=True)
    end = request.offset + request.limit
    return {
        **result,
        "matches": [m for _, m in matches[request.offset : end]],
        "next_offset": end if end < len(matches) else None,
    }
