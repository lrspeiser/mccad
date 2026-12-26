# Continuous native motion

Outpace checks coordinated rigid motion on an accepted native assembly revision. In the replay, the sensor guard clears at both ends but hits its stop halfway through simultaneous hinge and slider travel. Moving one connector repairs the same path. [Watch the 22-second replay](../examples/milestones/26-native-motion.mp4) · [Download STEP and evidence](../examples/sensor-guard-motion.zip)

| Operation | MCP | HTTP |
|---|---|---|
| Identify checked occurrences and resolve native joint limits | `motion_case_plan` | `POST /v2/motion/plan` |
| Bound continuous clearance and publish solved poses | `motion_run` | `POST /v2/motion/run` |

Run the complete worked example with Python from the checkout after building the Rust compiler.

```sh
cargo build --locked --release
python -m examples.native_motion /tmp/mccad-native-motion-example
```

A case pins the project, branch and revision. Each track supplies a value at every timestamp. Angular coordinates use degrees, and axial or planar offsets use millimetres. Positions interpolate linearly between timestamps. Omitted coordinates keep the value from the pinned revision. The defaults check every pair whose occurrences have different moving ancestry, with a minimum gap of 0.25 mm. For a targeted check, send named `pairs` and a positive `minimum_mm` per pair. A case can include up to 16 tracks, 16 timestamps and 256 pairs.

```json
{
  "project": "sensor-guard",
  "revision": "<accepted SHA-256 revision>",
  "times_s": [0, 2],
  "tracks": [
    {"mate": "guard_hinge", "axis": "angle", "values": [0, 90]},
    {"mate": "sensor_slide", "axis": "axial", "values": [2, 7]}
  ],
  "clearance_mm": 0.25
}
```

The Rust mate solver evaluates each pose using the authored connector frames. The geometry worker reopens the part and assembly STEP files in OCCT. It subtracts a bound on how far the two solids can move away from the evaluated midpoint, after factoring out shared rigid motion. It subdivides any interval whose bound falls below the required clearance. The certificate lists the lower gap for each covered interval. The tightest sample records the smallest evaluated distance. Run status describes the scope in the report.

| Status | Result |
|---|---|
| `clear` | The interval bounds meet the required gaps over the full declared path for all checked pairs. |
| `blocked` | A solved pose has a clearance violation. The witness identifies the time, occurrences, joint coordinates and common solid volume. |
| `unresolved` | The distance query or subdivision limit was reached with an interval still open. |

Every run publishes `motion-case.json`, `motion.json`, `motion-frames.json`, `motion-end.step` and `motion-witness.step`, along with the original revision bundle. On a clear or unresolved run, the witness STEP contains the tightest evaluated pose. The engine reopens both posed STEP files and checks them against the expected solids before publishing. Review the frames in the Mac **Motion** inspector or fetch the files using `artifact_read`.

This first pass covers the supported rigid, directed mate graph. A fixed witness across independently moving chains requires closed-loop solving. Dynamics, contact forces, deformation, tolerance stacks, imported STEP mate authoring and clearance to external keep-outs are separate work. The imported-assembly `assembly_sweep` hook already supports explicit swept keep-out checks.
