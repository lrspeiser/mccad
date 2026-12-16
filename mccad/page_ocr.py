"""Local OCR for reference pages without an embedded text layer."""

import io
import json
import os
import shutil
import subprocess
import sys


def _run(args, data, timeout=35):
    return subprocess.run(args, input=data, capture_output=True, timeout=timeout, check=True).stdout


def _portable(data, page):
    from PIL import Image

    if not shutil.which("pdftoppm"):
        return {"status": "unavailable"}
    n = str(page)
    image = _run(
        ["pdftoppm", "-gray", "-singlefile", "-scale-to", "2600", "-f", n, "-l", n, "-"], data
    )
    with Image.open(io.BytesIO(image)) as pixels:
        if pixels.getextrema()[0] >= 250:
            return {"status": "blank"}
    if not shutil.which("tesseract"):
        return {"status": "unavailable"}
    text = _run(["tesseract", "stdin", "stdout", "--psm", "11"], image).decode().strip()
    return {"status": "ocr", "text": text} if text else {"status": "unreadable"}


def recognize(data, pages):
    exe = os.getenv("MCCAD_EXECUTABLE") if sys.platform == "darwin" else None
    if not pages:
        return {}
    if exe:
        try:
            result = _run(
                [exe, "--ocr-pdf", *map(str, pages)], data, min(1200, 240 + 6 * len(pages))
            )
            return {r["page"]: r for r in json.loads(result)}
        except (ValueError, OSError, subprocess.SubprocessError):
            return {}
    result = {}
    for n in pages:
        try:
            result[n] = _portable(data, n)
        except (ValueError, OSError, subprocess.SubprocessError):
            result[n] = {"status": "unreadable"}
    return result
