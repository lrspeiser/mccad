"""Build and retrieve signed, immutable local result bundles."""

import base64
import hashlib
import hmac
import json
import sys
import time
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


def generate(root, source, plan, verify_spice, materials=None, design_checks=None):
    """Build in a private directory so a caller can check the result before publishing."""
    s = Enclosure.model_validate(source) if source["kind"] == "enclosure.v1" else None
    instrument = Instrument.model_validate(source) if source["kind"] == "instrument.v1" else None
    if instrument:
        s = instrument.housing
    if verify_spice and not s:
        raise ValueError("SPICE requires an enclosure circuit")
    save(root, "source.json", source)
    save(root, "plan.json", plan)
    if materials is not None:
        save(root, "materials.json", materials)
    if design_checks:
        save(root, "design-check-plan.json", design_checks)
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
    if walls := prop.get("profile_walls"):
        extra["profile_walls"] = walls
        if not all(v["passed"] for v in walls.values()):
            warnings.append("PROFILE_WALL")
            extra["rejected"] = ["PROFILE_WALL"]
    if design_checks:
        report = prop["design_checks"]
        extra["design_checks"] = report
        if not report["passed"]:
            warnings.append("DESIGN_CHECK_FAILED")
            extra.setdefault("rejected", []).append("DESIGN_CHECK_FAILED")
    if materials is not None:
        mass = json.loads((root / "mass.json").read_text())
        extra["mass_review"] = {
            key: mass[key]
            for key in (
                "status",
                "mass_g",
                "known_mass_g",
                "max_mass_g",
                "missing_mass_count",
                "center_mm",
                "inertia_g_mm2",
            )
        }
        if mass["status"] in ("over_limit", "uncertain", "incomplete"):
            warnings.append("MASS_" + mass["status"].upper())
    if solved := plan.get("kinematics"):
        extra["mates"] = {
            "degrees_of_freedom": solved["degrees_of_freedom"],
            "joints": len(solved["joints"]),
        }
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


BLOCK = 1024 * 1024


def index_large_files(root):
    """Bind 1 MiB blocks so a remote 64 KiB read need not hash a 130 MiB STEP each time."""
    records = {}
    for p in sorted(root.iterdir()):
        if p.stat().st_size < 16 * BLOCK:
            continue
        with p.open("rb") as f:
            blocks = [hashlib.sha256(b).hexdigest() for b in iter(lambda: f.read(BLOCK), b"")]
        records[p.name] = {"size": p.stat().st_size, "blocks": blocks}
    return {"block_index": records} if records else {}


def authenticated_block(path, entry, offset, limit):
    size = entry["size"]
    if path.stat().st_size != size:
        raise ConflictFile("artifact size mismatch")
    if offset > size:
        raise ValueError("offset exceeds file size")
    first = offset // BLOCK
    end = min(offset + limit, size)
    buf = bytearray()
    with path.open("rb") as f:
        f.seek(first * BLOCK)
        for i in range(first, (end + BLOCK - 1) // BLOCK):
            chunk = f.read(BLOCK)
            if not hmac.compare_digest(hashlib.sha256(chunk).hexdigest(), entry["blocks"][i]):
                raise ConflictFile("artifact block digest mismatch")
            buf.extend(chunk)
    start = offset % BLOCK
    return bytes(buf[start : start + limit]), size, end


def publish(root, record, built):
    """Bind the actual verified files to their immutable revision, then publish atomically."""
    plan = json.loads((root / "plan.json").read_text())
    if plan != record["plan"] or json.loads((root / "source.json").read_text()) != record["source"]:
        raise RuntimeError("source or plan changed since trial")
    prop = json.loads((root / "properties.json").read_text())
    provenance = {
        "revision": record["revision"],
        "parent": record["parent"],
        **{key: record[key] for key in ("merge_parent", "restored_from") if key in record},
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
    if title := record.get("metadata", {}).get("title"):
        provenance["title"] = title
    save(root, "provenance.json", provenance)
    return publish_files(
        root,
        {
            "revision": record["revision"],
            "status": "exploratory",
            **built,
        },
    )


def publish_files(root, metadata, *, run=None):
    run = run or uuid4().hex
    manifest = {
        "run": run,
        **metadata,
        **index_large_files(root),
        "sha256": {path.name: sha(path) for path in sorted(root.iterdir())},
    }
    save(root, "manifest.json", manifest)
    handle = run + "." + sign(run + ":" + sha(root / "manifest.json"))
    destination = outputs() / "v2" / run
    try:
        root.rename(destination)
    except OSError:
        index = destination / "manifest.json"
        if not index.is_file() or sha(index) != sha(root / "manifest.json"):
            raise
        if any(
            not (destination / name).is_file() or sha(destination / name) != digest
            for name, digest in manifest["sha256"].items()
        ):
            raise ValueError("Existing immutable result has changed")
    if manifest.get("status") in (
        "cam_sequence",
        "robot_comparison",
        "branch_harness_review",
        "revision_review",
        "preview",
    ):
        from .review_history import remember

        remember(manifest, handle)
    return {**manifest, "handle": handle}


def verified_record(request: Materialize):
    record = load(request)
    source = record["source"]
    s = Enclosure.model_validate(source) if source["kind"] == "enclosure.v1" else None
    if source["kind"] == "instrument.v1" or source.get("swerve"):
        from .revisions import Custom, prepare

        _, trial = prepare((Custom if source.get("swerve") else Instrument).model_validate(source))
        if trial["fingerprints"] != record["plan"]["fingerprints"]:
            raise RuntimeError("design or supplier snapshot changed, recompile a new revision")
    if s and digest(compile_model(model(s))["model"]) != record["model_sha256"]:
        raise RuntimeError("enclosure generator changed, recompile as a new revision")
    return record


def build_record(root, record, verify_spice=False, *, keep_failed=False):
    source = record["source"]
    if not record["plan"]["placements"]:
        if record.get("metadata", {}).get("design_checks"):
            raise ValueError("The saved CAD checks require a nonempty assembly")
        if verify_spice:
            raise ValueError("SPICE requires an enclosure circuit")
        save(root, "source.json", source)
        save(root, "plan.json", record["plan"])
        save(
            root,
            "properties.json",
            {
                "interferences": [],
                "mass_g": 0,
                "center_mm": None,
                "step_verified_solids": 0,
                "cadquery": None,
                "ocp": None,
            },
        )
        return {
            "status": "empty",
            "geometry": "empty",
            "warnings": [],
            "interference_count": 0,
            "mass_g": 0,
            "center_mm": None,
            "solids": 0,
        }
    built = generate(
        root,
        source,
        record["plan"],
        verify_spice,
        record.get("metadata", {}).get("materials"),
        record.get("metadata", {}).get("design_checks"),
    )
    if not keep_failed and built.get("rejected"):
        if "DESIGN_CHECK_FAILED" in built["rejected"]:
            raise ValueError(
                "DESIGN_CHECK_FAILED: use revision_recheck to inspect failed project requirements"
            )
        raise ValueError("PROFILE_WALL: rebuild a passing profile before using this revision")
    if source.get("swerve"):
        from .swerve import replay
        from .swerve_brief import SwerveInputs

        task, trial = replay(
            SwerveInputs.model_validate(source["swerve"]),
            record["plan"]["model"],
            source.get("swerve_candidate"),
        )
        checks = task.verify(root, trial, built)
        if (
            built["warnings"]
            or built["mass_g"] > task.max_mass_g
            or any(not c.evidence()["passed"] for c in checks)
        ):
            failed = [c.name for c in checks if not c.evidence()["passed"]]
            reasons = [*built["warnings"], *failed]
            if built["mass_g"] > task.max_mass_g:
                reasons.append("mass exceeds budget")
            if "module_clashes" in failed:
                first = built["swerve"]["vendor"]["unexpected"][0]
                reasons.append(
                    f"corner {first['corner']} body {first['body']} intersects frame solid {first['frame_index']}"
                )
            if not keep_failed:
                raise ValueError("Swerve revision failed verification. " + ", ".join(reasons))
            built["rejected"] = reasons
    if not (root / "robot.glb").is_file():
        worker("model_view", root)
    return built


def materialize(request: Materialize):
    record = verified_record(request)
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        built = build_record(root, record, request.verify_spice)
        if request.branch != "main":
            built["branch"] = request.branch
        return publish(root, record, built)


def verified_manifest(handle):
    """Verify and return the exact signed manifest bytes before trusting any field."""
    run, signature = handle.split(".")
    root = outputs() / "v2" / run
    index = root / "manifest.json"
    if not index.is_file():
        raise Missing("unknown or modified bundle")
    raw = index.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not hmac.compare_digest(signature, sign(run + ":" + digest)):
        raise Missing("unknown or modified bundle")
    manifest = json.loads(raw)
    expiry = manifest.get("expires_at_unix")
    if expiry is not None and time.time() >= expiry:
        raise Missing("artifact access has expired")
    return root, manifest, raw, digest


def artifact(request: Artifact):
    """The signature binds the complete file map and run. No client-supplied paths."""
    root, manifest, raw, manifest_hash = verified_manifest(request.handle)
    files = manifest["sha256"]
    if request.name == "manifest.json":
        size = len(raw)
        if request.offset > size:
            raise ValueError("offset exceeds file size")
        content = raw[request.offset : request.offset + request.limit]
        end = request.offset + len(content)
        return {
            "sha256": manifest_hash,
            "size": size,
            "offset": request.offset,
            "base64": base64.b64encode(content).decode("ascii"),
            "next_offset": end if end < size else None,
        }
    if request.name not in files:
        raise Missing("unknown file")
    path = root / request.name
    entry = manifest.get("block_index", {}).get(request.name)
    if entry:
        signature = files[request.name]
        content, size, end = authenticated_block(path, entry, request.offset, request.limit)
    else:
        signature = sha(path)
        if not hmac.compare_digest(signature, files[request.name]):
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
