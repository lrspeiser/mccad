# Can the parts move through the whole path?

[Watch the assembly, collision and laptop study](../examples/milestones/07-motion.mp4) · [Measured results](../examples/access/results/comparison.json) · [Replay client](../examples/access_runs.py)

An agent can either specify a functional opening for a new cover or analyze a joint on a saved design. Both paths reopen the STEP geometry, export three assembly poses, and simulate the moving mass. A pose that looks right can still hide a collision.

## The Studio Display study

The [upright study](stand.md) measured projected separation between two screens. This additional experiment asks whether the lid can travel through an assumed 115° opening with 5 mm of physical separation from the equipment behind it.

The client reuses the [winning walnut stand](../examples/stand/results/winner.zip) and places the same simplified pedestal, display, glass, lid and screen in its editable feature graph. It tries hinge offsets in 5 mm steps from the front of the stand. An axis along negative X rotates the initially horizontal lid about an assumed hinge 16.8 mm above the desk. The two moving solids reach the original upright envelope at 90°. All fixed stand and display solids participate.

| Hinge offset | Result | Evidence |
|---|---|---|
| 50 mm | Lid crosses deck at 115°. | [Blocked package](../examples/access/results/laptop-50.zip) |
| 55, 60, 65, 70 mm | Still intersects the deck. | [Trials with common volume](../examples/access/results/comparison.json) |
| 75 mm | 3.23 mm endpoint gap, below the 5 mm target. | No overlap. Still rejected. |
| 80 mm | First tested offset meeting the target. | [Clear package](../examples/access/results/laptop-80.zip) with 7.76 mm endpoint separation and a 5.38 mm lower bound over travel. |

These are illustrative layout constraints. Angle, axis, bezels and thickness need measurement. The laptop base is a presentation aid outside this check. Moving mass is normalized to one kilogram and fixed device masses are placeholders. Do not interpret the simulation as an Apple hinge specification. The test covers rigid envelopes at nominal positions. The separate [strength study](strength.md) covers stand loading. Neither models viewing position, tilt, cables, hinge limits or actual device tolerances.

## Design a service cover

Submit a [lab opening](../examples/access/lab.json) or [robot opening](../examples/access/robot.json) to `design_synthesize` or `POST /v2/synthesize`. Use `clear_aperture.v1` with clear dimensions, material, minimum gauge, mass budget, minimum gap and reserved rectangular columns. Coordinates are millimetres relative to the opening's lower-left corner. Columns begin at the frame's top. The frame extends 32 mm beyond the opening. Optional `duration_s` and `max_ideal_torque_nm` constrain a prescribed move.

Outpace tries four pivot locations, both 90° directions and the available gauges. The screen checks sheet capacity, joint stack, aperture, mass and both endpoint clearances. Rankings favor mass, then swept bounding area and then stable generation order. The solver builds finalists in parallel, verifies the off-the-shelf M4 stack and custom sleeve, and checks the complete arc of the rectangular leaf against each column. A conservative separating projection can reject a close diagonal clearance. Only full interval coverage is accepted.

| Package | Search | Result |
|---|---|---|
| [Lab cover](../examples/access/results/lab.zip) | 6 of 16 passed endpoint screening | 120 × 70 mm opening, aluminum, 292.63 g, −90° turn, 5 mm clear of the open aperture. |
| [Robot cover](../examples/access/results/robot.zip) | 3 of 16 passed endpoint screening | 78 × 56 mm opening, polycarbonate, 89.64 g, +90° turn, 5 mm clear of the open aperture. |

The control omitted the rack. With the rack added, the former winner still cleared it by 22 mm closed and 44 mm open. At +45° the CAD intersection measured 857.25 mm³. The opposite turn passed. Both candidates use the same closed parts. The design difference is the required travel direction, recorded in the decision, motion case and mechanism files. A closed STEP alone cannot convey this choice. A real mechanism would need direction control or stops.

The specialist check inspects the sleeve, bore, fixed material inside the rotating slab, screw protrusion, washers and axial positions. The nominal bearing has 0.25 mm radial gap and 0.30 mm end play. Ideal concentric rotation permits the intended support contact. A loose pin can tilt, rub or bind. The solver does not model that behavior. Both packages include a [buy list](../examples/access/results/lab-buy.csv), [make list](../examples/access/results/lab-make.csv), two DXFs, six unique part STEPs and eight positioned solids. They assume flush host attachment. The sleeve, labor and mounting hardware remain unpriced. Stops, seals, strength, friction and wear need engineering review.

## Analyze an existing assembly

Use [the transport example](../examples/access/slide.json). Write its `write` object through `revision_write`, then call `design_motion` with the returned revision and its `motion` object. MCP wraps requests in `request`. HTTP accepts the bare object at `POST /v2/motion`. The Python equivalent is executable after [installation](revisions.md).

```sh
uv run --locked --extra motion python - <<'PY'
import json
from pathlib import Path
from mccad.revisions import Write, commit
from mccad.travel import Travel, analyze
data = json.loads(Path("examples/access/slide.json").read_text())
record = commit(Write.model_validate(data["write"]))
bundle = analyze(Travel(project="transport", revision=record["revision"], motion=data["motion"]))
print(bundle["motion"], sorted(bundle["sha256"]))
PY
```

Specify either `frame`, including all nested descendants, or `moving` with a list of occurrence IDs. Use a unit axis in assembly coordinates and signed travel. A slide uses `travel_mm`. A hinge uses `pivot_mm` and `travel_deg`. Optional `keepouts` have a name, minimum corner `origin_mm` and three dimensions `size_mm`. All cross-group pairs and external keepouts require the positive `clearance_mm`. Internal contacts may touch without overlapping. Use a separate bearing model for sliding contact or mating axes. The generic path has no contact exclusions.

The [slide package](../examples/access/results/slide.zip) illustrates a failure that three STEP poses miss. The sensor on a nested frame intersects the guard by 33 mm³ at 18.75 mm along a 100 mm translation. All three snapshots at 0, 50 and 100 mm are clear. The result contains `motion.status = blocked`, a pair, a position and a common volume. `unresolved` means the verifier did not establish separation. Diagnostic packages are available for inspection in both cases. Analysis leaves the revision head unchanged.

### Evidence between samples

[The worker](../mccad/travel_check.py) reimports the parts and checks world placements against the assembly. It measures separation between moving solids and stationary geometry at the endpoints and the midpoint of each interval. Over an interval of length L a sliding point moves at most L/2 from its midpoint. Over an angle θ in radians a rotating point moves at most `2r sin(|θ|/4)`. The greatest distance from any corner of the starting bounding box to the axis bounds r.

Subtract that displacement and a numerical reserve of 0.000001 mm from the midpoint distance. If the result meets the target the whole interval passes. Otherwise the worker bisects, reports a measured violation or stops as unresolved at the depth or 4,096-query limit. Numerical kernel tolerance is separate from manufacturing allowance. The result is conditional on the supplied rigid solids, single joint and CAD distance calculations.

### Rebuild and replay

```sh
uv run --locked --extra motion python -m examples.access_runs
unzip -q examples/access/results/lab.zip -d .tools/replay-motion
uv run --locked --extra motion python -m mccad.dynamics .tools/replay-motion
```

Run simulation on trusted local packages. The [rigid-body exporter](../mccad/dynamics.py) uses the moving solids' measured volume, configured density, center and inertia with parallel-axis terms. The [MJCF mechanism](https://mujoco.readthedocs.io/en/stable/XMLreference.html) uses SI units. Mesh contacts are disabled. Clearance comes from the CAD checks. [MuJoCo inverse dynamics](https://mujoco.readthedocs.io/en/stable/APIreference/APIfunctions.html#mj-inverse) evaluates a prescribed quintic trajectory at 203 times. The worker independently checks gravity and inertial effort, feeds the ideal drive back into forward dynamics and compares three simulated centers against reopened STEP poses.

Inspect `assembly.step`, `half.step`, `open.step`, `motion.json`, `rigid.json`, `mechanism.xml`, `trajectory.csv` and `dynamics.json`. The peak is a sampled ideal effort. The lab cover takes 0.0144 N·m in the one-second ideal move. Halving the time quadruples inertial demand about its vertical axis. This model omits friction, backlash, impact, servo tracking and actuator sizing margin.
