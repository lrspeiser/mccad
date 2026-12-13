"""Build and retrieve signed, immutable local result bundles."""

import base64
import hashlib
import hmac
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from pydantic import Field

from .api import outputs, worker
from .electronics import verify_nominal
from .enclosure import Enclosure, estimates, model
from .instrument import Instrument
from .panel import emit
from .revisions import ROOT, Materialize, Missing, compile_model, load, sign
from .study import digest
from .validation import Strict


class Artifact(Strict):
    handle: str = Field(pattern=r"^[0-9a-f]{32}[.][0-9a-f]{64}$")
    name: str = Field(pattern="^[a-z][a-z0-9_.-]{0,80}$")
    offset: int = Field(ge=0, default=0)
    limit: int = Field(ge=1, le=65536, default=32768)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(root, name, data):
    (root / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def generate(root, source, plan, verify_spice):
    """Build in a private directory so a caller can check the result before publishing."""
    s = Enclosure.model_validate(source) if source["kind"] == "enclosure.v1" else None
    instrument = Instrument.model_validate(source) if source["kind"] == "instrument.v1" else None
    if instrument:
        s = instrument.housing
    if verify_spice and not s:
        raise ValueError("SPICE requires an enclosure circuit")
    save(root, "source.json", source)
    save(root, "plan.json", plan)
    worker("solids", root)
    prop = json.loads((root / "properties.json").read_text())
    conflicts = prop["interferences"]
    thermal = None
    spice = None
    warnings = []
    if conflicts:
        warnings.append("SOLID_INTERFERENCE")
    if s:
        emit(root, s, mounted=instrument is not None)
        thermal = instrument.metrics() if instrument else estimates(s)
        save(root, "screen.json", thermal)
        if not thermal["within_surface_limit"]:
            warnings.append("SURFACE_TEMPERATURE")
        if verify_spice:
            spice = verify_nominal(root, s, surface_c=thermal["surface_c"])
            save(root, "spice.json", spice)
    extra = {}
    if instrument:
        from .installation import issue

        extra["installation"] = issue(instrument, root, prop, plan)
        warnings.extend(extra["installation"]["failed"])
    return {
        **extra,
        "warnings": warnings,
        "interference_count": len(conflicts),
        "mass_g": prop["mass_g"],
        "center_mm": prop["center_mm"],
        "spice": spice,
        "surface_c": thermal["surface_c"] if thermal else None,
        "solids": prop["step_verified_solids"],
    }


def publish(root, record, built):
    """Bind the actual verified files to their immutable revision, then publish atomically."""
    plan = json.loads((root / "plan.json").read_text())
    if plan != record["plan"] or json.loads((root / "source.json").read_text()) != record["source"]:
        raise RuntimeError("source or plan changed since trial")
    run = uuid4().hex
    directory = outputs() / "v2"
    prop = json.loads((root / "properties.json").read_text())
    provenance = {
        "revision": record["revision"],
        "parent": record["parent"],
        "project": record["project"],
        "model_sha256": record["model_sha256"],
        "compiler": record["plan"]["compiler"],
        "cadquery": prop["cadquery"],
        "ocp": prop["ocp"],
        "python": sys.version.split()[0],
        "sources": {
            str(path.relative_to(ROOT)): sha(path)
            for path in [
                ROOT / "uv.lock",
                ROOT / "Cargo.lock",
                *sorted((ROOT / "mccad").glob("*.py")),
                *sorted((ROOT / "crates/model/src").glob("*.rs")),
            ]
        },
    }
    save(root, "provenance.json", provenance)
    manifest = {
        "run": run,
        "revision": record["revision"],
        "status": "exploratory",
        **built,
        "sha256": {path.name: sha(path) for path in sorted(root.iterdir())},
    }
    save(root, "manifest.json", manifest)
    handle = run + "." + sign(run + ":" + sha(root / "manifest.json"))
    root.rename(directory / run)
    return {**manifest, "handle": handle}


def verified_record(request: Materialize):
    record = load(request)
    source = record["source"]
    s = Enclosure.model_validate(source) if source["kind"] == "enclosure.v1" else None
    if source["kind"] == "instrument.v1":
        from .revisions import prepare

        _, trial = prepare(Instrument.model_validate(source))
        if trial["fingerprints"] != record["plan"]["fingerprints"]:
            raise RuntimeError(
                "installed design or supplier snapshot changed, recompile a new revision"
            )
    if s and digest(compile_model(model(s))["model"]) != record["model_sha256"]:
        raise RuntimeError("enclosure generator changed, recompile as a new revision")
    return record


def materialize(request: Materialize):
    record = verified_record(request)
    source = record["source"]
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        built = generate(root, source, record["plan"], request.verify_spice)
        return publish(root, record, built)


def artifact(request: Artifact):
    """The signature binds the complete file map and run. No client-supplied paths."""
    run, signature = request.handle.split(".")
    root = outputs() / "v2" / run
    index = root / "manifest.json"
    if not index.is_file() or not hmac.compare_digest(signature, sign(run + ":" + sha(index))):
        raise Missing("unknown or modified bundle")
    files = json.loads(index.read_text())["sha256"]
    if request.name != "manifest.json" and request.name not in files:
        raise Missing("unknown file")
    path = root / request.name
    signature = sha(path)
    if request.name in files and not hmac.compare_digest(signature, files[request.name]):
        raise ConflictFile("artifact digest mismatch")
    size = path.stat().st_size
    if request.offset > size:
        raise ValueError("offset exceeds file size")
    with path.open("rb") as f:
        f.seek(request.offset)
        content = f.read(request.limit)
        end = f.tell()
    return {
        "sha256": signature,
        "size": size,
        "offset": request.offset,
        "base64": base64.b64encode(content).decode("ascii"),
        "next_offset": end if end < size else None,
    }


class ConflictFile(RuntimeError):
    """Result bytes changed after publication."""
