# Design a stand to see both displays

[Test twice the payload and check shear](strength.md#display-stand-under-load) · [Check laptop lid travel](motion.md#the-studio-display-study)

[Watch the 34-second design review](../examples/milestones/05-stand.mp4) · [Functional brief](../examples/stand/studio.json) · [Results for nine combinations](../examples/stand/results/comparison.json) · [Download all three designs](../examples/stand/display-stand.zip)

Keep the original display pedestal. Put a freestanding riser under it. Place the open laptop in front. A useful answer needs the lowest stand that clears the laptop, a comparison of materials and shapes, and geometry that can be inspected independently.

![Three stand alternatives modeled in Outpace](../examples/stand/results/options.jpg)

## What the agent produced

The agent supplied a clearance target, load, dimensional limits and allowable sag. It asked Outpace for the lowest lift that met them. At equal height the ranking favors low mass and then low predicted sag. The winner has two identical bridge-shaped ends and one deck. All three displayed options have a 660 × 200 mm footprint, a 170 mm rise and 19 mm finished stock.

| Option | Stand mass | Deck sag | Gap after allowance and sag | Main tradeoff | Files |
|---|---:|---:|---:|---|---|
| A · Solid maple ends | 2.577 kg | 0.433 mm | 15.67 mm | Simplest cuts and stiffest of the three decks. Heaviest. | [STEP](../examples/stand/results/panel.step) · [Package](../examples/stand/results/panel.zip) |
| B · Ash with round windows | 2.282 kg | 0.453 mm | 15.65 mm | Removes material while keeping a continuous bottom rail. Requires two 96 mm through cuts. | [STEP](../examples/stand/results/round.step) · [Package](../examples/stand/results/round.zip) |
| C · Walnut bridge | 1.942 kg | 0.463 mm | 15.64 mm | Lightest passing choice. Four feet and open ends need a racking and stability check. | [STEP](../examples/stand/results/winner.step) · [Package](../examples/stand/results/winner.zip) · [With device envelopes](../examples/stand/results/winner-fit.step) |

The search covers 4 widths × 4 depths × 4 thicknesses × 19 lifts × 3 wood species × 3 shapes. **972 of 10,944** cases passed the arithmetic screen. The client built the highest-ranked case and two explicit alternatives, one constrained to solid maple and one to round-window ash. It also exported a failed 140 mm case for illustration. Only these finalists and the diagnostic were built as solids. The screen does not establish a global optimum.

## What the dimensions mean

The brief assumes an upright [2026 Studio Display with tilt-adjustable stand](https://support.apple.com/en-us/126324) measuring 623 × 168 × 478 mm and weighing 6.3 kg, and a [2024 16-inch MacBook Pro](https://support.apple.com/en-us/121554) with closed dimensions 355.7 × 248.1 × 16.8 mm. No proprietary device CAD was used.

| Quantity | Value | Basis |
|---|---:|---|
| Display housing bottom above support | 116 mm | Estimated from the 478 mm overall height and the 362 mm height of the VESA version. Verify on the actual display at its intended tilt. |
| Laptop top above desk | 264.9 mm | Upright bounding estimate using 248.1 + 16.8 mm. Replace with a measurement of the open computer. |
| Position | Centered, 50 mm ahead of riser | Illustrative layout. The rectangular pedestal, bezels, laptop and stand neck are simplified. |
| Minimum residual gap | 15 mm | Demonstration target for the front elevation. |
| Dimensional reserve | 5 mm | Design assumption. This is separate from elastic deflection. |
| Footprint screening | 10 mm minimum edge margin | Uses the entire published width and depth of the device, yielding 18.5 mm per side and 16 mm front and back. Actual pressure distribution is unknown. |

The [140 mm candidate](../examples/stand/results/rejected-140mm.step) puts the housing bottom 256 mm above the desk. The laptop projects 8.9 mm above it in the [front elevation](../examples/stand/results/low-fit.step). There is no physical intersection between the devices. The failed requirement concerns their projected outer edges. Visibility of active pixels from a particular eye position also depends on viewing angle, bezel and screen tilt.

At 170 mm lift the housing starts at 286 mm. The nominal gap is 21.1 mm. Subtracting the 5 mm reserve and 0.463 mm sag leaves **15.64 mm**. This is only 0.64 mm beyond the chosen minimum after the reserve. If the measured housing offset is 96 mm, the same search selects 190 mm. The example does not apply unchanged to a height-adjustable or VESA model.

## What changing material does

The wood data are average reference values with grain along the deck span. Each row compares the same dimensions across three end patterns.

| Material and source | Density | Longitudinal modulus | Solid ends | Round windows | Bridge ends |
|---|---:|---:|---:|---:|---:|
| [Hard maple](https://www.wood-database.com/hard-maple/) | 705 kg/m³ | 12.62 GPa | 2.577 kg | 2.383 kg | 2.245 kg |
| [White ash](https://www.wood-database.com/white-ash/) | 675 kg/m³ | 12.00 GPa | 2.467 kg | 2.282 kg | 2.149 kg |
| [Black walnut](https://www.wood-database.com/black-walnut/) | 610 kg/m³ | 11.59 GPa | 2.230 kg | 2.062 kg | 1.942 kg |

Changing solid ends from maple to walnut saves 347 g. Keeping walnut and opening the ends saves another 287 g across the two ends. The beam calculation treats the supports as ideal, so changing only the end shape does not improve its deck-sag prediction. These numbers exclude glue, finish and feet. No stock quote or availability check is implied.

### Model and checks

- The [requirement implementation](../mccad/stand.py) creates a deck and two occurrences of a shared support. Each support is 200 × 155 × 19 mm. The underside has two 19.2 mm wide, 4 mm deep through dadoes, giving 0.1 mm nominal clearance per side. The intended joint is bonded. The bridge cut leaves 38 mm feet and a 55 mm top rail. Square inside corners need an appropriate process or a revised cutter relief.
- The [CAD worker](../mccad/solids.py) exports solids through CadQuery and Open CASCADE. The [fit worker](../mccad/stand_check.py) reopens assembly and part STEP files, measures both seats, probes the slot roofs and shoulders, and checks external dimensions and contact. All three examples recovered three valid solids and two seated ends with zero positive-volume interference.
- The screen uses a simply supported beam under the display’s centered gravity load and deck self weight. It uses a 591 mm span between support centerlines and the reduced 15 mm section above the dadoes throughout the span. It predicts `P L³ / (48 E I) + 5 q L⁴ / (384 E I)` with `I = depth × thickness³ / 12`. The solver remeasures the STEP geometry and repeats the same idealization with 20 beam elements. Agreement checks the implementation. It cannot validate the underlying assumptions.
- Before anyone relies on the design, measure the actual equipment, tilt and viewing position, check stock dimensions and grain, and qualify the bond, tipping, sliding, racking, local bearing, long-term sag and load capacity. No hardware was built or tested. The beam model cannot establish safe use.

## Use through an agent

Send the [JSON brief](../examples/stand/studio.json) to `POST /v2/synthesize` or call `design_synthesize` with the same object under `request`. Every device dimension is a parameter. The core solver has no Apple-specific code. See [local setup](revisions.md).

1. Set `screen_only` to true to get `screen.best_per_group` for every passing style and species without creating files. Scores list lift in mm, mass in g and sag in mm.
2. For a specific option, set `requirement.style` and `requirement.wood` and use a distinct project ID or supply the accepted revision as `base`. Omit those filters to build the overall winner. Use `artifact_read` with the returned handle to retrieve files.
3. Each synthesis package includes `assembly.step`, both part STEPs, STLs, deck and end DXFs, a cut list, the model graph, the decision and `load.json` and `fit.json`. The deck DXF separates the outside contour and `UNDERSIDE_4MM_DEEP` operations. Toolpaths and cutter compensation are outside this example.
4. The [comparison client](../examples/stand_runs.py) issues three separate requests in parallel. The [scene exporter](../examples/stand_scene.py) adds illustrative equipment envelopes only for this example. Generic revision builds preserve the editable solid graph. Rerun synthesis after changing requirements to refresh the engineering checks.

The film and combined archive are optional client outputs. Reproduction commands are in the [film guide](milestones.md).
