# Mixtape review without robot access

The current milestone is a **CAD review package** built from the archived Team 971 STEP, published controller limits, catalog references, and explicit design assumptions. The original robot is unavailable for measurement in this project. Continue software development and geometry review using these inputs. The 1,515-occurrence STEP, part drawings and BOM can be opened and reviewed now. [Digital validation and readback](mixtape-digital.md)

| Work | Evidence available remotely | Acceptance |
|---|---|---|
| STEP, assembly edits and rendering | Source CAD, named occurrences, exact solids and native views | Reopened geometry, checked placement and render fidelity |
| Ball path, mounts and service | CAD dimensions, supplier envelopes, drawing tolerances where published and explicit allowances elsewhere | Report modeled clearance, flag inherited invalid bodies and retain the rejected cases |
| Weight and fasteners | Solid volumes, identified material or vendor mass, with unknowns flagged | Report the modeled mass and joint assumptions with the coverage of each check |
| Transport simulation | CAD-derived contact surfaces and parameter ranges | Reproduce contact and loss diagnostics, test sensitivity and keep comparisons conditional on inputs |
| Physical qualification | Revision-matched Team 971 logs or an independent test of the applicable hardware, if available | The release gate requires observed motion, foam response, loads and throughput for the physical claims |

Use a design range for every unsourced dimension or contact parameter, and record whether it comes from a CAD dimension, catalog tolerance or study assumption. Keep controller limits and modeled geometry available to the agent as explicit inputs. A candidate bolted into the actual robot requires an attachment and load check. An equivalent fixture can supply component evidence when its geometry and operating conditions are documented.

The prototype release decision remains **hold**. The task tracker preserves the engineering tasks that depend on evidence from hardware. Existing test records can be used when they identify the revision, method and raw observations. [Task status](mixtape-status.md) · [Release gate](../examples/qualification/results/release-gate.json)

## Roller clearance from the archived STEP

An exact rigid-ball sweep compared 1,260 combinations of centerline and roller offsets. The best tested centerline with the rollers in their original locations still leaves a 1.85 mm deficit after the assumed 2.30 mm stack. Fifty-five combinations met an additional 0.50 mm screening reserve. Every one introduced a new solid overlap between the moved floor roller and the retained 23-tooth hub `1.11.30.80:0`. The smallest tested total roller travel that met the reserve lowered the floor roller 4 mm, raised the pinch roller 4 mm, and moved the ball centerline 3 mm in +Y. It had 0.89 mm of modeled margin and 1,630 mm³ of new hub interference. [Exact sweep and collision report](../examples/qualification/results/digital-roller-relief.json)

The next CAD iteration can move or repackage the roller, coaxial shafts, hubs and bearings together and recheck the belt path and mount. The archived STEP identifies these parts and records which bodies have inherited defects. Both the final support guide and the transitions into and out of the cross-feed still need their own geometry and motion checks. Real throughput remains a physical qualification result.

Run the sweep with the installed Mixtape library, the existing single-turret wall and tray STEP directory, and the cassette review directory.

```sh
uv run --locked python -m examples.digital_roller_relief "$LIBRARY" "$SINGLE_TURRET" "$CASSETTE" out/roller-relief.json
```
