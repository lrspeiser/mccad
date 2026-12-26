# What changes when the intakes actually move?

**Test the existing 971 mechanism first.** A few degrees can move its upper wheel from above the piece to well into contact. The two swaps that looked interesting in the [earlier layout study](reefscape.md) both have long unsupported transitions. The first also puts the intake too high. Neither swap is ready to build.

[Watch both intakes deploy](../examples/milestones/75-intake-deployment.mp4) · [Watch both mounted swaps](../examples/milestones/76-hybrid-mounts.mp4) · [See the roller and passage checks](../examples/milestones/77-coral-handoff.mp4) · [Watch the mount revision](../examples/milestones/78-mount-revision.mp4) · [Get the traces and mount STEPs](../examples/intake-motion.zip) · [Film a prototype](filming-mechanisms.md)

The 0.19.17 development preview adds four workspace tools. The public Mac installer predates these changes. The first two videos animate cropped meshes of the released robots. They omit small hardware, and the first counts only the primary moving subsets. The calculation includes 73 moving occurrences on 971 and 194 on 2046. The third video plots modeled roller envelopes and a forced test path. Its timing is for explanation.

## Could we have predicted trouble on 971?

We could have flagged **sensitivity to reach, return travel and stow clearance**. The records do not establish which failures happened in a match. We knew about the reported difficulty in advance. [Initial hypotheses](intake-predictions.md) were written after the first CAD run and before consulting team notes on the secondary roller. This exercise cannot establish blind predictive accuracy.

- **Reach.** At −16° relative to the STEP pose, a floor tube misses the outer wheel envelope by 21.7 mm. At −20° the overlap is 6.6 mm. That 28.3 mm change could make pickup sensitive to chassis pitch, stop error and wear. For the assumed 3 mm floor clearance and 5 mm engagement thresholds, the integer samples that meet both run from −26° through −20°. These offsets borrow ideas from the team's [controller settings](https://github.com/frc971/971-robot-2025/blob/8fccd6a5aca54e747c12f3498ddb33aad6d3d9d9/src/main/java/frc/robot/Constants.java#L407-L504). We have no transform from encoder zero to the exported pose.
- **Compliance.** The modeled cores leave 121.8 mm for a 114.3 mm pipe. At full wheel radius, the combined profiles intrude by 40.2 mm. The front roller can rotate around a second axis. We used bushing occurrences 1.2.106.12 and 1.2.106.40 and 19 carried occurrences to test openings from 0° to 20°. At 8° the intrusion falls to 20.0 mm with no new sampled contact pair. But with the rocker stuck there at the −20° stop, the tip would be 14.7 mm above the piece. Film opening and recovery separately. Check tension, travel, belt behavior and reset time over several successive pieces before changing the spring. No measured force law or wheel phase was available.
- **Stow.** In the +102° to −20° test, five pairs contacted, four with positive solid overlap at a sampled witness. They include the front roller and base V tube. Changing to +86° through −23° cleared those pairs at 1° intervals across 110 poses. That candidate has 19.3 mm floor clearance and 27.7 mm engagement. Check start dimensions, zero, structural flex and coordinated motion before using these offsets.
- **Source quality.** WCP-0941 occurrences 1.2.53 and 1.2.106.49 share about 105,218 mm³ of solid volume. Resolve the duplicated envelope in CAD. It cannot by itself diagnose a physical fault. The [source validity audit](reefscape.md#inputs-and-choices) applies throughout. In particular, 163 occurrences without triangles on the 971 host cannot appear in the GLB. The STEP writer preserves occurrence placement separately.

## Parents and mounted swaps

Host first. Engagement is positive when the upper envelope reaches below the top of a floor piece. Span is the distance between the assumed guide exit and inlet. It does not measure traction or unsupported flight. The 80 mm span and 25 mm profile relief thresholds are explicit study assumptions.

| Host / intake | Stop | Minimum moving height at stop | Engagement | Span | Review first |
|---|---:|---:|---:|---:|---|
| 971 / 971 | −20° | 35.2 mm | +6.6 mm | 34.9 mm | Return travel, stow contacts, receiver registration |
| 2046 / 2046 | 0° | 4.4 mm | +10.2 mm | 84.9 mm | Three contacts with bumper fabric in the last 4°, narrow floor margin |
| 971 / 2046 | 0° | 54.4 mm | −39.8 mm | 205.1 mm | Raised intake misses, a deeper stop hits the joint |
| 2046 / 971 | −20° | 35.2 mm | +6.6 mm | 390.3 mm | Crosswise test path encounters the pivot axle, add a transfer stage |

On 971 with the 2046 intake, the 1° sweep found contact with both standoffs beginning at −5°. At −6° the representative intersections were about 29 mm³ per side. Reaching the 5 mm margin takes about −7°. At −8° both plates overlap the standoffs by about 102 mm³ each. A stop change alone is insufficient.

**The revised bridge recovers reach.** In run `remount`, Outpace rebuilt both bridges for `swap-1-490`, moving the module 80 mm farther forward and 30 mm lower than the initial proposal. The bridge pair now weighs an estimated 0.864 kg. At −3° there is 10.5 mm of engagement and 8.2 mm of floor clearance. No new pairs were detected across 80 samples. The guide-to-inlet distance increased to 285.9 mm. Only one of the 21 tested integer stops met the floor and engagement thresholds. Prototype a supported transition and check sensitivity before selecting this layout.

The 2046 roller approximation also produces a 104.1 mm rigid gap. Check actual axial overlap of the segmented rollers, piece orientation and movable axes before interpreting this as binding. The 2046 host exceeds the chosen 950 mm study width with the supplied parts. This is not a rules decision.

### How the checks work

1. Start with the [two original STEP digests and reference frames](reefscape.md#inputs-and-choices). Identify two coaxial lateral references, the moving group, upper and lower axes and receiver. The examples use an assumed 76° stow for 2046. The file shows the deployed pose. Moving groups and their sign conventions are explicit in [the example](../examples/intake_motion.py).
2. Recompute bounds at each pose, narrow likely pairs using triangle intersections, then use OCCT solid intersections at up to eight representative pairs per zone. A zero volume can mean touching. Unsampled motion, contained solids, missing surfaces and tolerances can escape detection. Always inspect persistent joint contacts separately. The summary excludes continuously contacting joint pairs from the motion blocker count. Host, mount and receiver hits remain visible. Mounts receive static solid checks too.
3. For 971's receiver, re-pose the wrist group separately at the deployed endpoint using an assumed datum and direction. The elevator and remaining arm do not follow it. The 2046 indexer stays as supplied. Neither a coordinated pickup sequence nor a mechanically connected replacement arm has been established.
4. Move a hollow 114.3 × 301.625 mm cylinder with 101.6 mm bore through the centerline at no more than 10 mm spacing, both transverse and end-first. See the [FIRST game manual](https://firstfrc.blob.core.windows.net/frc2025/Manual/HTML/2025GameManual.htm) for the nominal outside dimensions. The guide endpoints are inputs. The piece has no yaw search, contact response, friction or powered roller drive. Reports include expected contacts. A forced path through an obstacle is a diagnostic probe. Contact does not prove a jam.
5. Rerun the shared drive and field routine with the deployed envelope and estimated mount mass. Each base case passed 75 of 75 drive perturbations under the original assumed inputs. MuJoCo and SciPy cross-check the drive, and ngspice replays the electrical load. They do not supply intake contact dynamics. The fixed and retargeted routes credit only the preload in all four cases because the mechanical gates withhold ground pickup. The conditional retargeted run assumes perfect pickup and transfer and gives all four three L1 drops. Neither score is a forecast. The earlier apparent swap advantage disappears under these checks.

### Mount evidence

The deployed STEP exports reopened with 2,899 and 3,261 occurrence placements verified, respectively, for 971 / 2046 and 2046 / 971. The compact download contains six distinct bracket files in `971-2046`, `2046-971` and `remount`. Repeated stop tests also include copies of their brackets. The two original swaps have two independent bridge solids each. The first pair is about 0.719 kg, the second about 0.628 kg assuming 2,700 kg/m³. Each bridge uses two holes per end matched to existing circular edges within 0.25 mm. The STEP round trip checks one valid solid, volume and four 5.3 mm bores. No static interference was found at the tested interfaces or new moving contacts with the bridges. The first pair requires replacement of four existing bolts. Hardware stack heights, bolt access, preload, stiffness, fatigue, shock and manufacturability remain open. The earlier surrogate rail FEA does not validate these shaped brackets.

## Run from an agent

| MCP tool | HTTP POST | Result |
|---|---|---|
| `robot_articulate` | `/v2/robots/articulate` | Supply a signed fleet study, candidate, hinge, receiver and optional interfaces. Returns a signed evidence handle and summary. |
| `robot_motion_pose` | `/v2/robots/motion/pose` | Supply a motion handle, zero-based frame and format `glb`, `step` or `both`. Optional `rocker_sample` applies to the deployed frame. STEP reopens and checks identities and placements. |
| `robot_motion_compare` | `/v2/robots/motion/compare` | Supply two to twelve distinct motion handles from one fleet with matching piece dimensions and thresholds. |
| `robot_video_review` | `/v2/robots/video/review` | [Supply frame annotations](filming-mechanisms.md) and optional side calibration. Hidden attempts remain unknown. |

Use workspace MCP with the argument `request` or send its contents as the HTTP body. Start from the [fleet setup](reefscape.md#use-through-mcp-and-http) to install both files and generate the private study receipt. All runs are review only. In a Mac MCP session, use `desktop_present` on a signed GLB bundle and highlight occurrence IDs such as `bridge-1`. The project-scoped chat does not open arbitrary fleet data.

```sh
uv run --extra arena python -m examples.intake_motion "$MCCAD_OUT"
uv run --extra arena python -m examples.intake_motion "$MCCAD_OUT" --step 971-2046 2046-971
uv run --extra arena python -m examples.intake_report "$MCCAD_OUT" intake-motion.zip
uv run --extra vision python -m examples.intake_replay intake-motion.zip handoff.mp4
```

The first three commands accept `--exe "/path/to/McCAD Motion.app/Contents/MacOS/McCAD"` for the desktop server. The renderer uses Pillow, ffmpeg and Arial or DejaVu Sans. The compact download omits full robot geometry, private handles and recordings. It includes the individual interface STEPs, input selections and signed-run data read back via `artifact_read`. Read `comparison.json`, then the relevant `summary.json`. Use `motion.json` to map contact pairs to frames and `handoff.json` for paths, sensitivity and secondary motion. `candidate.json` records the earlier static screen. Keep the source workspace and its receipts to regenerate full poses.
