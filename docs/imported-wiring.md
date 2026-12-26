# Pin schematics, CAD and motion on imported assemblies

[Download the unwired desk lamp](https://outpace.is/assets/Desk-lamp.step) and [follow the walkthrough](https://outpace.is/#wiring). Compare the space above the book with the proposed path from battery to light.

Open a STEP file and ask Electrical to draw a pin schematic, model the conductors and check moving parts. The result includes a searchable diagram. A question mark indicates an inferred endpoint. Select **Open routed CAD** to inspect the derivative. Original STEP data and manual placement notes stay intact. First export and reopen a placement with unsaved or saved offsets.

## MCP

Call `wire_assembly` with the digest from `cad_import` as `source` or a saved assembly handle as `base`. The STEP chat tool `placement_wiring` supplies the pinned input automatically. Use the occurrence IDs in the survey or assembly review. For an unchanged STEP, a component ID from the viewer also works if it contains exactly one body. For multi-body parts, select the individual body that holds the terminal. For any product, supply connector data and actual electrical net order separately from the cable routing.

| Action | Result |
|---|---|
| survey | Candidate components, suspected duplicates, references and unknowns |
| route | Automatic bundle search, static screening and possible tie pads |
| build | Publish a separate bundle layout |
| schematic | Generate a pin schedule, individual swept paths and motion diagnostics in memory |
| harness | Also publish STEP, GLB, wire-schematic.svg, wire-schedule.csv, wire-review.json and reopened.json through artifact_read when there are additions |

Run a complete example without importing a file by sending `{"request":{"action":"harness","example":"hinged-lamp"}}`. This creates an isolated inspection lamp design with two defined pin pairs and a hinged lid. Compare the initial 39 mm spans at 0° and 90°. To try a design change, reuse the returned source, pins, nets and motions. Set the terminal points to the hinge-facing contact centers at y=75 and z=15 (J1) or z=60 (J2), keep the original x coordinates, use [0,-1,0] for all exit directions, set extra_mm=115 on each net and disable supports for this free loop. No route points are supplied.

### Custom schedules

The example below illustrates the fields inside a request. Replace the occurrence IDs, points, assignments and travel limits with data for the selected revision.

```json
{
  "action": "harness",
  "pins": [
    {"name":"J1.1","occurrence":"1.10:0","point_mm":[-15,78,18],"exit_axis":[0,0,1],"evidence":"Socket drawing","confirmed":true},
    {"name":"J2.1","occurrence":"1.11:0","point_mm":[-15,78,57],"exit_axis":[0,0,-1],"evidence":"Panel drawing","confirmed":true}
  ],
  "nets":[{"name":"Light","pins":["J1.1","J2.1"],"od_mm":2,"evidence":"Circuit schedule","confirmed":true}],
  "motions":[{"name":"Lid","moving":["1.11:0"],"axis":[1,0,0],"pivot_mm":[0,0,70],"lower":0,"upper":90,"samples":10,"basis":"Hinge drawing"}]
}
```

- Coordinates are in the assembly frame, mm. Exit axes point away from each contact. Pin positions must lie within the named occurrence bounds. Ordered pins form adjacent links. Use one net per terminal. An unassigned terminal stays visible as an issue. Declared means the caller supplied confirmation for both ends and the net. The tool cannot authenticate the evidence.
- A rotating group's range is measured in degrees from the imported pose. For a slide use `kind="slide"` and limits in mm. Supply all moving groups or individual occurrences, including pins. Every study samples zero and the stated bounds. Studies run independently. Additional motion requires additional inputs.
- For transverse parallel exits with adequate span, extra length forms a U-loop with two tangent quarter turns. Otherwise extra length remains a reach allowance without modeled geometry. The reach test compares available length with the straight-line distance between transformed terminal points. A deficit is a necessary failure for those assumed inputs. An adequate length does not establish clearance.
- The moving-wire proxy interpolates the endpoint transforms along the reference path. Surface samples and centerline proximity flag possible interference, excluding the first 5 mm near the wire’s own terminal host. The output separates contact candidates, proximity, reach deficits and elongation of the proxy. Wire-to-wire sampling excludes shared terminal neighborhoods. It does not simulate slack dynamics, attachment constraints, friction, flex fatigue, continuous sweeps or simultaneous joint motion. Check unresolved bodies, physical installation, connector access and electrical ratings separately.
- Small harnesses use additional static B-rep checks. Large harnesses use sampled proximity and mark this in `fit.sampled`. An empty overlap list on a sampled result is not proof of clearance. A blocked route remains in the schedule. Tight bends, estimated exits and candidate tie pads require review. Pads use a footprint witness on a host surface and remain separate solids.

## Import without a schedule

The initial automatic catalog covers Kraken X44/X60 motors and a single CTR PDP 2.0. The optional public lookup checks fixed vendor documents and a public NX board BOM. It sends no model data. Set `refresh_catalog=false` to stay offline after installing the numerical components. Unsupported assemblies can use explicit pins and nets.

The motor planner looks for paired annuli and holes and estimates panel outlet pairs. A and B are position indices only. A feed number is a proposed path identifier. Pass `networks` with a name, disjoint groups, evidence and optionally expected_nodes to isolate different buses. No physical channel, polarity, bus address or termination follows from geometric proximity. The application chooses routing paths itself. Set diameters, bend and clearance targets from the intended design. Never use the schedule as a cut list. A separate native `harness_assembly` review accepts explicit pins, conductor ratings and loads.
