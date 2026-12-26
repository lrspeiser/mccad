# Which joint matters most?

[37-second film](../examples/milestones/09-service.mp4) · [Robot brief](../examples/service/robot.json) · [Selected CAD and simulation](../examples/service/results/robot.zip) · [Review every fault](../examples/service/results/robot-failure-modes.csv) · [Per-joint forces](../examples/service/results/robot-joint-loads.csv)

A 160 × 96 mm robot instrument panel sits on two narrow strips attached to a rigid host. The owner permits two, three or four bolts per strip. The brief limits out-of-plane bending to 0.25 mm and motion at the instrument’s center of mass to 0.15 mm. Both limits must hold if **any one** of the housing or frame joints ceases to transfer force.

Outpace selected a six-bolt frame and retained the four bolts holding the instrument. The frame change adds 6.17 g, reduces the worst predicted bend by 62% and changes both drilling patterns and the purchase order quantities. All three trials used the same circuit, 2.997 mm polycarbonate plate, 84 × 54 × 34 mm enclosure and two 12 × 3 mm aluminum strips. The strips are modeled support interfaces. The host must provide the backing, access and restraint specified here.

![Installed assembly, two drilled rails and exploded circuit housing](../examples/service/results/robot-assembly.svg)

## The decision

| Frame bolts | Total mass | Peak bend | Peak device motion | Peak shear at a frame joint | Result under the stricter brief |
|---|---:|---:|---:|---:|---|
| 4 | 163.08 g | 0.333 mm | 0.169 mm | 2.97 N | Missed both motion limits |
| 6 | 169.25 g | 0.126 mm | 0.045 mm | 2.08 N | Lightest passing finalist |
| 8 | 175.42 g | 0.085 mm | 0.029 mm | 1.58 N | Passed with 6.17 g more mass |

The table takes the larger demand over both mesh sizes and all modeled states. The film’s animated plate uses fine-mesh values and amplifies motion to make it visible. Its four-bolt bend of 0.332 mm and the 0.333 mm above come from different meshes.

The [control package](../examples/service/results/four.zip) permits only two bolts per rail and uses relaxed limits of 0.35 and 0.18 mm to retain the original geometry for review. Its candidate ID matches the first rejected trial when the limits tighten. The [comparison](../examples/service/results/comparison.json) records the parent revision, both decision histories, the lab study and archive hashes. The [reproduction client](../examples/service_runs.py) checks the relationship. In the tighter search, **60,480** combinations went through the quick screen, **2,016** reached the candidate list and **three** received complete CAD, circuit and structural checks in parallel. No claim of a global optimum follows from this budget.

For each geometry the solver checks three independent cases.

- Gravity acts in the negative Z direction.
- The lateral case applies an illustrative equivalent static acceleration of 6 g along X and 2 g down. The same four-bolt panel moves 0.172 mm in bending when intact and 0.332 mm when the upper-right joint is released, on the fine mesh. The peak displacement can occur between holes.
- The pull case combines gravity and a (0, −3, 2) N point force offset (−15, −30, 10) mm from the device center of mass. It exercises an off-axis moment. This is an assumed load location. Connector strength is unknown.

An intact panel and ten single-connection losses give eleven states. Three loads on two meshes produce 66 solutions for the selected assembly. Every released connection retains its bore and mass. The model sets all three reaction components to zero there. Independent failures do not represent a sequence of progressive damage or a probability of failure.

[Panel drawing](../examples/service/results/robot-layout.svg) · [Drill coordinates](../examples/service/results/robot-drill.csv) · [Fabrication list](../examples/service/results/robot-make.csv) · [Supplier packs](../examples/service/results/robot-buy.csv)

For three assemblies the selected design needs 30 M4 screws, 60 washers and 30 nuts. Pack rounding changes the modeled sheet and hardware subtotal from $42.06 to $50.13. These are [snapshot prices](installed.md#attachment-hardware-and-supplier-evidence). The list assumes rail blanks are on hand. The case, electronics, internal attachment details, host support, fabrication, freight and taxes need separate estimates. Review `open-items.json`.

## Does the fastener assumption change the design?

[Eight-bolt alternative](../examples/service/results/clamp.zip) · [Updated purchase list](../examples/service/results/clamp-buy.csv) · [Forces at all 12 joints](../examples/service/results/clamp-joint-loads.csv)

A separate control holds every physical requirement and input load fixed. It reduces only `service.limits.frame.min_clamp_n` from 35 N to 10 N. These are hypothetical minimum retained clamp forces per fastener. They are unrelated to any supplier rating. The four housing joints stay at 35 N. The solver checks the same three candidate IDs in the same order. The calculated loads stay the same because the model computes demand for ideal tied joints before checking whether that assumption can be maintained.

| Frame bolts | Peak fraction of available clamp used at 35 N | Same calculation at 10 N | Decision at 10 N |
|---|---:|---:|---|
| 4 | 43.3% | 151.7% | Slip and motion limits exceeded |
| 6 | 29.7% | 103.9% | Slip limit exceeded |
| 8 | 22.6% | 79.0% | Selected for review |

The new design uses 65 solids and changes both drilling profiles again. This increases the modeled mass by another 6.17 g. The $50.13 batch estimate holds because the same packs can cover 36 screws, 72 washers and 36 nuts. A failed slip check indicates that the model cannot establish sticking under that assumption. Sliding distance and the resulting load redistribution require a contact model and testing.

## A lab example with the same solver

[Optical stage brief](../examples/service/lab.json) · [Plate CAD and analysis](../examples/service/results/lab.zip) · [Drawing](../examples/service/results/lab-layout.svg) · [Joint loads](../examples/service/results/lab-joint-loads.csv)

A fixed four-point interface carries a 500 g stage. The input specifies its center of mass, mounting holes, gravity and a 3 N side pull 41 mm above its center of mass. Here the purchased stage and its fasteners are external. Outpace models the stage as a rigid payload and exports the plate. The plate mass limit is 200 g. The loaded-system limit is 700 g.

The 2.997 mm polycarbonate candidate exceeded the small-displacement range and both motion targets. Its approximate 1 mm result only flags a rejection. The selected 3.175 mm aluminum plate weighs 146.12 g, and the predicted peak bend is 0.031 mm against a 0.12 mm limit. The example supplies no joint capacities. Outpace records the missing limits and calculates the required loads for review. This is a displacement study with open strength questions.

## API and MCP

Use the [installation and authentication guide](revisions.md). Build Rust and include the `fea` extra. Installed instruments also require ngspice. Send either example unchanged to `POST /v2/synthesize`, or wrap it under `request` for `design_synthesize`. A second request in the same project needs the accepted `base` revision. New fields are optional on existing briefs.

- **`requirement.rail_options`** is available to `install_instruments.v1`. A list such as `[2,3,4]` explicitly permits a new pair of backing strips with the listed fastener counts on each strip running along X. With no options, the panel fits the original four-hole external interface. The rails share a section and a local drill profile. The generated M4 stack spans 3 mm of rail plus the sheet, just as it spans 3 mm of flange plus the sheet at the device. Allow room below the frame for the complete stack and socket. The fitted assembly checks aligned axes, end planes, driver and socket access, cable approach, plate and rail DXFs and part interference.
- **`service`** is a top-level option on `install_instruments.v1` and `mount_equipment.v1` requests. A screen-only response contains the planned verification order. It has no finite-element evidence. Within a round the candidates are ordered by their original objectives. Each round considers one new candidate per sheet and support pattern before revisiting the same combination. The first verification success in this order advances history. A failed design remains in the decision record.
- **`service.payloads`** supplies a mass in grams and local center in mm for every equipment footprint. X and Y use the lower-left corner of the original footprint including margins. Z starts at the plate top. Placement rotation transforms the center. Installed instruments instead use occurrence masses and centers checked against the exported assembly. Passing a second set of payloads there would double-count mass and is rejected.
- **`service.loads`** defines one to four independent cases with unique names. `effective_g` is total equivalent body loading including gravity. Enter forces in newtons, offset from their named device center in mm, in assembly axes. The height of the mass above the panel creates an overturning moment. Static loading omits resonance, impact waveforms and amplification.
- **`service.single_loss`** accepts `none`, `frame`, `devices` or `all`. Each rigid payload needs at least three non-collinear remaining attachments in every requested state. Other supports need a different mechanical model. The four corner supports constrain the panel.
- **`service.materials`** supplies elastic modulus in MPa, Poisson ratio and optional stress ceiling for each permitted plate material. **`service.limits`** is indexed by `frame` and device ID. Supply only limits supported by the application. The robot example uses illustrative screening values, including 35 N minimum retained clamp and 0.2 minimum friction. These values do not come from the screw supplier.

## Mechanics and evidence

[Load preparation](../mccad/service.py) · [Plate solver](../mccad/service_fea.py) · [Limits and reports](../mccad/service_report.py) · [Tests](../tests/test_service.py)

The solver reopens the panel STEP with Gmsh and checks the face area, thickness and each through hole. It uses linear plane-stress triangles for in-plane displacement and Morley triangles for [Kirchhoff plate bending](https://scikit-fem.readthedocs.io/en/stable/listofexamples.html#example-2-kirchhoff-plate-bending-problem). The bending rigidity is `Et³ / (12(1 − ν²))`. Both faces contribute to the sampled von Mises envelope. The plate is elastic, isotropic and thin. This model excludes transverse shear deformation, local washer pressure, prying, flange flexibility and rail flexure. Peaks near holes are especially sensitive to how the joint is represented.

Each payload has six rigid-body degrees of freedom. Its center displacement and rotation determine translations at the attachment axes on the panel midplane. Constraints tie those translations to weighted averages around the holes. The averaging reproduces translation and rigid rotation. A frame attachment fixes mean translation at the bore. Local rotation remains free. Multipliers give the reactions. The report shows forces acting on the panel at the frame and acting on the devices at their mounts. Plate self-weight uses the actual drilled volume, distributed over the mesh. Strips and frame hardware contribute to total mass and are counted with the rigid host for loading. In the selected robot the moving side weighs 119.30 g and the host components weigh 49.95 g.

Each case checks force and moment balance, equilibrium of each rigid payload, constraint displacement, released reactions and external work against strain energy. A three-component correction to the intact linear system frees each connection independently. The tests cross-check this against deleting those constraint rows and refactorizing. A separate [clamped circular plate benchmark](https://dumux.org/docs/doxygen/master/benchmark-kirchhoff-love-plate.html) checks the closed-form center displacement under uniform pressure. Relative errors fell from 9.24% through 2.32% to 0.58% on successive refinements. The benchmark tests the bending formulation only. For the housing on three surviving mounts, the test suite also recovers all three vertical reactions directly from the applied vertical force and the two overturning moments. It compares all four possible losses on both meshes, independently of the plate stiffness.

The current numerical screening policy limits the bend to 30% of sheet thickness, and mesh differences in bend, center motion and joint vectors to 8%. The vector difference uses the highest reaction magnitude for that case as the scale. If a plate stress limit is supplied, a 15% mesh difference ceiling also applies to the sampled stress. These are model checks, not design-code allowables.

At each joint the model compares shear magnitude and separating force against any supplied caps. It estimates nominal panel bearing as shear divided by minimum effective diameter and nominal gauge. The local clamp screen debits the full separating force against the minimum retained clamp. The slip screen also debits shear divided by minimum friction, using simultaneous components at the same attachment. See [NASA’s threaded fastening standard](https://standards.nasa.gov/standard/NASA/NASA-STD-5020) for the wider engineering context. Outpace makes no compliance claim. Actual preload, bolt tension, combined strength, thread stripping, fatigue, vibration, creep, contact and physical tests remain open. No hardware is qualified.

## Replay

`service.json` binds the STEP, layout, inspection and mass records to the case. `response.json` contains both meshes’ results, governing cases, missing limits and residuals. `failure-modes.csv` compares each fault with intact operation at the same load. `joint-loads.csv` gives individual reaction vectors on both meshes. In `service-fields.npz` the fine mesh uses `xy` and `triangles`. A field key like `case_13_xyz_mm` gives vertex displacement, while `case_13_vm_mpa` gives stress by triangle. See `fine.field_cases` for saved indices. Intact states and peak bending, motion and stress fields are retained by default. Set `service.save_all_fields` to true to save every field.

```sh
cargo build --locked --release
uv run --locked --extra fea python -m examples.service_runs
case_dir=$(mktemp -d)
unzip -q examples/service/results/robot.zip -d "$case_dir"
uv run --locked --extra fea python -m mccad.service_fea "$case_dir"
```

The replay command writes a fresh analysis in the extracted copy. Use synthesis again after design changes to recheck the original limits. A plain revision rebuild regenerates geometry and retains the selected rail layout. Analysis results belong to the particular brief and build. The [film instructions](milestones.md) use those same archived meshes and load cases.
