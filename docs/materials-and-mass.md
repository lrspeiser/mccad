# Materials, weight and balance

Outpace can lock a material and finish to a part definition, calculate the weight of every placed STEP occurrence, and show the assembly's center of gravity and inertia. A material-only change uses the ordinary checked preview and commit. The assigned values travel with the native project archive.

[Watch the fixture replay](../examples/milestones/31-materials.mp4) · [Download the checked STEP, native project and mass reports](../examples/inspection-fixture-materials.zip)

| Inspection fixture | 304 risers | 6061-T6 risers |
| --- | ---: | ---: |
| Assembly mass | 126.792 g | 104.328 g |
| Center of gravity, world X | 63.479 mm | 58.522 mm |
| Mass budget | 115 g | 115 g |
| Outcome | Over limit | Within limit |

The fixture has one plate and two placements of the same riser. Both options use the same three STEP solids and placements. The selected material applies to both risers and the BOM agrees with the mass report. The fixture uses nominal room-temperature properties. [6061 data from thyssenkrupp](https://ucpcdn.thyssenkrupp.com/_legacy/UCPthyssenkruppBAMXUK/assets.files/material-data-sheets/aluminium/aluminium-6061.pdf#page=4) · [304 data from Outokumpu](https://otke-cdn.outokumpu.com/-/media/files/products/core/outokumpu-core-range-datasheet.pdf?modified=20221122121748&revision=f7b9e135-3cda-4a66-a99c-cf9de462e819#page=10)

## MCP and HTTP workflow

1. Use `material_lookup` or `POST /v2/materials/lookup` to filter by grade, stock form, process and minimum stock thickness. The first local references cover 6061-T6 aluminum and 304 stainless sheet or plate. Confirm stock grade, thickness, tolerances and availability with the supplier before ordering.
2. Use `material_assign` or `POST /v2/materials/assign` on the current native revision. Supply a catalog ID or full sourced material record for each part definition, and optionally a stock SKU, process and finish. An explicit `null` removes an assignment or mass limit. Review the STEP-backed result and use `change_commit` to apply the signed preview.
3. Use `mass_properties` or `POST /v2/analysis/mass` with a native revision or checked exchange handle. For an imported assembly, supply `exchange_materials` keyed by the definition IDs in the checked edit tree. That mapping is stored with the signed analysis and can be replayed from `mass-input.json`.
4. Open `mass.json` from the signed bundle or choose **Mass** in Outpace for Mac. The report contains occurrence masses, the assembled center of gravity and its 3×3 inertia tensor in world axes about that center, expressed in g·mm². Select a row to locate the occurrence. The Mac also shows signed material options in CAD Chat.

Known-density occurrences contribute to the subtotal. When density or solid geometry is missing, full mass, center and inertia remain unresolved. An explicit density tolerance for every occurrence produces a mass interval. If the interval crosses the limit, the result is uncertain. With nominal inputs, the status applies to nominal CAD mass. A stock thickness flag calls for reviewing the local part spans and stock setup. Coatings, fasteners missing from CAD, and partially filled components require their own mass evidence.

The locked density updates revision properties and native BOM mass. The BOM flags a conflicting make grade, stock SKU or finish. For structural analysis, a native material with complete elastic properties can supply the default density, Young's modulus and Poisson ratio. A material with incomplete elastic properties needs explicit case inputs. [Purchasing workflow](vendor-bom.md) · [Static analysis workflow](structural-analysis.md)

Run `python -m examples.material_fixture /path/to/empty-workspace` to reproduce the MCP sequence. Add `--app-executable /Applications/Outpace.app/Contents/MacOS/McCAD` to run against the packaged app.
