# From a functional requirement to CAD

An agent can now ask Outpace to carry a load, house a reference circuit, or mount a set of devices. The agent supplies measurable requirements. Outpace searches, builds candidate geometry, checks the exported files and publishes the highest-ranked passing trial. A [fourth problem](installed.md) combines the enclosure, mounting plate and hardware into a complete installed instrument model. A [display riser](stand.md) compares different geometries and materials against a common fit target. The [load-transfer solver](topology.md) generates its own plate profiles from boundary conditions. The [service cover](motion.md) chooses a pivot and a travel direction. The [panel solver](splice.md) picks a rivet and hole pattern for overlapping sheets. All eight use the same Python function, authenticated HTTP route, MCP tool and revision ledger.

The system currently solves bounded engineering problems. A language agent still needs to turn a request such as “build a robot” into requirements and choose supported operations. There is no general mechanism planner or physical qualification yet.

Two solvers can also [consider the loss of a connection and redesign the assembly](service.md). A top-level `service` block adds finite-element load checks to installed instruments or equipment plates. In that mode the verification order samples each sheet and support pattern before spending a second round on similar designs. The recorded order makes this budget choice explicit.

## What the examples demonstrate

| Brief | Passed the fast screen | Selected result | Files |
|---|---:|---|---|
| [Fitted X2 base](../examples/outfit/drive.json) | 1 of 3 | Removable pan, braces, battery retention, controls and bumpers. Includes a proposed connection schedule. | [Fit and fabrication](outfit.md) |
| [WCP X2 drive base](../examples/swerve/drive.json) | 1 of 3 | 27 in frame, 20 in steering centers, 40 mounting screws | [Make and buy](swerve.md) |
| [Instrument with support rails](../examples/service/robot.json) | 2,016 of 60,480 | A lost frame connection exceeds the motion limits. Adding two bolts brings the model within limits. | [Assembly](../examples/service/results/robot.zip) · [Faults](service.md) |
| [Riveted robot panel](../examples/splice/robot.json) | 14 of 14,240 | Four rivets, 44 mm overlap. The 40 mm option missed the shear target when one rivet was lost. | [STEP and inspection package](../examples/splice/results/robot.zip) · [Comparison](splice.md) |
| [Service cover](../examples/access/lab.json) | 6 of 16 | A rack blocks a candidate at 45°. The opposite direction clears. | [CAD, purchase list and motion model](../examples/access/results/lab.zip) |
| [Load transfer](../examples/topology/robot.json) | 11 of 20 | A tighter motion limit forced a new profile. Load cases use the exported plate. | [Selected CAD](../examples/topology/results/precision.zip) · [Both applications](topology.md) |
| [Display riser](../examples/stand/studio.json) | 972 of 10,944 | Three stand geometries, three woods, 170 mm selected rise, 15.64 mm remaining gap. | [Three CAD packages](../examples/stand/display-stand.zip) · [Analysis](stand.md) |
| [FRC control plate](../examples/synthesis/robot.json) | 2 of 32 | Two REV hub patterns. 271.1 × 230.7 mm, 224.24 g. Five plates fit on two sheets. | [CAD and evidence](../examples/synthesis/results/robot.zip) · [Purchase list](../examples/synthesis/results/robot-buy.csv) |
| [Lab pump, sensor and logger](../examples/synthesis/lab.json) | 26 of 192 | Three custom interfaces, two drill sizes, 260 × 106 mm, 234.69 g. Twelve from one sheet. | [CAD and evidence](../examples/synthesis/results/lab.zip) · [Purchase list](../examples/synthesis/results/lab-buy.csv) |
| [Two computers](../examples/synthesis/compute.json) | 6 of 64 | Two copies of one board in a rotated layout. 184 × 129 mm, 84.93 g. | [CAD and evidence](../examples/synthesis/results/compute.zip) · [Purchase list](../examples/synthesis/results/compute-buy.csv) |
| [Cantilever support](../examples/synthesis/support.json) | 10 of 416 | Two light options failed 3D simulation. A 39.69 g box section passed. | [CAD, case and solves](../examples/synthesis/results/support.zip) |
| [Reference electronics](../examples/synthesis/housing.json) | 4 of 5,040 | 14 solids, 53.63 g, 48.81 °C estimated mean surface and 1.612 V nominal output. | [CAD, PCB and SPICE](../examples/synthesis/results/housing.zip) |
| [Same electronics, tighter height](../examples/synthesis/housing-tight.json) | 0 of 5,040 | The 34 mm envelope rules out every screened option. No project mutation. | [Diagnostic](../examples/synthesis/results/no-match.json) |

[Machine-readable results and archive hashes](../examples/synthesis/results/results.json) · [Replay client](../examples/synthesis_runs.py) · [Integration tests](../tests/test_synthesis.py)

### The same generator in two settings

![REV control plate showing two rotated mounting patterns](../examples/synthesis/results/robot-layout.svg)

![Lab plate showing three user-defined mounting patterns](../examples/synthesis/results/lab-layout.svg)

Both briefs use `mount_equipment.v1`. Removing a competition-specific supplier from the catalog leaves the solver and the lab example intact. The robot example derives the REV footprints from SKU references. The lab example gives mounting coordinates directly. The [two-computer layout](../examples/synthesis/results/compute-layout.svg) exercises reuse of the same SKU twice.

## Call it

[Install Outpace](revisions.md#install). For a plate, Python and the release Rust binary suffice with the locked base dependencies. Structural verification also requires the `fea` extra. The reference board requires ngspice on PATH. The dry run avoids all native builds.

```sh
uv sync --locked --python 3.11
cargo build --release --locked
uv run --locked python - <<'PY'
from pathlib import Path
from mccad.synthesis import Synthesize, synthesize

brief = Synthesize.model_validate_json(Path("examples/synthesis/robot.json").read_bytes())
result = synthesize(brief)
print(result["outcome"], result["screen"]["screen_passed"])
if result["bundle"]:
    b = result["bundle"]
    print(b["revision"], b["mass_g"], sorted(b["sha256"]))
    print("out/v2/" + b["run"])
PY
```

Use `equipment_catalog` or `GET /v2/catalog` for the offline reference library. Send the brief JSON directly to `POST /v2/synthesize` or wrap it in `{"request": ...}` for the MCP tool `design_synthesize`. See [transport setup](revisions.md#http-and-mcp-contracts) and [request schemas](openapi.json). A minimal MCP request follows.

```json
{
  "request": {
    "project": "sbc-platform",
    "requirement": {
      "kind": "mount_equipment.v1",
      "devices": [{"id": "host", "sku": "4296", "supply": "on_hand"}],
      "max_width_mm": 150,
      "max_depth_mm": 120,
      "max_mass_g": 90,
      "material": "clear_pc",
      "min_thickness_mm": 2.9,
      "max_stock_usd_cents": 4000
    }
  }
}
```

- Set `screen_only` to true to preview the five highest-ranked options. No project or artifact is created.
- Set `max_attempts` to 1–12, default 6. Set `parallel_trials` to 1–3, default 1. Each batch uses separate temporary directories and native worker processes. Concurrent FEA needs additional memory. A complete batch finishes before selection, which follows score order with deterministic ties. A failed worker aborts the request. A failed engineering limit rejects that candidate.
- Outcomes are `selected`, `screen_only`, `no_screen_match`, `budget_exhausted` and `all_trials_rejected`. Even an exhaustive rejection applies only to this bounded search and its screening assumptions. Rejection counts overlap. A diagnostic with the fewest violated limits can help identify a conflict. Outpace never changes a hard requirement to force a result.
- For `selected`, pass `bundle.handle` and a name from `bundle.sha256` to `artifact_read`. Follow `next_offset` and verify the combined bytes. The manifest covers the normalized brief, screen summary, checks, geometry, source and worker provenance. Rejected geometry is temporary. The decision retains its assembly hash, measurements and reasons.
- Use `bundle.revision` as `base` for a changed request on the same project. Identical retries rebuild and reuse the original revision. A conflicting change fails the ledger check. A normal `revision_build` regenerates the geometry and applicable board outputs. Rerun the original synthesis brief for the search, purchasing and domain checks. A manual edit requires new evidence.

To rebuild the five archives plus the negative control, install ngspice, compile the Rust engine and run `uv run --locked --extra fea python -m examples.synthesis_runs`. The client writes to `out/synthesis-examples`. Local access handles stay private. Replay compares dimensions, selection and checks because timestamps, run IDs and some solver outputs can vary.

## What gets checked

### Mounting hardware on flat stock

Each device has a local XY envelope containing its service clearance. Up to four devices can each have two to eight mounting points. The search enumerates order, permitted 90° turns and row breaks. It computes a rectangular outline with a 12 mm border and four frame holes 6 mm from the edges for assumed 4 mm shanks. The receiving frame must accept the generated pattern. Fixed pre-existing frame holes are an open extension.

Hole sizes come from a discrete drill set. Required diameter includes twice the sum of the radial error allowance and 0.1 mm fit clearance. The web calculation subtracts an allowance on both facing boundaries. The independent [inspection worker](../mccad/plate_check.py) checks the emitted STEP part, DXF outline, millimetre units, hole positions, through depths, clearance and transformed device pattern. It recomputes separation, verifies that the proposed rows fit the sheet, and checks the order quantity. The term independent here refers to the check code. STEP import and generation both use OCCT.

The ranking minimizes batch stock cost, then plate mass, then rectangular area. The planner tests both uniform cutting orientations with 3 mm kerf, 5 mm trim per edge and 7 mm total reserve per sheet axis. This is a conservative rectangular layout with no mixed-orientation nesting. Nominal dimensions are rounded to a micrometre. A 0.118 inch model is 2.997 mm and fails a strict 3 mm minimum. Density assumptions are 1,200 and 2,700 kg/m³ for polycarbonate and aluminum.

- `part-plate.step`, `assembly.step` and `plate.dxf` contain **the plate alone**. `layout.svg` shows allocated envelopes. `drill.csv` uses the lower-left datum in the top view. `layout.json` stores placements and the cut plan. `inspection.json` records measured errors.
- `bom.csv` records modeled occurrences. `buy.csv` aggregates the required sheets and devices marked `buy` across the batch. `on_hand` and custom interfaces require externally supplied hardware. The purchase cap applies to listed lines only. Cost excludes machining, missing items, freight and taxes. There is no automated ordering.
- Mounting screws, spacers, mating-frame strength, real connector and cable routing, drilled tolerances, insulation, loads, accessibility and component revisions still need engineering review. Plate mass excludes equipment. The agent must stop when a request requires those guarantees.

### Supplier and drawing sources

The [small catalog](../mccad/stock.py) records public reference observations on 2026-12-12. Prices and availability need rechecking before purchasing. No supplier models, account credentials or live quotes are distributed.

| Source | How Outpace uses it |
|---|---|
| [AndyMark clear polycarbonate](https://andymark.com/products/24-in-x-24-in-polycarbonate-sheets) and [aluminum stock](https://andymark.com/products/47-in-x-24-in-aluminum-sheets) | Four thickness variants. The catalog includes exact variant links and integer USD cents. |
| [REV Power Distribution Hub](https://www.revrobotics.com/rev-11-1850/) and [drawing](https://www.revrobotics.com/content/docs/REV-11-1850-DR.pdf) | 101.6 × 215.9 mm pitch. Origin uses the left and top hole offsets in the 227.1 mm overall envelope. Check the installed revision. |
| [REV Pneumatic Hub](https://www.revrobotics.com/rev-11-1852/) and [drawing](https://www.revrobotics.com/content/docs/REV-11-1852-DR.pdf) | 38.1 × 101.6 mm pitch. Both hub patterns assume 4 mm shanks. |
| [Raspberry Pi 4 drawing](https://datasheets.raspberrypi.com/rpi4/raspberry-pi-4-mechanical-drawing.pdf) and [Adafruit 4296](https://www.adafruit.com/product/4296) | 58 × 49 mm pitch and 2.5 mm assumed shanks. PCB rectangle plus service allowance, without a detailed connector model. |

The drawings establish nominal hole locations. The assumed shank sizes and 10 mm default margin are illustrative design choices. The [REV radio module drawing](https://www.revrobotics.com/content/docs/REV-11-1856-DR.pdf) has two evident positions and a four-hole callout. It is excluded pending clarification.

### Stand and transfer-plate checks

The [strength study](strength.md) demonstrates extra load cases, shear, nominal bearing pressure, fastener group reactions, assumed slip limits and one missing anchor at a time. Strength limits must come from the brief. The [motion API](motion.md) also analyzes existing revisions independently of synthesis.

### Structural support

The [support solver](../mccad/support.py) uses 416 combinations of section, gauge, width, depth and synthetic material. The input end force includes any payload inertia. The specified acceleration separately loads the beam. A nominal bending calculation screens yield ratio and tip displacement. A passing trial must also stay under the tip limit on **both** 6 mm and 4 mm tetrahedral meshes and show at most 2% relative displacement change. [Replay](../mccad/fea.py) uses the STEP digest, geometry, load case, full end traction and ideal full-face clamp. It checks reaction balance. Mesh agreement supplies a numerical consistency check, with no guarantee of physical accuracy.

| Mass | Fast deflection | Finer 3D solve | Decision at 0.075 mm |
|---:|---:|---:|---|
| 30.240 g | 0.07373 mm | 0.07973 mm | Reject |
| 35.154 g | 0.07369 mm | 0.07581 mm | Reject |
| 39.690 g | 0.06399 mm | 0.06659 mm | Select |

The accepted section measures 26 × 12 mm with 1.5 mm walls over 140 mm. Manufacturing process, real stock shapes, corner radii, joints, buckling and fatigue remain open. The model represents a uniform beam under an assumed load.

### Enclosure and circuit

The [housing solver](../mccad/housing.py) chooses width, depth, height, wall thickness and a resistor pair. Checks include external clearances with protruding J1 and screw heads, ballpark dissipation at a specified minimum convection coefficient, independent volume and mass checks, assembly interference, vertical board insertion and nominal ngspice DC verification. The thermal circuit reproduces the same uniform temperature model. It cannot validate the convection assumption or predict hot spots. The [reference board](enclosure.md) still needs real components, layout review and thermal measurements.

## How this grows past FRC

The [shared solver](../mccad/synthesis.py) owns search bounds, scoring, parallelism, evidence and publication. Domain code implements [three operations](../mccad/requirements.py) to enumerate candidates, compile a candidate to the common geometry model and verify the resulting files. Register a new typed requirement in `Synthesize`, regenerate `docs/openapi.json` and add one positive and one impossible test through the same transport. The service accepts data only. Do not execute code supplied by a caller.

The [installed examples](installed.md) show how composition works. One housing definition drives the electrical interface and the supporting panel. A single transformed assembly can contain repeated devices and their fastener stacks. A revised thermal limit moves the corresponding mounting holes. Load transfer, cable routing and moving joints remain open.

A full robot adds motion, drivetrains, power, controls, season-specific rules and scoring. Those belong in independently versioned extensions. The shared engine still needs joint constraints and mechanism solvers, certified parts and mated hardware, load transfer, collision through motion, electrical and thermal limits, manufacturing checks and measured prototype evidence. A competition rule check applies only when a brief requests that ruleset.
