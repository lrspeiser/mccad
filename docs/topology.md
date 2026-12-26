# Generate a bracket from a load path

[Compare fastener loads, plate shear and a missing anchor](strength.md)

[Watch the 33-second film](../examples/milestones/06-topology.mp4) · [Robot brief](../examples/topology/robot.json) · [Two-port fixture brief](../examples/topology/lab.json) · [Trial results](../examples/topology/results/comparison.json)

The input describes where a part may exist, which holes attach it, where loads enter, and where material must stay out. The agent supplies limits for weight, stress, displacement and thread engagement. Outpace generates a plate outline and internal windows, then chooses stock and hardware. The solver has no robot or laboratory branch.

![Two sets of requirements, their density fields and completed plate models](../examples/topology/results/comparison.jpg)

## What changed when the requirement changed

Two fixed anchors on the left must carry a 100 N downward load on the right. Leave a 3 mm gap around a 46 mm reserved circle. The first design met a 0.080 mm displacement limit. Changing **only the allowable movement to 0.020 mm** caused the same two leading profiles to fail the detailed solve. Outpace then evaluated two heavier ones. It committed the lighter passing profile as the next revision of the same project.

| Installed mass | Maximum motion at loaded bore | Sampled peak stress | Decision at 0.020 mm |
|---:|---:|---:|---|
| 50.94 g | 0.023289 mm | 11.73 MPa | Rejected. Selected under the original limit. |
| 54.41 g | 0.020013 mm | 12.64 MPa | Rejected at the numerical cutoff. |
| 60.43 g | 0.017971 mm | 12.84 MPa | Selected. |
| 69.39 g | 0.015657 mm | 11.47 MPa | Passed, heavier. |

The second result exceeds the threshold by about 0.013 µm. This difference is too small to support a physical pass/fail claim. The strict numerical rule is useful for reproducible ranking. Service limits need margins for modeling uncertainty, tolerances, material variation and actual joint compliance. The selected revision moved about 23% less and weighed about 19% more than the original. Its sampled stress increased slightly. Lower displacement alone does not establish greater strength.

The lab fixture moves both anchors to the bottom and adds two load ports near the top. Separate cases apply (65, −45) N and (−50, −80) N. The generated assembly weighs 55.03 g. Predicted movements were 0.00367 and 0.00381 mm. The two cases do not act simultaneously.

### Files to inspect

| Model | Assembled CAD | Cut profile | Listed stock and fasteners | Full package |
|---|---|---|---|---|
| Original robot | [STEP](../examples/topology/results/robot.step) | [DXF](../examples/topology/results/robot.dxf) | [CSV](../examples/topology/results/robot-buy.csv) | [ZIP](../examples/topology/results/robot.zip) |
| Stiffer robot | [STEP](../examples/topology/results/precision.step) | [DXF](../examples/topology/results/precision.dxf) | [CSV](../examples/topology/results/precision-buy.csv) | [ZIP](../examples/topology/results/precision.zip) |
| Lab fixture | [STEP](../examples/topology/results/lab.step) | [DXF](../examples/topology/results/lab.dxf) | [CSV](../examples/topology/results/lab-buy.csv) | [ZIP](../examples/topology/results/lab.zip) |

All three solutions use 3.175 mm 6061-T6 sheet, 10 mm M4 screws and 1 mm washers. Each bore assumes a tapped external face immediately behind the plate. The nominal screw engagement is 5.825 mm. With a ±0.3 mm stack allowance, it meets the requested 5–8 mm range. The robot has three screws and three washers. The lab fixture has four of each. The reimported assemblies cleared the reserved circles by 3.415 and 4.807 mm respectively. The DXF shows nominal geometry without cutter compensation.

The CSV lists the stock and whole hardware packs for the requested batch. The [sheet](https://andymark.com/products/47-in-x-24-in-aluminum-sheets?variant=44880816111788), [screw](https://www.gobilda.com/m4-x-0-7mm-zinc-plated-socket-head-screw-10mm-length/) and [washer](https://www.gobilda.com/2801-series-zinc-plated-steel-washer-4mm-id-x-8mm-od/) records use the existing offline snapshots. Check current price, availability, finish and fit separately. Fabrication, mating parts, shipping and taxes are excluded.

## How the solver works

1. **Compile the requirements.** Use [`transfer_load.v1`](../mccad/topology.py) through `design_synthesize` or `POST /v2/synthesize`. Dimensions in mm must be multiples of four, between 60–240 mm wide and 40–180 mm tall. Supply two to five anchors, one to three independently loaded holes and up to six circular keepouts. Site locations are integer millimetres. Each load has horizontal and vertical force components in N. All holes are for M4 clearance. This is a bounded planar problem.
2. **Search for load paths.** The [density solver](../mccad/density.py) uses 4 mm bilinear elements, plane stress, cubic stiffness interpolation, a sensitivity filter and 32 optimality updates at each of five material targets. The objective adds compliance across cases normalized by squared load magnitude. Fixed pads and voids constrain the search. The method follows the density optimization approach described by [Andreassen et al.](https://www.topopt.mek.dtu.dk/-/media/subsites/topopt/apps/dokumenter-og-filer-til-apps/topopt88.pdf). The coarse proposal uses the nearest grid nodes. Exact coordinates return during profile extraction and validation.
3. **Produce a cuttable outline.** Two density thresholds at each target yield up to ten planar profiles. Two available sheet thicknesses make 20 attempted combinations per brief. The robot retained 11 candidates and the fixture 14 after connectivity, uniqueness, engagement and mass screening. The optimizer smooths contours, preserves pads and tests whether one connected core still includes every mounting center after an inward offset of 3 mm. The test applies before drilling. It is a connectivity heuristic. Cutter access and minimum wall thickness need separate process checks. The search is local and does not prove a global optimum.
4. **Build editable geometry.** The Rust compiler accepts a simple `extrude` polygon on a 1 µm grid. It rejects degenerate and intersecting loops. Open CASCADE builds the plate and cuts each window and bore. The [readback worker](../mccad/transfer_check.py) checks the STEP and DXF against the requested interfaces and compiled geometry. It measures screw and washer seating, radial gaps, thread reach and the obstacle distance of the assembled solids.
5. **Test the exported plate.** The [independent analysis path](../mccad/plane.py) reads `part-web.step` with Gmsh, validates the hash, area, volume, thickness and bore locations, and solves plane stress with quadratic triangles in scikit-fem. Gmsh and CadQuery both use Open CASCADE. Mesh generation and the elasticity calculation are independent of the density grid. Reference [6061-T6 properties](https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6) use E = 68.9 GPa, Poisson ratio 0.33 and density 2,700 kg/m³. Every fixed bore has zero displacement around its circumference. A uniform vector traction integrates to the prescribed load at each loaded bore. Fasteners contribute to mass and fit only.
6. **Reject or commit.** Both meshes must meet the displacement and sampled-stress limits. Relative change in movement must stay within 3%. The force and moment residual limits are each one part per million. The stiffer plate used 3,324 and 8,901 triangles. Maximum nodal movement around the loaded bore changed by 0.009%. The stress field is sampled at quadrature points, with no stress convergence claim. Two trials are checked per batch in the examples. Selection follows the initial score order. Failed trials never become accepted revisions.

### Reproduce or adapt

Build from the repository root with the optional analysis dependencies. See [local setup](revisions.md) and [film reproduction](milestones.md).

```sh
cargo build --locked --release
uv sync --locked --extra fea --python 3.11
uv run --locked --extra fea python -m examples.topology_runs out/topology
```

The [client](../examples/topology_runs.py) sends the two briefs and uses the returned robot revision as `base` for the tighter requirement. `screen_only: true` stops after the grid-based search and stock checks. Only full synthesis performs STEP simulation. The generic revision service can edit the resulting feature graph. Re-run synthesis to revalidate changed requirements.

To replay the analysis from the raw files, unpack a trusted result and run the solver in its directory. This regenerates `plane.json` and `field.npz`. Use a disposable copy to retain original checksums.

```sh
mkdir -p out/plane-replay
unzip -o examples/topology/results/precision.zip part-web.step load.json -d out/plane-replay
uv run --locked --extra fea python -m mccad.plane out/plane-replay
```

**Release limits.** These are exploratory designs. Static small-strain behavior in the plane does not account for self-weight, bending normal to the plate, buckling, fatigue, friction, bearing contact, tapped-part strength, vibration or impact. No frame, payload, cables or surrounding machine were supplied. Review corner radii, accessibility, mounting details, process capability and tolerances, then qualify the part under the actual load cases. No fabrication or physical testing has been performed.
