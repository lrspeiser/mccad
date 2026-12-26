# Designing an installed instrument

An agent supplies duty, room on a frame, cable direction, minimum panel thickness, total mass and a purchasing ceiling. Outpace selects the enclosure, circuit divider, sheet and screw length together. It produces an assembly and the files for individual parts. A robot and a lab machine use the same implementation.

![Two installed modules and one exploded module from the reimported STEP](../examples/installed/results/lab-assembly.svg)

| Input | Assembly | Fabrication | Purchasing |
|---|---|---|---|
| [Robot, front cable](../examples/installed/robot.json) | [31-solid package](../examples/installed/results/robot.zip) · [View](../examples/installed/results/robot-assembly.svg) | [Parts to make](../examples/installed/results/robot-make.csv) · [Holes](../examples/installed/results/robot-drill.csv) | [Stock and attachment hardware](../examples/installed/results/robot-buy.csv) |
| [Lab machine, two right-side cables](../examples/installed/lab.json) | [61-solid package](../examples/installed/results/lab.zip) · [View](../examples/installed/results/lab-assembly.svg) | [Parts to make](../examples/installed/results/lab-make.csv) · [Holes](../examples/installed/results/lab-drill.csv) | [Stock and attachment hardware](../examples/installed/results/lab-buy.csv) |

These are exploratory designs. The examples use assumed frame patterns and an illustrative board. The robot case has no team-specific geometry or competition rule certification. A buildable production release still needs actual mating components, load qualification, electronics review, fabrication process checks and physical measurements.

## Load cases and attachment to the frame

The examples above assume an existing support. When the host accepts new strips, add `requirement.rail_options` and the optional top-level `service` to explore different through-bolt counts, in-plane and out-of-plane loads and the loss of individual joints. The [robot redesign](service.md) includes machined strips, frame fasteners and independent checks on two meshes. Its frame structure beyond the strips remains external. The assembly overview uses a polygonal hidden-line projection from reimported STEP solids.

## Agent operation

Use the [installation and transport guide](revisions.md). Build the Rust engine and have ngspice available on PATH. The ordinary synthesis API takes `kind = "install_instruments.v1"`. `POST /v2/synthesize` takes the bare JSON file. The MCP tool `design_synthesize` takes the same object inside `request`. `equipment_catalog` returns the reference supplier records. The caller can set `screen_only` to preview without CAD builds or project writes.

```sh
cargo build --locked --release
uv run --locked python - <<'PY'
from pathlib import Path
from mccad.synthesis import Synthesize, synthesize

job = Synthesize.model_validate_json(Path("examples/installed/lab.json").read_bytes())
decision = synthesize(job)
print(decision["outcome"], decision["screen"]["screen_passed"])
if decision["bundle"]:
    bundle = decision["bundle"]
    print(bundle["revision"], bundle["installation"], bundle["mass_g"])
    print("out/v2/" + bundle["run"])
PY
```

To regenerate both examples and the controls, run `uv run --locked python -m examples.installed_runs`. The [client](../examples/installed_runs.py) uses a disposable store, exports packages under `out/installed-examples` and checks how the second revision changes each plate. Published ZIPs contain the original decision and manifest without private access handles. Run IDs and timestamped STEP output can change on replay.

### What to specify

- `site` defines two frame-hole pitches in mm, allowable space above and below the plate, one or two identical channels, a cable exit side and lateral offset. The four receiving holes must be arranged on an axis-aligned rectangle. The plate extends 6 mm past their centres on each edge. The robot uses a 148 × 84 mm pattern. The lab machine uses 96 × 300 mm.
- A channel means a separate copy of the board and housing with the same duty. Channels occupy equal lanes along the chosen edge. Front is −Y, right is +X, rear is +Y, left is −X. The offset measures from the lane centre along global +X for front/rear or +Y for left/right. J1, copper pads and housing cutout move together. An offset outside ±17 mm is unsupported.
- `circuit` contains ambient temperature, additional heat **per channel**, minimum external convection coefficient, a surface-temperature limit and the acceptable nominal sense voltage range. `thermal_reserve_c` lowers the allowed prediction by a caller-selected margin. The instrument model excludes the bottom face from the exposed cooling area. It ignores conduction into the plate and heat exchange between channels.
- `max_mass_g` covers one installed panel, including each enclosure, the reference electronics and the mounting joints. `quantity` is the number of panels in the batch. `max_listed_usd_cents` covers whole sheets and packs of panel-to-housing hardware only. It excludes the items in `open-items.json`, manufacturing, freight and taxes.
- `min_panel_mm` is a nominal material constraint. `stack_allowance_mm` is the total axial uncertainty assumed in each direction, default 0.35 mm. It needs to cover real accumulated manufacturing variation. It is not a supplier tolerance.

## Coupled design experiment

The same briefs were run first without a planning margin and then with a 2 °C margin against a 50 °C ceiling. Both trials used 35 °C ambient and 7.5 W/(m²·K) minimum convection. The board heat assumptions were 1.4 W for the robot and 1.7 W per lab channel, plus divider losses.

| System | Margin | Passing options | Tray width × depth × height | Installed mass | Predicted surface |
|---|---:|---:|---|---:|---:|
| Robot | 0 °C | 600 | 84 × 52 × 28 mm | 115.09 g | 49.91 °C |
| Robot | 2 °C | 288 | 84 × 54 × 34 mm | 119.41 g | 47.91 °C |
| Lab | 0 °C | 308 | 92 × 52 × 34 mm | 709.45 g | 49.97 °C |
| Lab | 2 °C | 84 | 96 × 64 × 34 mm | 723.98 g | 47.84 °C |

Each row screens 5,040 enclosure and divider combinations against two sheet options. The solver derives mounting hardware for each sheet before ranking the system by installed mass, listed cost and estimated temperature. A candidate must satisfy the screen, solid checks, plate inspection and nominal ngspice check. The thermal circuit and fast model share the same heat-balance assumption. Agreement verifies implementation consistency only.

The larger housings move the flange holes. The four frame holes stay fixed. Screws and sheet counts remain unchanged when only the cooling margin changes. Constraining underside clearance to 2 mm then rejects every combination without advancing history. The [comparison](../examples/installed/results/comparison.json) contains hole centres, revision changes, rejected counts and archive hashes.

## How the pieces connect

1. [Circuit duty and enclosure search](../mccad/housing.py) generate the same board, housing and thermal choices used by the standalone enclosure solver. Mounting adds four 14 mm square feet with 4.5 mm bores. The layout reserves a 12 mm border per lane.
2. [The instrument source](../mccad/instrument.py) publishes the equipment footprint to the [plate solver](../mccad/mounting.py). One pose carries the tray, board, connector and joints into each lane. Repeated units reuse part definitions.
3. [The assembly composer](../mccad/assembly.py) inserts arbitrary normalized subgraphs under named frames. [Rust](../crates/model/src/lib.rs) resolves their local transforms and transitive dependencies. [The CAD worker](../mccad/solids.py) writes a nested STEP tree with local poses, plus a STEP file for each group in its own coordinates. Separately computed world poses drive mass, inertia, collision and placement checks.
4. Reopening `assembly.step` must recover each solid with consistent volume, centre, bounds and inertia. [The installation checker](../mccad/installed_check.py) measures the actual imported holes and hardware planes, verifies the J1 location, tests PCB insertion, and probes a 16 × 10 mm straight plug approach plus 11 mm diameter driver and socket access before framing. [The plate checker](../mccad/plate_check.py) independently checks the plate STEP and DXF against the prescribed footprint. Both STEP readers use Open CASCADE.
5. [The revision service](../mccad/revisions.py) records the selected `instrument.v1`. A supported dimensional edit recalculates the feet, plate, hardware poses and dependent fingerprints. To change a frame, cable offset or duty, submit the revised functional brief with the accepted `base`. Ordinary revision builds reproduce the installation package. Pass `verify_spice: true` to repeat the nominal simulation. Rerun synthesis to reassess every original requirement and rank alternatives.

### Files and checks

| Files | Meaning |
|---|---|
| `assembly.step`, `group-*.step`, `part-*.step`, `part-*.stl` | Installed solids, nested modules and joints, reusable part geometry |
| `assembly.svg`, `layout.svg`, `reference.svg` | Hidden-line views from reimported STEP, mounting envelopes, reference board and housing diagram. Exploded offsets illustrate assembly. |
| `plate.dxf`, `drill.csv`, `pcb.dxf`, `lid.dxf` | Plate profile and holes, PCB and lid face profiles. The lid includes a 3D tab. Use STEP for its full geometry. |
| `board.kicad_pcb`, `electrical.json`, `divider.cir`, `spice.json` | Shared design and nominal simulation for each identical board. No inter-board wiring or board release checks. |
| `bom.csv`, `make.csv`, `buy.csv`, `open-items.json` | Placed occurrences and world poses, batch fabrication quantities, supplier packs and unpriced work |
| `installation.json`, `inspection.json`, `properties.json`, `screen.json` | Frame interface, joint measurements and access checks, plate readback, mass, inertia, thermal assumptions |
| `brief.json`, `decision.json`, `source.json`, `plan.json`, `manifest.json` | Synthesis request and decision, editable design, compiled dependency graph and file digests |

## Attachment hardware and supplier evidence

The [catalog and stack model](../mccad/joints.py) record prices observed on 2026-12-12, nominal vendor masses, source URLs and hashes of the uncompressed STEP files inspected for dimensions. The models in these packages are generated approximations. Threads use contacting cylinders and an effective density reproduces the listed weight. Confirm current stock, pack quantity, hardware revision and tolerances.

- [goBILDA screws](https://www.gobilda.com/m4-socket-head-screws) are M4 × 0.7 mm. The planner evaluates [10](https://www.gobilda.com/m4-x-0-7mm-zinc-plated-socket-head-screw-10mm-length/), [12](https://www.gobilda.com/m4-x-0-7mm-zinc-plated-socket-head-screw-12mm-length/), [14](https://www.gobilda.com/m4-x-0-7mm-zinc-plated-socket-head-screw-14mm-length/) and [16 mm](https://www.gobilda.com/m4-x-0-7mm-zinc-plated-socket-head-screw-16mm-length/) alternatives. Each modeled head is 7 mm across and 4 mm high.
- Each joint includes two [8 mm outside diameter washers](https://www.gobilda.com/2801-series-zinc-plated-steel-washer-4mm-id-x-8mm-od/) modeled at 1 mm each and a [7 mm across-flats nut](https://www.gobilda.com/2811-series-zinc-plated-steel-hex-nut-m4-x-0-7mm-7mm-hex-25-pack/) modeled at 2.75 mm high. The solver selects the shortest listed screw leaving at least one pitch past the nut after the assumed tolerance allowance. This geometric criterion does not establish joint strength.
- The robot uses 12 mm screws through a 2.997 mm modeled [polycarbonate sheet](https://andymark.com/products/24-in-x-24-in-polycarbonate-sheets). The lab fixture uses 16 mm screws and a 6.35 mm [aluminum plate](https://andymark.com/products/47-in-x-24-in-aluminum-sheets). Four dual-channel panels need 32 screws, 64 washers and 32 nuts, rounded to two, three and two packs of 25 respectively. The examples use only the listed 25-packs and uniform rectangular sheet layouts.

## Remaining physical work

These checks do not qualify frame attachment, vibration loosening, thread load, polymer creep, fatigue, wiring, cooling or board operation in service. The internal screw and connector models remain proxies. The [regression suite](../tests/test_installation.py) exercises moved bolts, unseated nuts, a blocked plug path, invalid rotations and infeasible requirements. The next evidence needed is a measured prototype with a real board, connectors and mating frame, followed by the appropriate structural and electrical tests.
