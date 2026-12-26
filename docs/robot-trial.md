# Design and revise a robot with an agent

Outpace's first from-scratch robot workflow builds a WCP X2 cargo robot from a typed brief. It sizes a fitted swerve chassis and custom payload platform, then generates the CAD, manufacturing drawings, purchase list and evidence together. The agent turns the user's words into the brief. The CAD and engineering workers execute that brief.

## Try it locally

Install Outpace and build its Rust compiler using the [setup guide](revisions.md#install). Run the example through a real MCP client with the supplied design brief. Use the optional pinned vendor STEP for the complete four-module assembly. The example can submit a second revision that asks for a stiffer deck.

```sh
uv run --locked python -m mccad.wcp
uv run --locked python -m examples.robot_trial --detailed --revise
```

The results go under `out/robot-trial`. Each revision has a ZIP and individual viewer and shop files. Running without `--detailed` works offline using the chassis and payload solids. [Example request](../examples/robot-trial/practice.json)

| File | Use |
|---|---|
| `robot.glb` | Orbit and inspect the named geometry in a glTF viewer or Blender |
| `drivetrain.step` | Open the detailed robot in CAD when the vendor model is installed |
| `assembly.step` | Open the Outpace-built chassis, equipment envelopes and cargo platform |
| `cargo_deck.dxf`, `shop.pdf`, `cargo-post.pdf` | Review the cut profiles and the four turned and tapped posts |
| `buy.csv`, `make.csv`, `drill.csv` | Review supplier lines, cuts and holes |
| `wiring.csv`, `can.csv`, `drive.json` | Hand off the planned harness and nominal drivetrain interfaces |
| `payload-check.json`, `vendor-fit.json`, `decision.json` | See what passed, what drove selection and the assumptions for each check |

For your own brief, tell the agent the task, allowed footprint, payload dimensions and mass, maximum height and how stiff the platform needs to be. You can start with this prompt.

> Design a WCP X2 cargo robot for a 240 × 160 × 110 mm, 4 kg case. Fit within a 27 × 28 in bare frame. Keep the loaded robot below 455 mm and show the lightest deck that stays below 0.85 mm modeled sag. Give me a 3D view, STEP, drawings and a purchase list.

The MCP tool is `design_synthesize`. On HTTP, post the same typed request to `/v2/synthesize`. The supported cargo robot kind is `swerve_robot.v1`. The search compares frame sizes in half-inch steps from the optional `min_width_in` and `min_depth_in` bounds, 26 in by default, to the `width_in` and `depth_in` caps. It also compares rail walls, plate thicknesses, post heights and anchor spacings. Set `screen_only` to compare the modeled choices before building CAD. Set `parallel_trials` to verify two or three ranked finalists in a batch. [OpenAPI schema](openapi.json)

## Look at the design, then ask for a change

Open `robot.glb` or the STEP and tell your agent what you want changed. Name the project and revision, and describe the part or requirement you saw. The robot trial used this change request.

> Keep that chassis and cargo envelope. Tighten the platform sag requirement to 0.35 mm under the same load. Show me the new design and what changed.

The agent calls `revision_read` to get the active revision or opens the specific revision you named. It submits the revised brief with the original revision's SHA in `base`. A passing design returns a new revision and signed artifact handle. The older design is still available for comparison. Get artifacts with `artifact_read` or `POST /v2/artifact`, walking the returned offsets for large files. The exact BREP and the review GLB travel together, with checksums. [Revisions and artifact access](revisions.md)

## Recorded trial

Both requests screened 810 combinations. The selected frame was 26 × 26 in. Both chassis STEP exports reopened with 212 solids and zero nominal part interference. The tightened sag requirement changed the deck and the stock line. The chassis, controls and cargo interface matched the original brief. Both ZIPs include the viewer file. [Watch the 24-second milestone](../examples/milestones/17-robot-trial.mp4) · [First design](../examples/robot-trial/results/first-design.zip) · [Stiffer platform](../examples/robot-trial/results/stiffer-platform.zip) · [Verified comparison](../examples/robot-trial/results/comparison.json)

| Metric | First design | Stiffer platform |
|---|---:|---:|
| Deck thickness | 4.763 mm | 6.350 mm |
| Predicted deck sag under the requested 2g vertical load | 0.495 mm | 0.209 mm |
| Loaded mass estimate including catalog modules and motors | 37.25 kg | 37.50 kg |

The modeled cargo is a reference envelope. The package covers solids, nominal mounting positions, clearance and simplified load calculations. Retention, fatigue, harness, motion under power, impacts and event compliance still require hardware and rule review.
