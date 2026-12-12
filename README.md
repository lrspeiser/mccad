# McCAD

**Headless electromechanical CAD for agents.** Send a design brief through an API or MCP. Explore competing mechanical structures and circuits, compare their tradeoffs, then build CAD files and simulation evidence for a selected design. McCAD has no interactive editor.

This repository contains a **system design and a working local prototype**. The prototype handles a cantilever supporting a small circuit board. The proposed production system extends that workflow to general parts, assemblies, electronics, sourcing and distributed search.

## Start here

| Question | Guide |
|---|---|
| What should we build from scratch? | [Architecture, design model, agent contracts and file support](docs/architecture.md) |
| Which codebases should we reuse? | [Kernel, solver, language and hardware comparisons with upstream links](docs/foundations.md) |
| How do we explore hundreds of approaches in parallel? | [Search strategy, measured GPU crossover and worker sizing](docs/search.md) |
| How do we evaluate weight, resilience, circuits and simulations? | [Engineering models and raw-file pipeline](docs/engineering.md) |
| How do we integrate McMaster-Carr, DigiKey, Mouser and private inventory? | [Catalog adapters, access constraints, substitutes and cost](docs/catalogs.md) |
| What should we implement first? | [Milestones, first ten tickets and acceptance criteria](docs/roadmap.md) |
| How do I run it? | [Runbook and simulation replay](docs/demo.md) · [OpenAPI 3.1](docs/openapi.json) |

## The first experiment

For a 140 mm carrier with a 10 N end load and an 8 g equivalent-static case, which cross section carries a 2 g board with the least mass while meeting deflection, yield and circuit constraints?

![Chart of predicted deflection versus mass for 20 non-dominated designs, with tee, channel and box cross sections](examples/frontier.svg)

The [default study](examples/carrier.json) tested **1,248 designs** across 208 cross sections, two materials and three circuits. Of those, 504 passed the screening limits and 20 offered distinct tradeoffs. The lightest screened combination was a 12.962 g assembly with a tee and a pair of 4.7 kΩ resistors. Its predicted tip deflection was 0.388 mm. A separate 3D elasticity solve from the exported STEP gave 0.393 mm. A nominal ngspice check gave 1.612115 V.

A [second run](examples/verified-front.json) rebuilt all 20 finalists and solved each exported STEP at two mesh sizes. **The 3D solver predicted 1.2% to 8.1% more deflection than the fast model.** All 20 remained under the 0.5 mm limit in the same order. [Download the 20 STEP files with their cases and results](examples/step-cases.zip).

These results cover a finite, synthetic example. The test excludes fasteners, fatigue, impact dynamics and board stiffness. No physical qualification or manufacturing approval is implied.

**Open the sample files** · [Assembly STEP](examples/result/assembly.step) · [Carrier STEP](examples/result/carrier.step) · [BREP](examples/result/carrier.brep) · [STL](examples/result/carrier.stl) · [DXF section](examples/result/profile.dxf) · [KiCad PCB](examples/result/divider.kicad_pcb) · [BOM](examples/result/bom.csv) · [SPICE](examples/result/divider.cir) · [FEA case](examples/result/case.json) · [Results](examples/result/)

## Run locally

Run these commands from the repository root with [uv](https://docs.astral.sh/uv/) installed.

```sh
uv sync --locked --python 3.11
uv run --locked python - <<'PY'
from mccad.api import Request, Build, explore, build

result = explore(Request(study={}))
print(result["summary"])
bundle = build(Build(study={}))
print("out/" + bundle["run"])
PY
```

Launch the [MCP stdio server](mccad/mcp.py) with `uv run --locked python -m mccad.mcp`. It exposes `catalog_list`, `study_screen` and `candidate_build`. For loopback HTTP, set `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http`. See the [runbook](docs/demo.md) for requests, optional simulation dependencies and verification commands.

## Recommended production architecture

Build the versioned design model, agent operations, dependency tracking and evidence system in Rust. Use isolated C++ Open CASCADE workers for precision geometry, Python for domain tools and optimization, KiCad for electrical interchange and verification, and specialized numerical engines for simulation. Start with CadQuery over OCCT as this prototype does. Port expensive or difficult operations where measurements justify it.

Keep irregular solid operations parallel across CPU workers. Batch suitable scenarios on GPUs. In the [local benchmark](examples/metal-results.json), NumPy won at 1,248 rows. At 319,488 design/load pairs Metal ran the same screening arithmetic about 3.7 times faster than float32 NumPy. This measures the array math only.

The next product milestone is a complete small enclosure with a populated board, connector cutout, real mounting hardware, qualified components and coupled electrical, thermal and mechanical checks. The distributed scheduler, generic feature editor, commercial format adapters and release pipeline are proposed work. The [McMaster-Carr adapter](mccad/mcmaster.py) has mock coverage only. No vendor credentials or proprietary catalog models are included.
