# Implementation plan and decision gates

**First product** — a small instrument enclosure with a populated board, one connector, a mounting interface and a specified environment. It requires a drawing, sourcing, fit, heat, mechanical checks and an assembly package. It bounds the vocabulary while exercising the whole system. No UI milestone is needed.

The sequence below is an engineering proposal. Counts and tolerances are initial development targets, distinct from customer acceptance requirements. Re-estimate after the kernel corpus and the first characterized physical assembly. A small team should assign ownership for geometry, service and execution, electrical design, simulation and hardware validation. Combine roles where necessary. Have someone independent of each generator review its fixtures.

## Current implementation

Release 0.13 adds [general assembly revision and STEP readback](assembly-edit.md). Source files can supply donors for cross-assembly operations. The service returns immutable STEP and GLB artifacts after readback.

Release 0.12 added [STEP assembly review and a single-turret study](mixtape.md). The [engineering backlog](mixtape-backlog.md) prioritizes exchange fidelity, reusable edits, calibrated contact simulation and an equal-input comparison.

Release 0.11 added [the fitted base](outfit.md) and general side drilling. The fitted option connects mounting patterns, a wiring list and an estimated assembly mass to the CAD build. Next steps include production device verification, harness routing, bumper impact testing and a measured first article.

Release 0.10 added [WCP swerve base synthesis](swerve.md). The frame and shop packet can be rebuilt via MCP or HTTP. The detailed path registers and checks pinned vendor CAD. The original frame supports bare mechanical builds.

Release 0.9 added [assembled loads and automatic redesign](service.md) to instrument and equipment-panel synthesis. The check couples rigid device masses to flexible plates, ranks failures by demand relative to the specified limits and compares support patterns or stock. Weight, price and motion change together. Validate prototype bending and load sharing, characterize the supporting structure and obtain measured joint data before relying on the predictions.

Release 0.8 added [selection and inspection of riveted joints](splice.md). The solver selects hardware and joint geometry, tests the loss of each fastener on two meshes and can compare supplied dimensions with a signed build. The next validation step is to measure real coupons and compare their force, displacement and failure modes with predictions. Three-dimensional contact, joint fatigue and qualification remain open.

Release 0.7 added [motion across a single hinge or slide](motion.md) and [structural and joint load cases](strength.md). Agents can request a moving cover or check motion on an existing assembly. Multi-joint planning, hardware strength qualification, tolerance analysis and physical validation remain open.

Release 0.6 added [inverse design of aluminum plates](topology.md), editable polygon extrusions, mesh replay from plate STEP and load-case feedback into selection. The search supports a bounded planar domain. Full joint behavior, out-of-plane effects and physical testing remain open.

Release 0.5 added [display risers and grouped comparisons](stand.md). For each major design milestone, show a [short film](milestones.md) from blank workspace through modeled assembly. Show the evidence behind the selection, label diagnostic faults and distinguish physical validation from CAD checks.

Release 0.4 added [nested assembly frames and installed electronics](installed.md). The solver now transfers a housing's placement and mounting pattern to the panel, selects a tolerance-aware fastener stack, reopens the assembly and checks access. Measured component data and full build qualification remain open.

Release 0.3 added [functional synthesis](synthesis.md) with parallel verification, rejection and retry for structural, thermal, circuit and equipment-placement problems. A shared mounting solver handles both robotics and general equipment. It includes nominal interfaces for three devices and four sheet products.

Release 0.2 completes the first local revision workflow. The [Rust compiler](../crates/model/src/lib.rs) normalizes units, validates a bounded graph and tracks dependency changes. A Python service owns SQLite history, atomic edits, idempotency and signed artifact handles. The [revision guide](revisions.md) describes the supported operations. The [second benchmark](enclosure.md) covers assembly geometry, coupled board placement, simple thermal screening and replay. Synthetic stock and proxy hardware remain in use.

This covers the local core of stage 1 and selected work from stages 2 through 4. The carrier solid migrates to the new graph. Full typed interfaces and physical cases, multi-user authorization, general constraint solving, topology history, independent format testing and release checks remain open. The table below defines the intended exit conditions.

## Milestones

| Stage | Work to ship | Exit test and fallback |
|---|---|---|
| 0 · Reference path, present | Local Python HTTP and MCP, four section families, catalog fixture, mass and DC screen, OCCT exports, optional Metal, elasticity and ngspice. | [Run tests](demo.md). Reproduce the baseline. No release claims. |
| 1 · Generalize the data model | Rust schema and validation crate, canonical units, revision ledger, feature DAG, typed operations, signed asset handles, provenance and replay. Keep the Python service as a comparison fixture. | Same semantics through HTTP and MCP. Reapply an edit twice without double mutation. Reject incompatible units, cycles, unauthorized reads and stale patches. Preserve old revisions. |
| 2 · Mechanical compiler | OCCT worker, constrained sketches, holes, pockets, extrusions, fillets, patterns, repeated occurrences, mating frames, topology history and mass integrals. | Corpus of 30 parts and five assemblies with at least ten edits each. Require no silent face reassignment. Compare analytic cases and reimport STEP in a second implementation. Log unsupported operations. Benchmark another kernel only against recorded failures. |
| 3 · Board and sourcing | Typed nets and component library, emitted KiCad schematic and board, placement and constrained traces, enclosure openings, vendor broker, locked offers and normalized BOM. | Move a port and regenerate both sides. Catch a swapped pin, mirrored board, cable conflict and stale quote. Require schematic parity and zero unwaived ERC/DRC errors. Demonstrate one authorized lookup before enabling live procurement data. |
| 4 · Analysis | Explicit raw-file cases, named boundary sets, structural, thermal, SPICE, tolerance and motion adapters, energy and reaction audits. | Reference problems and physical deflection, mass, voltage and temperature measurements with stated uncertainty. Define an error budget per quantity. If missing, label the evidence exploratory. |
| 5 · Distributed exploration | Durable work queue, cancellation and leases, CPU/GPU capability detection, shared intermediates, mixed-variable proposals, bounded resource spending. | Attempt 256 distinct architectures and record the actual unique and feasible counts. Fault-inject worker loss, duplicate completion, GPU exhaustion and a license bottleneck. Compare quality per unit cost and time against stratified random search on held-out cases. |
| 6 · Deliverable qualification | Rebuild locked finalists, automate drawing layouts, fabrication packages, read-back and role-scoped approval. Add native translators in order of customer demand. | Independent CAD, CAM and board-tool import, drawing dimension checks, prototype build, critical fit and stress or thermal tests. Reject any unsupported or incomplete requested profile. |

## First ten engineering tickets

1. Freeze the carrier fixture as an integration test and add a second benchmark with a connector penetrating an enclosure. Preserve expected failures as well as good examples.
2. Define `Quantity`, `Frame`, `PartDef`, `Occurrence`, `Feature`, `Interface`, `Requirement`, `Case` and `Evidence` as versioned schemas. Publish generated validators and migrations.
3. Replace hardcoded rectangles with typed profile, extrusion, hole and pocket nodes. Compile the old four families into that vocabulary. Assert identical area, moments and volume.
4. Add two-stage face references, edit propagation and a failure corpus. Track semantic selections across splits, suppressed features and parameter reversals.
5. Create the base, lid, board, spacers and connector with a real mounting scheme. Calculate per-component mass, center and inertia. Return interference pairs and assembly sequence diagnostics.
6. Implement the schematic and board compiler for one approved circuit. Export manufacturing checks in an independent KiCad worker. Bind resistor and connector IDs through BOM, circuit and solid.
7. Add a private catalog service and an offline lock reader. Test revoked rights, expired models, missing quotes and an electrically incompatible substitution. Keep credentials outside agents.
8. Generalize the companion case to named sets and per-region physics. Validate a raw STEP import independently of the feature compiler. Reject intentionally swapped loads and missing constraints.
9. Add durable studies, idempotency, reconciliation, per-stage metrics and a worker kill test. Make local and distributed modes use the same evidence schema.
10. Run blinded comparisons on held-out enclosures. Measure exact geometry acceptance, wall time, cost, false rejection, family diversity, deviation from physical tests and release file compatibility.

## Repository layout as it grows

```text
mccad/                 local Python application and workers
examples/              portable inputs, saved results and timing experiments
tests/                 integration tests and numerical checks
docs/                  technical decisions and research
contracts/             model schema generated from Rust
crates/model/          Rust graph validation and compilation
workers/{occt,eda,fea}  proposed isolated native and Python toolchains
corpus/                 proposed redistributable CAD and engineering reference cases
```

## Acceptance policy

Keep fast unit tests and deterministic regeneration in every change. Run native cross-reader tests on pinned worker images, GPU parity on actual hardware and long ablations on a fixed budget. Use tolerances on engineering invariants instead of byte equality for timestamped exports. An old design with a new kernel gets a new evidence record. Require explicit approval of any new format loss or numerical regression.

The most important technical risks are silent reference drift, misplaced solver boundaries, hidden assumptions in supplier data, overconfident search proxies and incomplete ECAD/MCAD synchronization. A reproducible failure with a diagnostic is preferable to a plausible artifact attached to the wrong requirement.
