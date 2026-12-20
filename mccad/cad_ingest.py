"""Resumable CAD uploads within the existing workspace or authenticated HTTP scope."""

import base64
import binascii
from typing import Literal

from pydantic import Field

from .api import outputs
from .imports import (
    AssemblyReview,
    home,
    import_info,
    install,
    install_lock,
    max_import_bytes,
    review,
)
from .packages import sha
from .reference_limits import MAX_ATTACHMENT as EVIDENCE_UPLOAD_BYTES
from .revisions import Conflict, Missing, Sha
from .validation import Strict

# Keep encoded chunks plus metadata below the HTTP JSON request limit.
CHUNK_BYTES = 45 * 1024
CadFormat = Literal["step", "iges", "brep"]
UploadFormat = Literal[
    "step", "iges", "brep", "mccad", "kicad_pcb", "kicad_sch", "evidence", "video"
]
PROJECT_UPLOAD_BYTES = 32 * 1024 * 1024


class UploadSource(Strict):
    sha256: Sha
    format: UploadFormat
    size: int = Field(gt=0)


class RegisterCAD(UploadSource):
    offset: int = Field(default=0, ge=0)
    data_base64: str | None = Field(default=None, min_length=4, max_length=4 * CHUNK_BYTES // 3)


class ImportCAD(UploadSource):
    format: CadFormat
    expected_unit: Literal["mm", "cm", "m", "um", "in", "ft"] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


def upload_path(request):
    if request.format in {"kicad_pcb", "kicad_sch"}:
        ceiling = 16 * 1024 * 1024
    elif request.format == "evidence":
        ceiling = EVIDENCE_UPLOAD_BYTES
    else:
        ceiling = PROJECT_UPLOAD_BYTES if request.format == "mccad" else max_import_bytes()
    if request.size > ceiling:
        raise ValueError("CAD input exceeds the configured import size limit")
    return outputs() / "uploads" / f"{request.format}-{request.sha256}-{request.size}"


def receipt(request, received):
    complete = received == request.size
    return {
        "sha256": request.sha256,
        "format": request.format,
        "size": request.size,
        "received": received,
        "next_offset": None if complete else received,
        "complete": complete,
    }


def register(request: RegisterCAD):
    base = upload_path(request)
    complete = base / f"source.{request.format}"
    pending = base / "source.part"
    try:
        data = base64.b64decode(request.data_base64, validate=True) if request.data_base64 else b""
    except (binascii.Error, ValueError) as exc:
        raise ValueError("CAD upload data must be valid base64") from exc
    if request.offset + len(data) > request.size:
        raise ValueError("CAD upload chunk exceeds the declared size")
    base.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with install_lock(base):
        path = complete if complete.is_file() else pending
        received = path.stat().st_size if path.is_file() else 0
        if data:
            if request.offset > received:
                raise Conflict(f"UPLOAD_OFFSET: next offset is {received}")
            repeated = min(len(data), received - request.offset)
            if repeated:
                with path.open("rb") as f:
                    f.seek(request.offset)
                    if f.read(repeated) != data[:repeated]:
                        raise Conflict(
                            f"UPLOAD_BYTES: previously staged bytes differ at {request.offset}"
                        )
            if repeated < len(data):
                base.mkdir(mode=0o700, exist_ok=True)
                with pending.open("ab") as f:
                    f.write(data[repeated:])
                received += len(data) - repeated
        if not complete.is_file() and received == request.size:
            if sha(pending) != request.sha256:
                pending.unlink()
                raise Conflict("UPLOAD_DIGEST: SHA-256 mismatch, upload reset to offset 0")
            pending.replace(complete)
        return receipt(request, received)


def finish_stream(request: UploadSource, spool):
    """Promote one verified binary upload to the same store used by registered chunks."""
    if spool.stat().st_size != request.size or sha(spool) != request.sha256:
        raise Conflict("UPLOAD_DIGEST: file size or SHA-256 differs from its declaration")
    base = upload_path(request)
    with install_lock(base):
        base.mkdir(mode=0o700, exist_ok=True)
        spool.replace(base / f"source.{request.format}")
        (base / "source.part").unlink(missing_ok=True)
    return receipt(request, request.size)


def import_cad(request: ImportCAD):
    base = upload_path(request)
    path = base / f"source.{request.format}"
    if not path.is_file():
        raise Missing("CAD upload has not been completed in this workspace")
    if path.stat().st_size != request.size:
        raise Conflict("Registered CAD upload size changed")
    source = install(path, expected_sha=request.sha256, expected_unit=request.expected_unit)
    result = review(AssemblyReview(source=source, offset=request.offset, limit=request.limit))
    info = result["summary"].get("input") or import_info(home(source))
    return dict(result, source=source, input=info)
