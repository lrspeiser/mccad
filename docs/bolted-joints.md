# Static bolted joint checks

Outpace checks a bolted joint against a pinned native assembly revision or an export with checked STEP readback. It measures the modeled fit, calculates static bolt loads, and repeats the checks with named bolts missing or with reduced retained clamp. Each conclusion traces to the selected occurrences, load case, and supplied capacity inputs. [Watch the fixture replay](../examples/milestones/28-bolt-joint.mp4) · [Download the STEP and three comparison reports](../examples/inspection-rail-joint.zip)

| Operation | MCP | HTTP |
|---|---|---|
| Review fit, intact and degraded load cases, and signed evidence | `joint_check` | `POST /v2/analysis/joint` |

The example starts with four M4-size bolts. The intact group screens within the supplied slip limit. Losing one bolt increases the neighboring bolt's shear demand from 532 N to 1,003 N. The same pattern with M5-size bolts has a higher assumed slip limit of 975 N and still exceeds it. Widening the pattern to 50 × 30 mm reduces that demand to 913 N with the same applied load and M5 clamp assumptions. Twelve declared cases screen within the supplied limits on the revised CAD. These inputs are illustrative and carry their source labels in every case.

```sh
cargo build --locked --release
python -m examples.bolt_joint /tmp/mccad-bolt-joint-example
```

## Define the case

- Pin a native project, branch and revision, or supply the signed handle from `cad_export` or a published checked assembly edit. For the imported path, use the exact occurrence IDs in that export's assembly tree.
- Set a joint frame with its origin on the interface between the two plates. Its normal points from the lower plate through the upper plate toward the bolt heads. Supply the two plate occurrences and each site's coordinates, bolt occurrence and optional retention nut.
- Provide sourced bearing allowables, the required minimum bore ligament and declared thickness and location tolerances. Specify the fastener diameter, net shear area, tensile area and allowable stresses at the relevant material and thread condition. A thread envelope check also needs the declared threaded interval from the tail, allowance for unengaged length, minimum engagement and a pullout allowable for the selected retention system.
- Describe each static force and its application point in local joint X, Y and normal coordinates. Use the case factor to scale the applied force. The one-bolt-loss comparison is on by default. Additional scenarios can remove multiple sites or reduce the retained clamp at named sites.
- For slip, enter a retained clamp interval or a torque and nut-factor range with a minimum retention factor. Supply the slip coefficient and whether the declared load case must stay within the slip limit. A tool check takes a circular head-access radius and height.

## Interpret the signed report

The fit stage measures bore-to-shank clearance, diameter and position tolerances, plate thickness and the minimum mid-plane ligament to a free edge or a nearby bore. It checks bolt and member interference, grip, paired seating surfaces, thread-envelope overlap and requested tool access. Closed cylindrical through bores support the geometric bearing check. Partial or irregular hole faces are unresolved in this pass.

The shear model applies direct force and eccentric moment to equal-stiffness point supports. The normal-load screen solves the axial equilibrium equations and reports unresolved contact when a configuration requires compressive reactions or cannot sustain its moment. Bearing uses the declared minimum thickness and measured nominal shank class. The additive tensile bound and linear interaction are explicit screening rules. [NASA Fastener Design Manual](https://ntrs.nasa.gov/citations/19900009424)

The slip screen deducts the external tensile share from the minimum retained clamp. Bearing and post-slip fastener shear use the full applied shear demand. The torque input uses the declared ranges in the torque, nut factor and diameter relation. Thread pullout capacity is an input for a specific fastening system, and Outpace checks the capacity alongside the measured envelope. [Threaded joint considerations and test context](https://standards.nasa.gov/node/254)

| Result | Meaning |
|---|---|
| `within_inputs` | The measured fit and all required checks in the declared cases are within the supplied limits. |
| `over_limit` | At least one evaluated load or degradation case has a required demand above its supplied capacity. |
| `fit_failed` | A measured or unresolved geometric prerequisite needs review. |
| `unresolved` | At least one load case requires a stronger model or additional retention evidence. |

The bundle includes the exact assembly STEP, native part STEP files for native revisions, the input `joint-case.json`, and `joint-check.json` with geometry, force vectors, mode-by-mode utilization and the governing case. In the signed Mac app, choose **Fastener review** and use **Fasteners** to select a scenario and highlight its controlling fastener. **Show STEP** reveals the analyzed assembly. CAD Chat pins the study to the attached accepted native revision.

The current case covers flat paired members, through-bolts, uniform elastic supports and declared static conditions. Fatigue, plate prying and deflection, nonuniform support stiffness, local thread stress, post-slip contact redistribution, and physical hardware qualification remain open.
