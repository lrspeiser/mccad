# McCAD

**Headless electromechanical CAD for agents.** Send a design brief through an API or MCP. Explore competing mechanical structures and circuits, compare their tradeoffs, then build CAD files and simulation evidence for a selected design. McCAD has no interactive editor.

**McCAD 0.2** is a local prototype with versioned projects, editable solid geometry, two electromechanical studies and signed file retrieval. A Rust compiler validates the model and resolves dependencies. Python workers build solids with Open CASCADE, produce circuit files and run engineering checks.

## Start here

| Question | Guide |
|---|---|
| How can an agent create, edit and retrieve a design? | [Installation and revision API](docs/revisions.md) · [Model schema](contracts/model.json) · [Custom part example](examples/block.json) |
| What happened in the enclosure study? | [Geometry, connector edit, cooling assumptions and results](docs/enclosure.md) |
| What should we build from scratch? | [Architecture, design model, agent contracts and file support](docs/architecture.md) |
| Which codebases should we reuse? | [Kernel, solver, language and hardware comparisons with upstream links](docs/foundations.md) |
| How do we explore hundreds of approaches in parallel? | [Search strategy, measured GPU crossover and worker sizing](docs/search.md) |
| How do we evaluate weight, resilience, circuits and simulations? | [Engineering models and raw-file pipeline](docs/engineering.md) |
| How do we integrate McMaster-Carr, DigiKey, Mouser and private inventory? | [Catalog adapters, access constraints, substitutes and cost](docs/catalogs.md) |
| What should we implement first? | [Milestones, first ten tickets and acceptance criteria](docs/roadmap.md) |
| How do I run it? | [Runbook and simulation replay](docs/demo.md) · [OpenAPI 3.1](docs/openapi.json) |

## Instrument enclosure

An agent moves one connector. The wall opening, lid tab, board pads, traces and component geometry follow. The previous revision remains available for comparison. The [enclosure study](docs/enclosure.md) evaluated 512 geometric configurations under different cooling assumptions and built ten 14-solid assemblies.

![Enclosure plan and front reference views](examples/enclosure/reference.svg)

The lightest nominal choice was **46.17 g**. When cooling was 10% weaker, none of the original 256 layouts met the example temperature limit. Taller designs restored feasibility. With a further 1 °C planning margin, the chosen assembly weighed **53.75 g** and had an estimated average surface temperature of **48.72 °C**. This is a simplified convection model with synthetic parts and no hardware qualification.

[Assembly STEP](examples/enclosure/assembly.step) · [Component STEP and STL](examples/enclosure/components.zip) · [KiCad board](examples/enclosure/board.kicad_pcb) · [SPICE deck](examples/enclosure/divider.cir) · [All ten cases](examples/enclosure/cases.zip) · [Comparison](examples/enclosure/comparison.json)

## Carrier experiment

For a 140 mm carrier with a 10 N end load and an 8 g equivalent-static case, which cross section carries a 2 g board with the least mass while meeting deflection, yield and circuit constraints?

![Chart of predicted deflection versus mass for 20 non-dominated designs, with tee, channel and box cross sections](examples/frontier.svg)

The [default study](examples/carrier.json) tested **1,248 designs** across 208 cross sections, two materials and three circuits. Of those, 504 passed the screening limits and 20 offered distinct tradeoffs. The lightest screened combination was a 12.962 g assembly with a tee and a pair of 4.7 kΩ resistors. Its predicted tip deflection was 0.388 mm. A separate 3D elasticity solve from the exported STEP gave 0.393 mm. A nominal ngspice check gave 1.612115 V.

A [second run](examples/verified-front.json) rebuilt all 20 finalists and solved each exported STEP at two mesh sizes. **The 3D solver predicted 1.2% to 8.1% more deflection than the fast model.** All 20 remained under the 0.5 mm limit in the same order. [Download the 20 STEP files with their cases and results](examples/step-cases.zip).

These results cover a finite, synthetic example. The test excludes fasteners, fatigue, impact dynamics and board stiffness. No physical qualification or manufacturing approval is implied.

**Open the sample files** · [Assembly STEP](examples/result/assembly.step) · [Carrier STEP](examples/result/carrier.step) · [BREP](examples/result/carrier.brep) · [STL](examples/result/carrier.stl) · [DXF section](examples/result/profile.dxf) · [KiCad PCB](examples/result/divider.kicad_pcb) · [BOM](examples/result/bom.csv) · [SPICE](examples/result/divider.cir) · [FEA case](examples/result/case.json) · [Results](examples/result/)

## Run locally

Run these commands from the repository root with [uv](https://docs.astral.sh/uv/) and Rust installed. The carrier-only API also runs without Rust.

```sh
uv sync --locked --python 3.11
cargo build --locked --release
uv run --locked python - <<'PY'
from mccad.revisions import Write, Materialize, commit
from mccad.packages import materialize

rev = commit(Write(project="instrument", key="first", source={"kind":"enclosure.v1"}))
bundle = materialize(Materialize(project="instrument", revision=rev["revision"]))
print(bundle["warnings"], "out/v2/" + bundle["run"])
PY
```

The initial example deliberately reports a temperature warning. See [edit, optimize and retrieve](docs/revisions.md) to improve it. Launch the [MCP stdio server](mccad/mcp.py) with `uv run --locked python -m mccad.mcp`. For loopback HTTP, set `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http`. See the [carrier runbook](docs/demo.md) for the original study, optional FEA dependencies and replay commands.

## Recommended production architecture

Build the versioned design model, agent operations, dependency tracking and evidence system in Rust. Use isolated C++ Open CASCADE workers for precision geometry, Python for domain tools and optimization, KiCad for electrical interchange and verification, and specialized numerical engines for simulation. Start with CadQuery over OCCT as this prototype does. Port expensive or difficult operations where measurements justify it.

Keep irregular solid operations parallel across CPU workers. Batch suitable scenarios on GPUs. In the [local benchmark](examples/metal-results.json), NumPy won at 1,248 rows. At 319,488 design/load pairs Metal ran the same screening arithmetic about 3.7 times faster than float32 NumPy. This measures the array math only.

The next milestones include sketch and assembly constraints, topology tracking across edits, a qualified component library, full schematic and PCB checks, structural and thermal validation, distributed execution and manufacturing release. The [McMaster-Carr adapter](mccad/mcmaster.py) has mock coverage only. No vendor credentials or proprietary catalog models are included.
