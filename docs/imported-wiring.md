# Automatic electrical layout for imported STEP

In the STEP editor ask “Look up the connectors and route this assembly with tie mounts.” The **Electrical** thread keeps the results. Use **Open routed CAD** on the layout result to inspect the derivative. Saved placement offsets must be exported and reopened first. The original STEP and manual placement wires are unchanged.

MCP clients can call `wire_assembly` with the `source` digest returned by `cad_import`, or the `base` handle of a checked imported revision. Use one input at a time. The scoped STEP chat tool `placement_wiring` takes the same options without an assembly identifier.

| action | output |
|---|---|
| survey (default) | Component candidates, suspected duplicates, source references and missing information |
| route | Adds provisional cable paths, measured lengths, flagged neighbors and mount locations |
| build | Also publishes an independent STEP, GLB and wire-review.json through artifact_read |

The routing engine uses the CAD geometry. There is no waypoint input. Source checkouts need the numerical dependencies in the vision extra. The Mac app loads Numerical analysis on demand. Set `refresh_catalog=false` to stay offline after installing components. By default only fixed vendor documentation and a public board BOM are requested. No project geometry or names are sent in these requests. A matching phrase confirms the document, never a particular part installation.

## Scope

The initial catalog recognizes Kraken X44 and X60 motor names and a single CTR PDP 2.0. It flags other electronics, including a possible NX adapter board. Coincident bodies of the same family can represent a single device. Check the duplicate list. Unknown or absent loads, controllers, protection, battery and sensor wiring require independent review. An unsupported layout returns the survey only.

Outpace estimates motor lead approaches using concentric features or the end cap and proposes a geometric assignment of panel exits. It searches for one power envelope per motor and an optional proximity chain between motors. The chain omits controller connections, actual CAN bus assignments and termination. No netlist or circuit approval is inferred. Provisional settings in mm are 8 power OD, 4 CAN OD, 18 bend radius and 2 clearance. Adjust them with `power_od_mm`, `can_od_mm`, `bend_mm` and `clearance_mm` after selecting the actual wire. Use `include_can=false` or `supports=false` to omit those features.

The planner samples surfaces on a bounded grid, keeps paths above the bottom of the assembly, and reserves previous routes. It checks tangent sweeps and screens nearby B-rep bodies in the imported pose. Repeated or invalid solids, grid resolution, inaccessible spaces and unmodeled keep-outs limit these checks. A blocked search does not establish impossibility. Support proposals use straight spans, a shallow material witness and a slotted pad. Review the host, cable capture, adhesive, unsupported spans, strain relief and access. Check the entire range of motion and the actual terminal interfaces separately.

The result is always review-only. Lengths exclude terminal leads, breakout, slack and motion allowances. Never treat the layout as cutting instructions. Use `harness_assembly` on a native revision with explicit pins, conductor ratings and loads for its separate electrical checks.
