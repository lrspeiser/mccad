# Instrument enclosure experiment

**Question.** How light can the enclosure be while keeping an estimated average surface temperature under 50 °C? How much does the answer change if cooling is weaker than assumed?

The nominal screen favored a 46.17 g assembly. A 10% reduction in the assumed heat-transfer coefficient eliminated every candidate in the original height range. Expanding that range produced a 50.22 g design with almost no margin. I chose an additional 1 °C planning margin for the example below. Its lightest passing option weighed **53.75 g** and had a predicted surface temperature of **48.72 °C** under weaker cooling.

These are estimates for a synthetic design exercise. The added margin illustrates a choice for the optimizer. It is not a qualification threshold or a validated estimate of model error.

![Front and plan reference views for the selected enclosure](../examples/enclosure/reference.svg)

## Evidence and files

- [Source parameters](../examples/enclosure/source.json), [compiled feature graph](../examples/enclosure/plan.json), [assembly STEP](../examples/enclosure/assembly.step) and [six component STEP and STL pairs](../examples/enclosure/components.zip)
- [Lid outline](../examples/enclosure/lid.dxf), [PCB outline](../examples/enclosure/pcb.dxf), [mechanical BOM and locations](../examples/enclosure/bom.csv), [per-occurrence mass, center and inertia](../examples/enclosure/properties.json)
- [KiCad board](../examples/enclosure/board.kicad_pcb), [pin mapping and placements](../examples/enclosure/electrical.json), [electrothermal SPICE deck](../examples/enclosure/divider.cir), [ngspice operating point](../examples/enclosure/spice.json)
- [Grid comparisons and ten builds](../examples/enclosure/comparison.json), [ten case folders](../examples/enclosure/cases.zip), [selected build manifest](../examples/enclosure/manifest.json) and [worker provenance](../examples/enclosure/provenance.json)

The selected bundle's individual part files are in `components.zip`. The ten-case archive keeps assembly STEP files, case inputs, layouts, results and diagnostics. Per-part meshes are omitted there to keep the archive compact.

## Study design

The fixed board measures 60 × 40 × 1.6 mm. It carries a three-contact connector and a two-resistor voltage divider. Four integral standoffs support the PCB and four more posts support the lid. Eight simplified screws locate the parts. A notch is open at the top of the front wall during board installation. A tab on the lid closes the gap above the installed connector.

The agent first committed the default design, then moved J1 from 30 to 32 mm relative to the left edge of the PCB. This moved the connector center in the assembly from x = 44 to 46 mm with the original shell. That same parameter drives the base notch, lid tab, connector body, two resistor bodies, board footprints, tracks and reference drawing. The DC network stayed fixed. Later changes in shell width recenter the board. In the 96 mm body J1 is at x = 50 mm.

The first grid varies four widths (84, 88, 92, 96 mm), four depths (52, 54, 56, 58 mm), four rim heights (18, 20, 22, 24 mm) and four wall and floor gauges (1.5, 2, 2.5, 3 mm). The taller grid replaces the rim heights with 26, 28, 30 and 32 mm. A fixed 2 mm lid and the screw heads sit above the rim.

| Assumptions | Passing / tested | Lightest passing dimensions, W × D × rim height and wall | Mass | Estimated surface |
|---|---:|---|---:|---:|
| Nominal cooling, initial grid, 50 °C limit | 40 / 256 | 96 × 58 × 20, 1.5 mm | 46.17 g | 49.90 °C |
| Weaker cooling, initial grid, 50 °C limit | 0 / 256 | No solution | — | — |
| Weaker cooling, taller grid, 50 °C limit | 60 / 256 | 92 × 56 × 30, 1.5 mm | 50.22 g | 49.99 °C |
| Weaker cooling, taller grid, 49 °C limit | 4 / 256 | 96 × 58 × 32, 1.5 mm | 53.75 g | 48.72 °C |

The four searches reuse 512 geometric configurations under multiple scenarios. The search ranks designs by assembly mass and average surface temperature. The small grids run on CPU. Two concurrent local workers built ten selected configurations, comprising the baseline, port edit, six nominal frontier members and two choices under reduced cooling. A cold installation repeated the study. All ten matched the earlier run's physical metrics, circuit results and PCB digests.

## What was verified

- The Rust compiler validated the feature dependencies. Each enclosure graph contains 62 features, six part definitions and 14 occurrences. The OCCT worker generated solid geometry, checked positive-volume interferences, tested a vertical insertion envelope for the PCB and J1 against the open base, and compared volumes with independent formulas.
- Each assembly STEP was reopened. The worker matched all 14 solid volumes and centroid positions within tolerance. No positive-volume interference was found. The same kernel family wrote and read the files.
- The mechanical calculation includes density-weighted volumes, a center of mass and a centroidal inertia tensor using the parallel-axis theorem. The connector, resistors, screws and board use illustrative homogeneous densities. Screw shanks and bores are smooth proxies, with no thread or preload analysis.
- The KiCad reader test checks connector and resistor pad nets, placement changes, trace positions and mounting-hole footprint count. The board is an exploratory routed example. A KiCad schematic, electrical rule check, design rule check and manufacturing package remain open.
- The DC check used two nominal 4.7 kΩ resistors, a 3.3 V supply and a 100 kΩ receiver. ngspice returned 1.612115 V. Pin order, board coordinates and resistor values are available in `electrical.json`.
- Shared assumptions are 35 °C ambient, 2 W auxiliary dissipation and approximately 1.16 mW of resistor dissipation. The auxiliary heat is an imposed load with no additional modeled mass. Convection uses 7.5 W/(m²·K) nominal or 6.75 W/(m²·K) reduced. With external box area `A`, `T_surface = T_ambient + P / (h A)`. The SPICE deck maps power to current, temperature to voltage and `1/(h A)` to resistance. A behavioral source uses the solved resistor losses. The second calculation checks implementation consistency. Both calculations share the same uniform-surface assumptions.
- A real unit needs component-level thermal paths, radiation, orientation and airflow, material and hardware data, cable access, joint loading, structural and environmental tests, a matching schematic, and measured validation. A predicted surface temperature does not bound junction temperatures. The thin-wall preference reflects the absence of a minimum stiffness requirement.

## Reproduce

Run the [installation steps](revisions.md) and place ngspice on PATH for the independent circuit calculation. The example still emits decks without that executable.

```sh
uv run --locked python -m examples.enclosure_study > comparison.json
ngspice -n -b examples/enclosure/divider.cir
```

The [study program](../examples/enclosure_study.py) uses project `example-enclosure`, fixed request keys and two build workers. Run IDs and STEP timestamps can change. Compare revisions, masses, centroid locations and circuit results. Each case includes the build inputs and its own STEP digest. To repeat just the selected design in a new project pass [source.json](../examples/enclosure/source.json) as the `source` of `revision_write`, then send its revision hash to `revision_build` with `verify_spice` enabled.
