"""Stage immutable native or verified exchange geometry for an engineering study."""

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from .assembly_edit import Handle, revision
from .packages import build_record, sha, verified_manifest, verified_record
from .revisions import Read, Sha
from .validation import Strict


class NativeCADSource(Read):
    kind: Literal["native"]
    revision: Sha


class CheckedSTEPSource(Strict):
    kind: Literal["exchange"]
    handle: Handle


CADSource = Annotated[NativeCADSource | CheckedSTEPSource, Field(discriminator="kind")]


@dataclass
class CADPin:
    pin: dict
    parts: set
    occurrences: set
    record: dict | None = None
    directory: Path | None = None
    manifest: dict | None = None

    def stage(self, root, *, viewer):
        if self.record is not None:
            built = build_record(root, self.record)
            if self.pin["branch"] != "main":
                built["branch"] = self.pin["branch"]
            return built

        names = ["assembly.step", "edit-tree.json", "reopened.json"]
        if viewer:
            names.append("assembly.glb")
        for name in names:
            expected = self.manifest["sha256"].get(name)
            if not expected:
                raise ValueError(f"Checked STEP bundle does not contain {name}")
            captured = root / name
            shutil.copyfile(self.directory / name, captured)
            if sha(captured) != expected:
                raise ValueError(f"CAD source digest changed: {name}")
        checked = json.loads((root / "reopened.json").read_text())
        if checked["sha256"] != self.pin["step_sha256"] or checked["placements"] != len(
            self.occurrences
        ):
            raise ValueError("STEP does not match the verified exchange result")
        return {"source": self.pin["source_sha256"], "warnings": []}


def native_pin(source: Read, record):
    model = record["plan"]["model"]
    if not model["occurrences"]:
        raise ValueError("EMPTY_PROJECT: add CAD geometry before starting an engineering check")
    pin = {
        "kind": "native",
        "project": source.project,
        "branch": source.branch,
        "revision": record["revision"],
        "model_sha256": record["model_sha256"],
    }
    return CADPin(pin, set(model["parts"]), set(model["occurrences"]), record=record)


def pin_cad(source: CADSource):
    if isinstance(source, NativeCADSource):
        return native_pin(source, verified_record(source))
    _, tree = revision(source.handle)
    directory, manifest, _, _ = verified_manifest(source.handle)
    occurrences = {row["id"] for row in tree["instances"]}
    pin = {
        "kind": source.kind,
        "source_sha256": tree["source"],
        "run": manifest["run"],
        "step_sha256": manifest["sha256"].get("assembly.step"),
    }
    return CADPin(pin, occurrences, occurrences, directory=directory, manifest=manifest)
