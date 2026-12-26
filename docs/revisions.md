# Design, edit and build through agents

Outpace 0.11 adds [a fitted base with belly pan, controls, wiring plans and bumpers](outfit.md). Outpace 0.10 added [a WCP X2 frame, machine drawings and detailed STEP](swerve.md). Outpace 0.9 added [plate bending, failure cases and optional support rails](service.md). Outpace 0.8 added [riveted panel design and inspection](splice.md). Outpace 0.7 added [joint motion](motion.md) and [stand stress and per-fastener analysis](strength.md). Outpace 0.6 added [generated plate topologies](topology.md) and simple polygon extrusion. Outpace 0.5 added [cross-material design comparisons, display stands and assembly films](stand.md). Outpace 0.4 introduced [installed systems and nested assemblies](installed.md). Outpace 0.3 added [functional synthesis and a reference equipment library](synthesis.md). Outpace 0.2 introduced a local revision service, a Rust compiler for constructive solid geometry, and an electromechanical enclosure generator. The original [carrier study](demo.md) remains available. This guide describes the running software. The [production design](architecture.md) covers future extensions.

[Portable native projects](portable-projects.md) cover metadata, history paging, revision comparisons, export and restore.

## Install

Use Python 3.11 or 3.12, uv, and a Rust toolchain supporting edition 2024. This release was tested with Rust 1.95 on Apple Silicon. From a checkout, run the following commands.

```sh
uv sync --locked --python 3.11
cargo build --locked --release
cargo test --locked --release
uv run --locked --all-extras python -m pytest -q
```

The service invokes the binary in `target/release`. Keep the default Cargo target directory. Optional tests use the FEA, motion and Metal extras, plus a system ngspice on PATH. Metal tests need an Apple GPU. Generation of the circuit deck works without ngspice. The earlier carrier API can run without compiling Rust.

## Full agent request cycle

Run this through Python or send equivalent objects to HTTP or MCP. The example uses an idempotency key for each mutation. Repeating it against the same local store reuses the revisions. Each build creates a fresh output bundle.

```python
from mccad.packages import Artifact, artifact, materialize
from mccad.revisions import Materialize, Read, Sweep, Write, commit, explore_enclosure, read

a = commit(Write(
    project="instrument",
    key="first",
    source={"kind": "enclosure.v1"},
))
b = commit(Write(
    project="instrument",
    key="shift-j1",
    base=a["revision"],
    operations=[{
        "op": "parameter.set",
        "id": "port_x_mm",
        "value": {"value": 32, "unit": "mm"},
    }],
))
assert read(Read(project="instrument", revision=a["revision"])) == a
print(b["changed"])
grid = explore_enclosure(Sweep(project="instrument", revision=b["revision"]))
print(grid["feasible"], grid["selected"])

# Explicitly choose the lightest passing member of this grid.
if grid["selected"] is None:
    raise ValueError("no feasible design under these assumptions")
c = commit(Write(
    project="instrument",
    key="apply-grid-choice",
    base=b["revision"],
    operations=[
        {"op": "parameter.set", "id": name, "value": {"value": value, "unit": "mm"}}
        for name, value in grid["selected"]["dimensions"].items()
    ],
))
result = materialize(Materialize(project="instrument", revision=c["revision"]))
print(result["warnings"], result["mass_g"], result["surface_c"])
chunk = artifact(Artifact(handle=result["handle"], name="assembly.step"))
print(chunk["size"], chunk["sha256"])
```

`surface_c` is an illustrative thermal estimate. The [enclosure experiment](enclosure.md) shows why a small nominal margin needs additional tests.

## HTTP and MCP contracts

For loopback HTTP set a fresh `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http` on the host. Use `Authorization: Bearer <token>` with every request to `http://127.0.0.1:8765`. See the [OpenAPI contract](openapi.json). For stdio MCP run `uv run --locked python -m mccad.mcp` from the checkout. An [example client configuration](demo.md) also enables the earlier carrier FEA tool.

| HTTP | MCP tool | Python call | Result |
|---|---|---|---|
| GET `/v2/catalog` | `equipment_catalog` | `parts_catalog()` | Reference footprints, stock and supplier links |
| POST `/v2/synthesize` | `design_synthesize` | `synthesize(Synthesize(...))` | Search results, decision, optional signed bundle |
| POST `/v2/inspect` | `design_inspect` | `inspect(Inspect(...))` | Check readings and uncertainty against a signed panel inspection plan |
| POST `/v2/motion` | `design_motion` | `analyze(Travel(...))` | Sweep a saved revision, return diagnostic poses, clearance evidence and ideal dynamics |
| GET `/v2/model` | `design_schema` | `model_schema()` | Machine-readable graph schema |
| POST `/v2/sketch/solve` | `sketch_solve` | `solve(SketchSolve(...))` | Dimensioned rectangle, circle or [line-and-arc path](constrained-sketch.md), free coordinates or constraints in conflict |
| POST `/v2/changes/preview` | `change_preview` | `preview(Write(...))` | Checked STEP, GLB, issues and signed preview |
| POST `/v2/changes/commit` | `change_commit` | `accept(Accept(...))` | Commit the signed clash-free option to the stated project |
| POST `/v2/revisions` | `revision_write` | `commit(Write(...))` | New revision or original response to an identical retry |
| POST `/v2/read` | `revision_read` | `read(Read(...))` | Pinned revision, or head if omitted |
| POST `/v2/sweep` | `enclosure_sweep` | `explore_enclosure(Sweep(...))` | Enclosure tradeoffs, counts, input revision and selection |
| POST `/v2/build` | `revision_build` | `materialize(Materialize(...))` | STEP read-back, mass, warnings, digests and signed handle |
| POST `/v2/artifact` | `artifact_read` | `artifact(Artifact(...))` | Base64 chunk, total bytes, next offset and SHA-256 |

For the mechanism and plate examples add `--extra motion --extra fea` to `uv run` before the Python command.

HTTP POST bodies are bare request objects. MCP tools wrap them in `request`. For example, call `revision_write` with the following arguments.

```json
{"request":{"project":"instrument","key":"first","source":{"kind":"enclosure.v1"}}}
```

`design_schema` takes no arguments. An enclosure write can replace the full source with the expected base, change a length with `parameter.set`, or change the resistor pair with `{"op":"divider.set","value":"pair-1k"}`. For a custom solid use `feature.replace` with the ID and the complete new feature. Replacing a source can add or remove features and occurrences. The `changed` list includes all affected dependency fingerprints. The current worker rebuilds the entire assembly each time. No stale analysis is reused.

**Concurrent edits.** Each named project has a linear sequence of immutable records in `$MCCAD_OUT/v2/designs.sqlite`. The default root is `out`. A creation has no base. Later writes compare against the current revision under a SQLite write transaction. Reusing a key for different payloads or editing a stale base yields HTTP 409. Replaying an identical request returns the original record, even after the head advances. Read the head and rebase intentionally. To fork, start another project with a retrieved source. The ledger stores the normalized source and compiled plan at every revision.

**Artifacts.** Builds write into a temporary directory and publish on success at `$MCCAD_OUT/v2/<run>`. Use the returned handle to request chunks from offset zero, follow `next_offset` until null, decode each chunk separately, concatenate and compare the full digest with the manifest. The maximum chunk is 65,536 bytes. The signature covers the run and manifest digest. It uses a key kept in the local ledger. Missing or changed manifests and unknown handles are rejected. A changed artifact fails its hash check. Keep handles private. The public fixtures contain no live handles.

**Boundaries.** This is one trusted local workspace. The HTTP token authenticates the service. Stdio clients inherit local filesystem trust. Every authorized client can read projects in the same workspace. There is no per-user authorization, expiry policy, production sandbox or Internet-facing deployment. Changing the output root separates histories and signing keys. Keep the ledger private. Do not point the service at untrusted local files. The JSON request limit is 64 KiB on HTTP. The compiler bridge caps serialized models at 256 KiB. Each native worker has a timeout. Large globs, arbitrary shell commands and caller-provided file paths are outside the API.

## Build an independent part

The [reviewed optical fixture](first-part.md) walks through a dimensioned sketch, exact overlap, alternative placements and signed acceptance through HTTP or MCP.

The [two-block fixture](../examples/block.json) is independent of the enclosure. It drills a 6 mm hole in one part definition and instantiates the block twice. This example changes the hole diameter to 8 mm in both occurrences.

```python
import json
from pathlib import Path
from mccad.revisions import Materialize, Write, commit
from mccad.packages import materialize

first = commit(Write(project="blocks", key="v1",
                     source=json.loads(Path("examples/block.json").read_text())))
second = commit(Write(
    project="blocks", base=first["revision"], key="bigger-hole",
    operations=[{"op":"feature.replace", "id":"drill",
                 "value":{"op":"cylinder", "origin":[10,10,-1], "height":7, "radius":4}}],
))
print(materialize(Materialize(project="blocks", revision=second["revision"])))
```

The [Rust model](../crates/model/src/lib.rs) defines the [graph schema](../contracts/model.json). Each graph has one unit, `mm`, `um` or `in`. The compiler normalizes to a 1 µm grid in mm, rejects off-grid or out-of-range values, verifies references, detects cycles, orders features and fingerprints their dependency closures. A custom source is read back in mm. Subsequent feature replacements use mm. Density is always kg/m³. IDs start with a lowercase letter and allow lowercase ASCII, digits and underscore, up to 48 characters.

| Node | Semantics |
|---|---|
| `box` | Minimum corner and three positive lengths |
| `cylinder` | Bottom center, positive radius and height along +Z |
| `cylinder_y` | Start center, positive radius and height along +Y. Use for side drilling. |
| `extrude` | Supply `profile` as 3–256 XY vertices in order, bottom `z` and positive `height`. The loop closes automatically. Use simple loops without repeated or consecutive collinear vertices. Use separate cutters for holes and internal windows. |
| `regular_prism` | A regular polygon with 3–64 sides. Provide `sides`, `across_flats`, `origin` and `height`. The first face has outward normal +X. |
| `cut` | Subtract tool from stock. Empty cuts fail at build time. |
| `fuse` | Unite two features. Every evaluated feature must produce one valid solid. |
| Part | Body feature plus uniform density |
| Frame | Origin, optional rotation and optional parent frame |
| Occurrence | Part ID, origin, optional rotation and optional containing frame |

A graph can contain 512 features, 64 parts, 32 frames and 256 occurrences. A named `frames` entry has `origin`, optional `parent` and optional `rotation`. Each occurrence can reference a frame via `frame`. The row-major rotation acts on column vectors before translation. It must be right-handed and orthonormal. The identity and world parent are defaults. The ledger fingerprints the complete parent chain. An edit to a parent changes attached occurrence fingerprints while preserving independent part fingerprints.

For example, `{"origin":[10,20,0],"rotation":[[0,-1,0],[1,0,0],[0,0,1]]}` maps the local point (2, 0, 0) to (10, 22, 0). Local translations use the length grid. Arbitrarily rotated world positions retain floating-point precision. The [composer](../mccad/assembly.py) installs a normalized component graph as repeated frame instances. The kernel exports each named group in its own coordinates and the top-level assembly in world coordinates.

The compiler rejects unreachable nodes and unused parts. A commit validates the graph, while a build exercises the actual kernel. The OCCT worker calculates per-occurrence and aggregate mass, weight, center and inertia, checks for positive-volume intersections, then reopens STEP and compares solid counts, volumes, centers, exact bounds and inertia. An interfering assembly returns `SOLID_INTERFERENCE` and named pairs in `properties.json` so the agent can repair it. Touching surfaces are allowed. These checks leave fit tolerances, contact strength, assembly dynamics and independent CAD interoperability open.

**Migration.** `mccad.carrier.carrier_model(Part(**row["part"]), study.span_mm)` converts a selected carrier row to a graph for use as `{"kind":"custom.v1","graph":...}`. This moves the structural solid only. The legacy board load and analysis remain in the original case. The four carrier families share the new OCCT evaluator, with regression checks against area, center and second moment. Use dimensions that satisfy the graph grid, including half-widths.

**Regenerating contracts.** After changing the Rust types, build the binary and run `target/release/mccad-model --schema > contracts/model.json` followed by `uv run --locked python -m mccad.contract > docs/openapi.json`. The test suite checks both files against their generators.
