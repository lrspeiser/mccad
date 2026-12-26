# What carries the load?

[Watch the fastener study](../examples/milestones/07-joints.mp4) · [Inputs](../examples/strength/cases.json) · [All results](../examples/strength/results/comparison.json) · [Agent client](../examples/strength_runs.py)

Outpace estimates loads on individual screws and the plate around them. It checks glued wooden stands separately. Both run inside `design_synthesize` and `POST /v2/synthesize`. The default reports quantify demand. An agent can add explicit limits that reject designs, including after STEP readback. An absent allowable stays unknown. The packages say `hardware_qualified: false`.

For two overlapping sheets, the [blind rivet solver](splice.md) also selects a catalog part and changes its pattern if the modeled shear ratio falls short. The M4 screws below still require their own strength data. The stand uses a glued connection model.

The [assembly study](service.md) combines out-of-plane bending and in-plane stretch, then transfers load through rigid devices using center-of-mass data. Its external shear, lift, clamp and friction assumptions are specific to each mounting group.

## How spacing changed the robot bracket

A downward 100 N force acts on the right hole, 136 mm horizontally from the center of the two left anchors. Its moment is 13,600 N·mm. Each anchor carries 50 N vertically in the equal-stiffness model. With 72 mm spacing, each also carries 188.9 N horizontally in opposite directions. Combining the two components gives **195.4 N per anchor**. At 32 mm spacing the horizontal component becomes 425 N. The resulting demand is over twice as high.

| CAD and analysis package | Anchor spacing | Point model peak | Fine mesh peak anchor reaction | Nominal peak shank shear | Nominal peak plate bearing |
|---|---:|---:|---:|---:|---:|
| [Original](../examples/strength/results/original.zip) | 72 mm | 195.4 N | 190.8 N | 15.55 MPa | 15.39 MPa |
| [Close pair](../examples/strength/results/narrow.zip) | 32 mm | 427.9 N | 391.6 N | 34.05 MPa | 33.70 MPa |
| [Bearing target](../examples/strength/results/bearing.zip) | 72 mm | 195.4 N | 190.8 N | 15.55 MPa | 7.69 MPa |

Each row is a new synthesis. Changing the anchor points also changes the plate profile. The point model isolates the effect of spacing. The finite-element model includes the new profile and constraints. Each row includes a third screw at the applied load. The two mounting screws are the ones being compared.

A demonstration limit of 12 MPa on nominal plate bearing rejected the original gauge. The solver selected 6.35 mm stock and [14 mm screws](../examples/strength/results/bearing-buy.csv) in place of 3.175 mm stock and [10 mm screws](../examples/strength/results/original-buy.csv). The extra material halves nominal plate bearing. Screw shear remains unchanged. The supplier snapshot covers dimensions, price and mass. Neither the 12 MPa target nor the 300 N example below comes from a manufacturer's rating.

### A missing anchor

The client tries explicit host patterns in order at x = 12 mm, with the original load and a 300 N per-fastener target after losing any one mounting screw. The host must actually offer the chosen hole pattern.

| Anchor y locations in mm | Result |
|---|---|
| 12, 84 | One remaining point leaves rotation unconstrained. Rejected. |
| 12, 48, 84 | Losing an outside anchor can raise the predicted point load to 381.1 N. Rejected. |
| 12, 30, 66, 84 | [Selected package](../examples/strength/results/loss-4.zip). The point model reaches 271.9 N after a loss. Releasing one hole at a time in the fine mesh reaches approximately 276 N. |

Only patterns passing the point screen advance to CAD. The four-anchor run keeps the original holes and removes the positional constraint on each missing anchor in turn. It checks both mesh resolutions for every case. Displacement, elastic stress, optional shear limits and joint checks still apply. The model assumes all other anchors remain fully fixed. The removed screw is a solver scenario. The issued assembly and [order list](../examples/strength/results/loss-4-buy.csv) include every screw.

### What the solver measures

- [Joint calculation](../mccad/fastener_loads.py) uses the [eccentric fastener group method in NASA RP-1228](https://engineeringlibrary.org/reference/loads-on-fastener-groups-nasa-design-manual). The load vector and the moment contribution are summed at each equal-stiffness point. The calculation checks force and moment balance.
- [Plate solver](../mccad/plane.py) uses the two STEP meshes described in [the topology guide](topology.md). It sums reactions at each constrained bore and reports the residual couple around that bore. A rigid constraint can transmit a couple. The point model cannot. Neither resolves local screw contact. Results can differ substantially with more anchors. The selection uses the largest predicted resultant at each location. This is a comparison between models, with no guaranteed upper bound.
- `plane.json` includes sampled von Mises stress, absolute XY shear and maximum shear across orientations from half the principal stress range including the zero out-of-plane stress. `field.npz` stores per-element maxima for the intact fine mesh. Stress peaks near holes depend on constraints and mesh. The 3% mesh-change gate is for displacement.
- `joints.json` reports force, engagement, radial clearance and measured smooth shaft diameter for every active screw. Gross single-plane shear is force divided by circular shaft area. Nominal bearing is force divided by diameter times measured sheet thickness. Threads can reduce the effective section. Enter the verified area when checking net shear. No friction relief is taken for shear demand.
- The optional slip calculation compares each resultant to a specified minimum retained clamp force times the minimum interface friction coefficient for one shear interface. The package records unknown slip risk if those inputs are missing. A slip check requires joint-specific inputs and does not establish preload from torque. [NASA's threaded fastening guidance](https://standards.nasa.gov/standard/nasa/nasa-std-5020) discusses separate failure modes. Outpace makes no compliance claim.

### Ask an agent to enforce a limit

Use [this robot brief](../examples/topology/robot.json). Add `"joint_limits": {"max_plate_bearing_mpa": 12}` inside `requirement` for the thicker design. For the loss study supply a permitted anchor pattern and `"joint_limits": {"check_anchor_loss": true, "max_fastener_force_n": 300}`. See the [client](../examples/strength_runs.py) for the complete loop.

| Input to `transfer_load.v1` | Effect |
|---|---|
| `max_shear_mpa` | Limits maximum sampled shear in the plate on both meshes. |
| `joint_limits.max_fastener_force_n` | Limits the demand on each active anchor and load screw. |
| `joint_limits.max_fastener_shear_mpa` | Requires `effective_shear_area_mm2` and tests net screw shear. |
| `joint_limits.max_plate_bearing_mpa` | Tests projected bearing area at each active screw. |
| `joint_limits.min_retained_clamp_n` and `min_slip_coefficient` | Supply both. Add `require_no_slip: true` to reject predicted slip. |
| `joint_limits.check_anchor_loss` | Repeats support checks with each anchor removed and requires two or more remaining supports. |

These checks apply to in-plane transfer plates with nominal M4 geometry. They do not cover every assembly. Bolt bending, axial tension, pullout, thread stripping, prying, edge tear-out, wear, vibration loosening, fatigue, installation scatter and actual thread grade need additional evidence.

## Display stand under load

The [original stand](stand.md) has two glued ends seated in slots. Its vertical load bears on the seat roofs. A separate 20 N horizontal push at deck height puts the assumed bond area in shear. The [calculation](../mccad/strength.py) records both demands, plus a rigid tipping comparison and the friction needed to avoid sliding. The push is a demonstration assumption.

| Walnut stand | Mass | Sag at 6.3 kg | Sag at 9.45 kg | Sag at 12.6 kg | Required load |
|---|---:|---:|---:|---:|---:|
| [19 mm stock](../examples/strength/results/nominal.zip) | 1.942 kg | 0.463 mm | 0.667 mm | 0.870 mm | 6.3 kg |
| [22 mm stock](../examples/strength/results/double.zip) | 2.243 kg | 0.269 mm | 0.385 mm | 0.501 mm | 12.6 kg |

Both meet the original 0.6 mm target at nominal payload. Requiring that target at twice the static payload changes the chosen stock. It adds about 301 g. The factor multiplies the centered payload only. These are calculated service loads. Neither is a failure load.

On the 19 mm stand at 6.3 kg the reduced-section calculation predicts 1.35 MPa bending, 0.0188 MPa longitudinal shear and 0.00990 MPa average seat pressure. The separate 20 N push needs at least 0.2474 static friction in this model and produces 0.00263 MPa average shear if both full seat roofs share the push. Real glue joints can peel or rack. Bond area, grade, moisture, friction and long-term behavior need measurements.

Use the [Studio brief](../examples/stand/studio.json) with `"loads": {"payload_factor": 2, "push_n": 20}` inside `requirement`. `loads` also accepts `max_bending_mpa`, `max_deck_shear_mpa`, `max_seat_bearing_mpa`, `max_mean_bond_shear_mpa` and `min_static_friction`. The push acts toward the front at deck level with the original display load. A nonzero push enables the overturning check. Supply the friction value to enforce a sliding check. The three default vertical cases in `stress.json` are diagnostic unless required.

Outpace measures the exported stand and uses a simply supported rectangular beam over the support centerlines. It assumes the reduced thickness above a dado across the span, full nominal stock weight over that span and no overhang loads. It checks equilibrium and deflection independently with 20 beam elements. Nominal bending uses `6M/(b h²)` and peak rectangular-section shear uses `1.5V/(b h)`. See the [USDA structural equations](https://research.fs.usda.gov/download/treesearch/37423.pdf#page=4). [Clear wood averages, Table 5–3a](https://www.fpl.fs.usda.gov/documnts/fplgtr/fplgtr190/chapter_05.pdf#page=4) are informational. The service never turns those averages into allowables. Actual [stress grades and design properties](https://research.fs.usda.gov/treesearch/62252) require separate verification.

## Reproduce

Run after [installation](revisions.md). The first command regenerates the six example packages. The second replays the selected plate from a trusted local package.

```sh
uv run --locked --extra fea python -m examples.strength_runs
unzip -q examples/strength/results/loss-4.zip -d .tools/replay-loss
uv run --locked --extra fea python -m mccad.plane .tools/replay-loss
```

Inspect `decision.json`, `stress.json` or `joints.json` before using the STEP and drawings. Physical testing, supplier verification and manufacturing release remain open.
