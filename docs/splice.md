# How much does a missing fastener matter?

[Watch the 32-second demo](../examples/milestones/08-splice.mp4) · [Robot brief](../examples/splice/robot.json) · [Duct brief](../examples/splice/duct.json) · [Computed results](../examples/splice/results/comparison.json) · [Tests](../tests/test_splice.py)

A robot panel carries a force of 450 N to the right and 120 N downward in the plane of the sheet. With four rivets, the most heavily loaded one carries **231.6 N**. Take out the lower-left rivet while leaving its holes in both plates. The highest load rises to **421.1 N**, about 82% higher. It moves to the lower-right rivet. Simply dividing the applied force by the remaining fastener count would miss this effect.

These are static predictions for a specific load and support arrangement. They quantify the consequence of losing a connection. There is no estimate of how often a connection will fail.

![The selected design with numbered rivets, a circular tool exclusion zone and dimensions in mm](../examples/splice/results/robot-layout.svg)

## How the requirement changed the CAD

Both robot loads act separately along the left edge. The second case is 210 N upward. The right edge is fixed. The span stays at 220 mm and the width at 86 mm. The user supplies 2 mm 6061-T6 sheet. Outpace selects 3.175 mm lower stock and [POP AD64ABS blind rivets](https://www.olander.com/items/AD64ABS).

| Design and downloadable package | Required cases | Target ratio | Rivets | Overlap | Modeled mass | Peak demand | Computed ratio |
|---|---|---:|---:|---:|---:|---:|---:|
| [Light pair](../examples/splice/results/pair.zip) | Intact | 2.50 | 2 | 24 mm | 148.14 g | 436.8 N | 3.207 |
| [Redundant joint](../examples/splice/results/redundant.zip) | Intact and each single loss | 2.50 | 4 | 40 mm | 159.29 g | 425.4 N | 3.294 |
| [Wider spacing](../examples/splice/results/robot.zip) | Intact and each single loss | 3.30 | 4 | 44 mm | 161.70 g | 421.1 N | 3.327 |

The ratio divides catalog single-shear strength by the largest modeled force on one fastener. The solver uses the largest result across the quick estimate and both finite-element meshes. The [POP catalog, page 14](https://www.stanleyengineeredfastening.com/-/media/Web/SEF/Resources/Docs/POP/POP-Rivet-Catalog.pdf#page=14) lists 1,401 N for this rivet. **The example thresholds are chosen inputs.** We chose 3.30 to demonstrate rejection after a more detailed calculation. It is not a prescribed safety factor or a rating for the assembled joint.

The stricter brief left 14 of 14,240 combinations after screening. The leading 40 mm design initially predicted 415.9 N. The elastic model raised this to 425.4 N, missing the target. Increasing horizontal spacing from 18 to 22 mm reduced demand enough to pass. This small difference needs experimental confirmation. The selected design reached 27.06 MPa sampled plate stress and 0.0852 mm maximum loaded-edge motion over all cases.

[Purchase list](../examples/splice/results/robot-buy.csv) · [Cut list](../examples/splice/results/robot-make.csv) · [Drill coordinates](../examples/splice/results/robot-drill.csv)

## Same solver for a duct panel

A 160 × 64 mm seam has thinner upper stock, a single in-plane load of (340, 55) N, 8 mm behind the sheet and no single-loss requirement. The solver selects three [AD43ABS rivets](https://www.olander.com/items/AD43ABS) in a triangle with 24 mm of overlap. For twelve seams the list calls for 36 rivets and one lower sheet. The model needs 7.234 mm behind this stack before setting. Allowing only 7 mm leaves zero feasible trials out of 15,040. The service returns `no_screen_match` and creates no revision. Other catalogs, tools or layouts might work. The case does not evaluate leakage or pressure.

[Layout](../examples/splice/results/duct-layout.svg) · [Purchase list](../examples/splice/results/duct-buy.csv) · [STEP and analysis](../examples/splice/results/duct.zip)

## What the solver checks

1. **Selection.** [Search code](../mccad/patterns.py) enumerates two to six fasteners, eight pattern families, overlap in 4 mm increments, two lower sheet gauges and [ten catalog records](../mccad/rivets.py). Requiring survival of a single loss leaves at least two active connections. The [eccentric group calculation](https://engineeringlibrary.org/reference/loads-on-fastener-groups-nasa-design-manual) combines the direct force and the reaction to the moment about the active group center. Each point has equal stiffness. Surviving candidates rank by modeled mass, count, estimated shear utilization and overlap in that order.
2. **Fit.** [Stack and pattern checks](../mccad/splice.py) use the inch limits in the catalog, converted at 25.4 mm per inch. Both thickness tolerances contribute to grip. Both diameter limits must fit the hole specification. Radial mismatch must fit the smallest hole around the largest modeled body. The edge rule reserves twice the larger of nominal and maximum body diameter after position errors. The model checks pitch, nose clearance, circular tool exclusions and rear access using [nominal blind-side projection](https://www.stanleyengineeredfastening.com/-/media/Web/SEF/Resources/Docs/POP/POP-Rivet-Catalog.pdf#page=11), the thinnest stack and the requested allowance. The edge rule and allowances are design assumptions.
3. **Solid geometry.** Each plate starts as a blank. Cylindrical cuts make the holes. The rivet has a cylindrical body and head envelope at nominal reach before setting. [Readback](../mccad/splice_check.py) checks exported parts, assembly, centers, bores, seat, interference, tool space and DXFs. The pull stem and formed tail are omitted. The solid volume at 2,700 kg/m³ is a mass estimate. The buy list assumes upper stock on hand, leaves rivet pricing open and includes a reference sheet price. Check actual lot, pack sizes, installation tooling and quote.
4. **Elastic response.** [The solver](../mccad/splice_fea.py) remeshes the two plate STEP files separately with Gmsh. Quadratic triangles use linear plane stress with Young’s modulus 68,900 MPa and Poisson’s ratio 0.33. Mean in-plane translations at each pair of holes are tied using Lagrange multipliers. Each tie transfers a force without a local couple. Releasing the tie leaves the holes intact. The left-edge traction is uniform. The solver checks equilibrium, work versus strain energy and constraint residuals. For the final robot case, two loads × five connection states × two mesh resolutions give 20 solutions.
5. **Decision.** The solver checks sampled von Mises stress, maximum loaded-edge motion, shear ratio and nominal bearing. Bearing divides peak force by minimum shank diameter times minimum upper thickness. The upper sheet is always the thinner or equal sheet in this domain. Each case must agree to within 5% between meshes for motion and peak rivet force. In the final example the maximum differences were 0.024% and 0.020% respectively. This test does not establish convergence of local contact stresses.

**Limits.** The model omits slip, clearance take-up, friction, preload, local bearing contact, out-of-plane bending, pull-through, peel, edge tear-out, fatigue, setting damage and corrosion. [Bedair and Eastaugh](https://doi.org/10.1016/j.tws.2007.03.001) describe how secondary bending changes lap-joint stresses. Physical validation should compare measured dimensions, load sharing, force versus displacement and actual failure modes on representative samples. Outpace keeps `hardware_qualified` false. [Threaded fastener studies](strength.md) have separate assumptions. Rivet data never supply an M4 screw rating.

## Run from an agent

Follow [installation and authentication](revisions.md). Supply the [robot JSON](../examples/splice/robot.json) as the body of `POST /v2/synthesize` or wrap it under `request` for `design_synthesize`. Use a fresh project or send the current revision as `base`. The example runs two finalists in parallel and decides in score order. To preview the trade space without building, set `screen_only` to true at the top level. Read `blind_rivets` via `GET /v2/catalog` or `equipment_catalog`.

```sh
cargo build --locked --release
uv run --locked --extra fea python -m mccad.mcp
```

For HTTP use `mccad.http` with the same extra. For an optional Apple GPU cross-check use `--extra fea --extra metal` and set `requirement.backend` to `"metal"`. MLX batches the point model and compares each layout's peak against NumPy. CPU double precision decides. The published cases use CPU.

### Inspect one build

The [inspection endpoint](../mccad/inspection.py) accepts readings and absolute error bounds in mm. It authenticates the local build's inspection plan, which names the SHA-256 of the assembly STEP. Read the identifiers from `inspection.csv`. Measure both layers in the **same clamped assembly frame** from the lower-left corner of the upper blank. The separate local origins on the drill sheet are for machining.

Send a request like this to `POST /v2/inspect` with the handle returned by synthesis. For `design_inspect` wrap the object under `request`. Published archives carry no live handle. This partial example will report `incomplete`.

```json
{
  "handle": "<bundle.handle>",
  "basis": "simulated",
  "sample": "demo",
  "readings": {
    "upper_0_x": {"mm": 99.0, "uncertainty_mm": 0.001}
  }
}
```

The [complete client](../examples/splice_runs.py) supplies synthetic readings with ±0.001 mm error bounds. The checker propagates the intervals through thickness, diameter, center position, layer mismatch and grip tests. With a 0.010 mm mismatch limit, nominal readings are within limits, moving one lower hole by 0.080 mm fails, and moving it by 0.010 mm leaves the result uncertain. Omitting a thickness makes the set incomplete. A definite violation takes priority over missing readings. The caller declares whether a sample is physical or simulated. The program cannot establish its origin.

[All four simulated reports](../examples/splice/results/inspection-simulated.json)

### Reproduce the engineering study

The first command regenerates the four packages and the no-match case using a temporary ledger. The remaining commands replay only the chosen robot joint in a fresh directory. The replay needs the two panel STEP files and `splice.json`, which supplies dimensions, boundary conditions, stock and file digests.

```sh
uv run --locked --extra fea python -m examples.splice_runs
replay_dir=$(mktemp -d)
unzip -q examples/splice/results/robot.zip part-upper.step part-lower.step splice.json -d "$replay_dir"
uv run --locked --extra fea python -m mccad.splice_fea "$replay_dir"
```

In `elastic.json`, `removed: -1` denotes an intact joint. Other integers match the IDs in `drill.csv`. The file gives force vectors on the upper sheet, reactions at the fixed edge, peak stress, motion and numerical residuals for each case on each mesh. In `fields.npz`, `upper_0_0_vm_mpa` holds fine-mesh element stresses for load zero with rivet zero released. Use `upper_xy` and `upper_triangles` for the coordinates and connectivity. The [film guide](milestones.md) shows how to reproduce the visualization.
