"""Local, append-only design history shared by the Python, HTTP and MCP adapters."""

import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from .api import outputs
from .enclosure import Enclosure, Grid, estimates, model, sweep
from .formed_dimensions import dimensions as formed_dimensions
from .formed_dimensions import update as update_formed_dimension
from .instrument import Instrument
from .mate_inputs import (
    AssemblyOp,
    DriveMate,
    PlaceFrame,
    RemoveMate,
    SetConnector,
    SetMate,
    allow_free_placement,
    update_assembly_graph,
)
from .project_intent import ProjectIntent
from .sketch_driver import SketchDriver, drive_dimension, regenerate
from .study import digest
from .swerve_brief import SwerveInputs
from .validation import Strict

Project = Annotated[str, Field(pattern="^[a-z][a-z0-9_-]{0,47}$")]
Branch = Project
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,80}$")]
FeatureID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Sha = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
ROOT = Path(__file__).resolve().parents[1]


class Conflict(ValueError):
    """The command's base or idempotency key conflicts with prior history."""


class StaleHead(Conflict):
    def __init__(self, project, branch, expected, actual):
        self.details = {
            "code": "STALE_BASE",
            "project": project,
            "branch": branch,
            "expected": expected,
            "actual": actual,
        }
        super().__init__(f"STALE_BASE: {project}/{branch} head is {actual}")


class Missing(ValueError):
    """No matching resource."""


class ProfileRule(Strict):
    outer: FeatureID
    # Each tool maps to the cut consuming it. None of the cuts can be silently bypassed.
    cuts: dict[FeatureID, FeatureID] = Field(min_length=1, max_length=16)
    through: list[FeatureID] = Field(default_factory=list, max_length=16)
    min_wall_mm: float = Field(gt=0, le=1000)


class Custom(Strict):
    study_pose: Annotated[str, Field(min_length=1, max_length=80)] | None = Field(
        default=None, exclude_if=lambda x: x is None
    )

    @model_validator(mode="before")
    @classmethod
    def axis_angles(cls, raw):
        from .cad_preflight import rotations

        if isinstance(raw, dict) and isinstance(raw.get("graph"), dict):
            return {**raw, "graph": rotations(raw["graph"])}
        return raw

    profile_rules: dict[FeatureID, ProfileRule] = Field(
        default_factory=dict, max_length=8, exclude_if=lambda x: not x
    )
    sketch_drivers: dict[FeatureID, SketchDriver] = Field(
        default_factory=dict,
        max_length=16,
        exclude_if=lambda x: not x,
        description="Named driving constraints returned by sketch_solve, keyed by sketch_extrude feature. Regenerated before each build.",
    )
    swerve: SwerveInputs | None = Field(default=None, exclude_if=lambda x: x is None)
    swerve_candidate: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{24}$", exclude_if=lambda x: x is None
    )
    kind: Literal["custom.v1"]
    graph: dict[str, JsonValue] = Field(
        description="See contracts/model.json. Normalized to mm on commit."
    )


class Length(Strict):
    value: float = Field(ge=-5000, le=5_000_000)
    unit: Literal["mm", "um", "in"]

    def mm(self):
        um = Decimal(str(self.value)) * {"mm": 1000, "um": 1, "in": 25400}[self.unit]
        if um != um.to_integral_value():
            raise ValueError("require a 1 um grid")
        return float(um / 1000)


class SetLength(Strict):
    op: Literal["parameter.set"]
    id: Literal["width_mm", "depth_mm", "height_mm", "wall_mm", "port_x_mm", "clearance_mm"]
    value: Length


class Replace(Strict):
    op: Literal["feature.replace"]
    id: str
    value: dict[str, JsonValue]


class Place(Strict):
    op: Literal["occurrence.place"]
    id: str
    origin_mm: list[float] = Field(min_length=3, max_length=3)


class Dimension(Strict):
    op: Literal["sketch.dimension"]
    id: str
    dimension: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    value: Length


class Angle(Strict):
    value: float = Field(ge=-360, le=360)
    unit: Literal["deg"]


class Ratio(Strict):
    value: float = Field(ge=0, le=1)
    unit: Literal["ratio"]


class FeatureDimension(Strict):
    op: Literal["feature.dimension"]
    id: FeatureID
    dimension: FeatureID
    section: int | None = Field(default=None, ge=1, le=12)
    value: Length | Angle | Ratio


class StackEdit(Strict):
    id: FeatureID


class SuppressStep(StackEdit):
    op: Literal["feature.suppress"]
    step: FeatureID
    suppressed: bool


class ReorderSteps(StackEdit):
    op: Literal["feature.reorder"]
    steps: list[FeatureID] = Field(min_length=1, max_length=32)


class ReplaceStep(StackEdit):
    op: Literal["feature.step.replace"]
    step: FeatureID
    value: dict[str, JsonValue]


class SetDivider(Strict):
    op: Literal["divider.set"]
    value: Literal["pair-1k", "pair-4k7", "pair-22k"]


Source = Annotated[Enclosure | Custom | Instrument, Field(discriminator="kind")]


class Write(Strict):
    project: Project
    key: Key
    branch: Branch = Field(default="main", exclude_if=lambda value: value == "main")
    base: Sha | None = None
    source: Source | None = None
    metadata: ProjectIntent | None = Field(default=None, exclude_if=lambda value: value is None)
    operations: list[
        Annotated[
            SetLength
            | SetDivider
            | Replace
            | Place
            | Dimension
            | FeatureDimension
            | SuppressStep
            | ReorderSteps
            | ReplaceStep
            | SetConnector
            | PlaceFrame
            | SetMate
            | DriveMate
            | RemoveMate,
            Field(discriminator="op"),
        ]
    ] = Field(default_factory=list, max_length=384)

    @model_validator(mode="after")
    def exclusive(self):
        if self.source is not None and self.operations:
            raise ValueError("submit either a source or one or more typed operations")
        if self.source is None:
            if not self.operations and self.metadata is None:
                raise ValueError("submit a source, typed operations or project metadata")
            if not self.base:
                raise ValueError("edits require a base revision")
        return self


class Merge(Strict):
    action: Literal["merge"] = "merge"
    project: Project
    key: Key
    branch: Branch = "main"
    base: Sha
    source_branch: Branch
    source_head: Sha
    resolutions: dict[
        Annotated[str, Field(pattern=r"^/", max_length=768)], Literal["base", "target", "source"]
    ] = Field(default_factory=dict, max_length=128)

    @model_validator(mode="after")
    def distinct(self):
        if self.branch == self.source_branch:
            raise ValueError("Merge two distinct branches")
        return self


class Restore(Strict):
    action: Literal["restore"] = "restore"
    project: Project
    key: Key
    branch: Branch = "main"
    base: Sha
    revision: Sha


Command = Write | Merge | Restore


class Read(Strict):
    project: Project
    branch: Branch = Field(default="main", exclude_if=lambda value: value == "main")
    revision: Sha | None = None


class Sweep(Read):
    grid: Grid = Field(default_factory=Grid)


class Materialize(Strict):
    project: Project
    branch: Branch = Field(default="main", exclude_if=lambda value: value == "main")
    revision: Sha
    verify_spice: bool = False


def model_schema():
    """Public feature graph grammar generated from the Rust compiler."""
    return json.loads((ROOT / "contracts/model.json").read_text())


def compile_model(graph):
    return model_process(graph)


def model_binary():
    binary = ROOT / "target" / "release" / ("mccad-model.exe" if os.name == "nt" else "mccad-model")
    if not binary.is_file():
        raise RuntimeError("compile the local engine with cargo build --locked --release")
    return binary


def model_process(payload, *arguments):
    binary = model_binary()
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    if len(body.encode()) > 1048576:
        raise ValueError("model exceeds 1 MiB")
    try:
        result = subprocess.run(
            [str(binary), *arguments],
            input=body,
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
            env={},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise RuntimeError("model compiler unavailable") from exc
    if result.returncode == 2:
        raise ValueError(result.stderr.strip()[:500])
    if result.returncode:
        raise RuntimeError("model compiler failed")
    return json.loads(result.stdout)


@contextmanager
def ledger():
    path = outputs() / "v2"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path / "designs.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS revisions(
                seq INTEGER PRIMARY KEY, project TEXT NOT NULL, revision TEXT NOT NULL UNIQUE,
                command_key TEXT NOT NULL, request_sha TEXT NOT NULL, record TEXT NOT NULL,
                UNIQUE(project,command_key));
            CREATE INDEX IF NOT EXISTS history ON revisions(project,seq);
            CREATE TABLE IF NOT EXISTS revision_branches(
                project TEXT NOT NULL, name TEXT NOT NULL, revision TEXT NOT NULL,
                start TEXT NOT NULL, PRIMARY KEY(project,name));
            CREATE TABLE IF NOT EXISTS review_receipts(
                seq INTEGER PRIMARY KEY, project TEXT NOT NULL, branch TEXT NOT NULL,
                revision TEXT NOT NULL, handle TEXT NOT NULL UNIQUE);
            CREATE INDEX IF NOT EXISTS receipt_history ON review_receipts(project,branch,revision,seq);
            CREATE TABLE IF NOT EXISTS review_sources(
                project TEXT NOT NULL, branch TEXT NOT NULL, revision TEXT NOT NULL,
                seq INTEGER NOT NULL REFERENCES review_receipts(seq),
                PRIMARY KEY(project,branch,revision,seq));
            CREATE TABLE IF NOT EXISTS revision_commands(
                project TEXT NOT NULL, command_key TEXT NOT NULL, request_sha TEXT NOT NULL,
                revision TEXT NOT NULL, PRIMARY KEY(project,command_key));
            CREATE TABLE IF NOT EXISTS branch_imports(
                project TEXT NOT NULL, branch TEXT NOT NULL, archive_sha TEXT NOT NULL,
                receipt TEXT NOT NULL, PRIMARY KEY(project,branch,archive_sha));
            CREATE TABLE IF NOT EXISTS project_imports(
                project TEXT NOT NULL, archive_sha TEXT NOT NULL, receipt TEXT NOT NULL,
                PRIMARY KEY(project,archive_sha));
            CREATE TABLE IF NOT EXISTS signing(key BLOB NOT NULL, singleton INTEGER PRIMARY KEY CHECK(singleton=1));
        """)
        with db:
            yield db
    finally:
        db.close()


def sign(message):
    with ledger() as db:
        db.execute("INSERT OR IGNORE INTO signing VALUES(?,1)", (os.urandom(32),))
        secret = db.execute("SELECT key FROM signing WHERE singleton=1").fetchone()[0]
    return hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()


def checked(row):
    record = json.loads(row["record"])
    if digest(record) != row["revision"] or record["project"] != row["project"]:
        raise RuntimeError("revision integrity check failed")
    return record | {"revision": row["revision"]}


def row_at(db, project, revision):
    return db.execute(
        "SELECT * FROM revisions WHERE project=? AND revision=?", (project, revision)
    ).fetchone()


def head(db, project, branch="main"):
    pointer = db.execute(
        "SELECT revision FROM revision_branches WHERE project=? AND name=?", (project, branch)
    ).fetchone()
    if pointer:
        record = row_at(db, project, pointer["revision"])
        if record is None:
            raise RuntimeError("branch head is missing from the revision ledger")
        return record
    if branch != "main":
        raise Missing(f"unknown branch {branch}")
    # Older workspaces used the last row as main. Pin main before inserting side history.
    return db.execute(
        "SELECT * FROM revisions WHERE project=? ORDER BY seq DESC LIMIT 1", (project,)
    ).fetchone()


def set_head(db, project, branch, revision, *, reviewed=False):
    # Protect active integration rounds even if another client uses the basic commit path.
    if (
        branch == "main"
        and not reviewed
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='integration_drafts'"
        ).fetchone()
    ):
        protected = db.execute(
            """
            SELECT 1 FROM integration_drafts d JOIN revision_branches b
            ON b.project=d.project AND b.revision=d.base AND b.name='main'
            WHERE d.project=? AND d.state='submitted' AND b.revision!=? LIMIT 1
        """,
            (project, revision),
        ).fetchone()
        if protected:
            raise Conflict(
                "Assembly review in progress. Use a draft branch or approve a checked candidate."
            )

    db.execute(
        """
        INSERT INTO revision_branches(project,name,revision,start) VALUES(?,?,?,?)
        ON CONFLICT(project,name) DO UPDATE SET revision=excluded.revision
        """,
        (project, branch, revision, revision),
    )


def load(request: Read | Materialize):
    with ledger() as db:
        row = (
            row_at(db, request.project, request.revision)
            if request.revision
            else head(db, request.project, request.branch)
        )
        if row is None:
            raise Missing("unknown project or revision")
        return checked(row)


def require_head(db, project, branch, revision):
    row = head(db, project, branch)
    current = checked(row) if row is not None else None
    actual = current["revision"] if current else None
    if actual != revision:
        raise StaleHead(project, branch, revision, actual)
    return current


def public(record):
    return {key: value for key, value in record.items() if key != "plan"}


def read(request: Read):
    return public(load(request))


def explore_enclosure(request: Sweep):
    record = load(request)
    if record["source"]["kind"] != "enclosure.v1":
        raise ValueError("sweep requires an enclosure revision")
    return {
        "revision": record["revision"],
        **sweep(Enclosure.model_validate(record["source"]), request.grid),
    }


def edit_stack(feature, operation):
    if feature["op"] != "feature_stack":
        raise ValueError(f"FEATURE_STACK_REQUIRED: {operation.id}")
    steps = {step["id"]: step for step in feature["steps"]}
    if isinstance(operation, ReorderSteps):
        if len(operation.steps) != len(steps) or set(operation.steps) != steps.keys():
            raise ValueError("STACK_ORDER: list every step once")
        feature["steps"] = [steps[name] for name in operation.steps]
    elif operation.step not in steps:
        raise ValueError(f"UNKNOWN_STACK_STEP: {operation.step}")
    elif isinstance(operation, SuppressStep):
        steps[operation.step]["suppressed"] = operation.suppressed
    else:
        steps[operation.step]["operation"] = operation.value


def edited(request, parent):
    if request.source:
        return request.source
    data = deepcopy(parent["source"])
    if data["kind"] == "instrument.v1":
        for op in request.operations:
            if isinstance(op, SetLength) and op.id != "port_x_mm":
                data["housing"][op.id] = op.value.mm()
            elif isinstance(op, SetDivider):
                data["housing"]["divider"] = op.value
            else:
                raise ValueError("change site-controlled interfaces via a new brief")
        return Instrument.model_validate(data)
    for op in request.operations:
        if isinstance(op, AssemblyOp) and data["kind"] == "custom.v1":
            update_assembly_graph(data["graph"], op)
            data.pop("swerve", None)
            data.pop("swerve_candidate", None)
        elif (
            isinstance(op, (Replace, Place, Dimension, FeatureDimension, StackEdit))
            and data["kind"] == "custom.v1"
        ):
            entries = data["graph"]["occurrences" if isinstance(op, Place) else "features"]
            if op.id not in entries:
                raise ValueError(f"unknown {op.op.split('.')[0]} {op.id}")
            data.pop("swerve", None)  # Arbitrary geometry edits invalidate manufacturing evidence.
            data.pop("swerve_candidate", None)
            if isinstance(op, Replace):
                entries[op.id] = op.value
                data.get("sketch_drivers", {}).pop(op.id, None)
            elif isinstance(op, Place):
                allow_free_placement(data["graph"], op.id)
                entries[op.id]["origin"] = op.origin_mm
            elif isinstance(op, StackEdit):
                edit_stack(entries[op.id], op)
            elif isinstance(op, FeatureDimension):
                update_formed_dimension(entries[op.id], op)
            else:
                from .sketch import set_dimension

                if driver := data.get("sketch_drivers", {}).get(op.id):
                    drive_dimension(driver, op.dimension, op.value.mm())
                else:
                    set_dimension(entries[op.id], op.dimension, op.value.mm())
        elif isinstance(op, SetLength) and data["kind"] == "enclosure.v1":
            data[op.id] = op.value.mm()
        elif isinstance(op, SetDivider) and data["kind"] == "enclosure.v1":
            data["divider"] = op.value
        else:
            raise ValueError(f"{op.op} incompatible with {data['kind']}")
    return (Custom if data["kind"] == "custom.v1" else Enclosure).model_validate(data)


def apply_parameter_bindings(source, settings):
    from .sketch import set_dimension

    if source.kind != "custom.v1":
        raise ValueError(
            "PARAMETER_BINDING_SOURCE: parameter bindings require a custom native model"
        )
    graph = deepcopy(source.graph)
    drivers = {k: v.model_dump() for k, v in source.sketch_drivers.items()}
    features = graph.get("features")
    scales = {"mm": 1, "um": 1000, "in": 1 / 25.4}
    unit = graph.get("unit")
    if not isinstance(features, dict) or not isinstance(unit, str) or unit not in scales:
        raise ValueError(
            "PARAMETER_BINDING_SOURCE: a native model requires features and a length unit"
        )
    length_scale = scales[unit]

    values = settings.effective_parameters()
    for name, binding in settings.parameter_bindings.items():
        feature = features.get(binding.feature)
        if not isinstance(feature, dict) or "op" not in feature:
            raise ValueError(f"PARAMETER_BINDING_FEATURE: {name} cannot find {binding.feature}")
        quantity = values[binding.parameter]
        value = quantity.model_dump()
        if quantity.unit == "m":
            value = {"value": float(Decimal(str(quantity.value)) * 1000), "unit": "mm"}
        try:
            if binding.op == "sketch.dimension":
                length = Length.model_validate(value).mm()
                if driver := drivers.get(binding.feature):
                    drive_dimension(driver, binding.dimension, length)
                else:
                    set_dimension(feature, binding.dimension, length * length_scale)
            else:
                operation = FeatureDimension(
                    op=binding.op,
                    id=binding.feature,
                    dimension=binding.dimension,
                    section=binding.section,
                    value=value,
                )
                update_formed_dimension(feature, operation, length_scale=length_scale)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise ValueError(f"PARAMETER_BINDING_TARGET: {name}: {exc}") from exc

    resolved = {k: SketchDriver.model_validate(v) for k, v in drivers.items()}
    if graph == source.graph and resolved == source.sketch_drivers:
        return source
    return source.model_copy(
        update={
            "graph": graph,
            "sketch_drivers": resolved,
            "swerve": None,
            "swerve_candidate": None,
        }
    )


def prepare(source: Custom | Enclosure | Instrument, *, metadata=None):
    """Compile a trial with exactly the same normalization used for accepted revisions."""
    if metadata and metadata.get("parameter_bindings"):
        source = apply_parameter_bindings(source, ProjectIntent.model_validate(metadata))
    if isinstance(source, Instrument):
        plan = compile_model(source.graph())
        s = source.housing
        marks = plan["fingerprints"]
        marks["electronics.pcb"] = digest([s.port_x_mm, s.divider])
        marks["electronics.dc"] = digest(s.divider)
        marks["analysis.thermal"] = digest(
            [
                s.model_dump(),
                source.metrics()["surface_c"],
                source.site.channels,
                source.thermal_reserve_c,
            ]
        )
        marks["installation.interfaces"] = digest(
            [source.layout().candidate.parameters, source.stack]
        )
        marks["procurement"] = digest(
            [source.layout().hardware, source.sheet.record(), source.quantity]
        )
        return source, plan
    if isinstance(source, Custom) and source.sketch_drivers:
        source = source.model_copy(
            update={"graph": regenerate(source.graph, source.sketch_drivers)}
        )
    plan = compile_model(source.graph if isinstance(source, Custom) else model(source))
    if isinstance(source, Custom) and source.study_pose:
        plan["study_pose"] = source.study_pose
    if isinstance(source, Custom):
        if source.profile_rules:
            from .profiles import check_rules

            check_rules(plan["model"], source.profile_rules)
            rules = {k: v.model_dump() for k, v in source.profile_rules.items()}
            plan["profile_rules"] = rules
            plan["fingerprints"]["profile.rules"] = digest(rules)
        if controls := {
            name: rows
            for name, feature in plan["model"]["features"].items()
            if (rows := formed_dimensions(feature))
        }:
            plan["formed_dimensions"] = controls
        if source.swerve:
            from .swerve import replay
            from .swerve_stock import catalog

            task, trial = replay(source.swerve, plan["model"], source.swerve_candidate)
            plan["fingerprints"]["swerve.design"] = digest(
                [task.model_dump(), trial.parameters, catalog()]
            )
        if source.swerve_candidate and not source.swerve:
            raise ValueError("a swerve candidate requires its manufacturing brief")
        source = Custom(
            kind="custom.v1",
            graph=plan["model"],
            study_pose=source.study_pose,
            profile_rules=source.profile_rules,
            sketch_drivers=source.sketch_drivers,
            swerve=source.swerve,
            swerve_candidate=source.swerve_candidate,
        )
    else:
        marks = plan["fingerprints"]
        marks["electronics.pcb"] = digest([source.port_x_mm, source.divider])
        marks["electronics.dc"] = digest(source.divider)
        marks["analysis.thermal"] = digest(estimates(source))
    return source, plan


def proposed_record(request: Write, parent):
    """Compute the same record for preview and commit on the supplied parent."""
    current = parent["revision"] if parent else None
    if current != request.base:
        raise StaleHead(request.project, request.branch, request.base, current)
    intent = (
        request.metadata.model_dump()
        if request.metadata is not None
        else (parent.get("metadata") if parent else None)
    )
    if (
        parent
        and (previous := parent.get("metadata", {}).get("design_checks"))
        and not (intent or {}).get("design_checks")
    ):
        intent = {**(intent or {}), "design_checks": previous}
    if request.operations and intent and intent.get("parameter_bindings"):
        bound = {
            binding.target: binding.parameter
            for binding in ProjectIntent.model_validate(intent).parameter_bindings.values()
        }
        for operation in request.operations:
            if isinstance(operation, Dimension | FeatureDimension):
                target = (
                    operation.op,
                    operation.id,
                    operation.dimension,
                    getattr(operation, "section", None),
                )
                if parameter := bound.get(target):
                    raise ValueError(
                        f"BOUND_DIMENSION: {operation.id}.{operation.dimension} is driven by {parameter}"
                    )
    source, plan = prepare(edited(request, parent), metadata=intent)
    return compose_record(request.project, parent, source, plan, intent)


def compose_record(project, parent, source, plan, metadata):
    """Hash native content using the same record on edits, restores and clones."""
    before = parent["plan"]["fingerprints"].copy() if parent else {}
    after = plan["fingerprints"].copy()
    if parent and "metadata" in parent:
        before["project.metadata"] = digest(parent["metadata"])
    if metadata is not None:
        frames = plan["model"].get("frames", {})
        for name, interface in metadata["interfaces"].items():
            if interface["frame"] is not None and interface["frame"] not in frames:
                raise ValueError(f"UNKNOWN_INTERFACE_FRAME: {name} refers to {interface['frame']}")
        after["project.metadata"] = digest(metadata)
    record = {
        "project": project,
        "parent": parent["revision"] if parent else None,
        "source": source.model_dump(),
        "model_sha256": digest(plan["model"]),
        "plan": plan,
        "changed": sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)),
    }
    if metadata is not None:
        record["metadata"] = metadata
    return record


def planned_command(db, request: Command):
    parent = require_head(db, request.project, request.branch, request.base)
    if isinstance(request, Write):
        return proposed_record(request, parent)
    if isinstance(request, Restore):
        row = row_at(db, request.project, request.revision)
        if row is None:
            raise Missing("unknown revision to restore")
        original = checked(row)
        source, plan = prepare(
            Write(project=request.project, key=request.key, source=original["source"]).source,
            metadata=original.get("metadata"),
        )
        if digest(plan["model"]) != original["model_sha256"]:
            raise ValueError(
                "RESTORE_MODEL_CHANGED: the original native model cannot be reproduced"
            )
        return compose_record(request.project, parent, source, plan, original.get("metadata")) | {
            "restored_from": request.revision,
        }

    from .revision_merge import merge_records

    theirs = require_head(db, request.project, request.source_branch, request.source_head)
    return merge_records(db, request, parent, theirs)


def trial_record(request: Command):
    with ledger() as db:
        db.execute("BEGIN")
        return planned_command(db, request)


def write_record(db, record, key, request_sha):
    """Append immutable content, reusing its hash if another branch reached the same state."""
    revision = digest(record)
    existing = row_at(db, record["project"], revision)
    if existing is None:
        db.execute(
            """
            INSERT INTO revisions(project,revision,command_key,request_sha,record)
            VALUES(?,?,?,?,?)
            """,
            (record["project"], revision, key, request_sha, json.dumps(record, allow_nan=False)),
        )
    elif checked(existing) != record | {"revision": revision}:
        raise RuntimeError("revision address does not match its existing record")
    return record | {"revision": revision}


def commit(request: Command, *, reviewed_revision: str | None = None):
    """Update a branch using a CAS transaction. Geometry was checked before this transaction."""
    if not isinstance(request, Write) and reviewed_revision is None:
        raise Conflict("PREVIEW_REQUIRED: review an exact merge or restore first")
    request_sha = digest(request.model_dump())
    with ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        key = (request.project, request.key)
        prior = db.execute(
            """
            SELECT c.request_sha, r.project, r.record, r.revision FROM revision_commands c
            JOIN revisions r ON r.project=c.project AND r.revision=c.revision
            WHERE c.project=? AND c.command_key=?
            """,
            key,
        ).fetchone()
        if prior is None:
            prior = db.execute(
                "SELECT * FROM revisions WHERE project=? AND command_key=?", key
            ).fetchone()
        if prior is not None:
            if prior["request_sha"] != request_sha:
                raise Conflict("KEY_REUSED: choose a new key for a different request")
            if reviewed_revision is not None and prior["revision"] != reviewed_revision:
                raise Conflict("PREVIEW_CHANGED: the command was committed with a different model")
            return public(checked(prior))
        record = planned_command(db, request)
        if reviewed_revision is not None and digest(record) != reviewed_revision:
            raise Conflict("PREVIEW_CHANGED: regenerate the preview before committing")
        accepted = write_record(db, record, request.key, request_sha)
        db.execute(
            "INSERT INTO revision_commands VALUES(?,?,?,?)",
            (*key, request_sha, accepted["revision"]),
        )
        set_head(db, request.project, request.branch, accepted["revision"])
        return public(accepted)
