# Static structural analysis from CAD

Outpace runs three-dimensional linear-elastic cases on a solid occurrence from an accepted native revision or a checked STEP assembly. It resolves the loads and supports on the reopened B-rep, meshes the placed part and stores the setup, mesh and result with the checked geometry. The Mac Analysis inspector opens the resulting stress and displacement surfaces.

[Watch the 26-second replay](../examples/milestones/30-structural.mp4) · [Download STEP, meshes and fields](../examples/cantilever-analysis.zip)

## Run the cantilever example

From a checkout with the `fea` extra installed, run `python -m examples.structural_bench /path/to/empty-workspace`. To run against the Mac app's packaged MCP server, add `--app-executable /Applications/Outpace.app/Contents/MacOS/McCAD`. The replay builds and accepts both model revisions, runs both mesh settings on each revision and writes their tool receipts to `trace.json`.

| 80 N cantilever load | 6 mm arm | 12 mm arm |
| --- | ---: | ---: |
| Finest mesh maximum displacement | 1.207 mm | 0.153 mm |
| Finest mesh mean loaded-face vertical displacement, magnitude | 1.206 mm | 0.152 mm |
| Euler–Bernoulli tip displacement | 1.237 mm | 0.155 mm |
| Displacement limit | 0.300 mm | 0.300 mm |
| Result | Over limit | Within limits |

The analytical check uses `F L³ / (3 E I)` with `I = b h³ / 12`. The 3D solution fixes the entire end face and distributes the force over the tip face. The example uses nominal elastic properties and runs self-weight as a separate load case. [NASA mechanical design reference, pp. 21–22](https://extapps.ksc.nasa.gov/reliability/Documents/Mechanical-Design-Reliability-Monograph.pdf#page=30)

## Plan, solve and review

1. Call `analysis_case_plan` or `POST /v2/analysis/plan`. Supply the `source`, `occurrence`, isotropic material properties with a basis, named `regions`, fixed axes, load cases and coarse/fine mesh sizes. A region is a world-space point in millimetres on one planar face with its unit outward normal. Outpace reopens the assembly and records each identified face's area, centre and bounds. Retarget stale or ambiguous face selections before the solve.
2. Call `analysis_run` or `POST /v2/analysis/run` with the signed `plan` handle. Each load case can combine distributed resultant forces in newtons, compressive pressures in MPa and a uniform acceleration in m/s². The solver checks for unconstrained rigid motion and verifies equilibrium and work balance. [Gmsh reference manual](https://gmsh.info/doc/texinfo/gmsh.html) · [scikit-fem examples](https://scikit-fem.readthedocs.io/en/stable/listofexamples.html)
3. Call `analysis_result` or `POST /v2/analysis/result` with the result `handle` and optional `load` ID. The report retains both meshes' metrics, reactions and comparisons to the declared limits. Passes use the higher value across the two levels. A limit with inadequate mesh agreement produces `unresolved_mesh`. A case without declared limits can still return displacement and stress fields for review.

Use the **Analysis** inspector in the Mac app to select the load and switch between **Displacement**, **Von Mises** and the original model. The displacement view labels the display scale and reports physical displacement in millimetres. Its surface colors represent displacement magnitude. The stress view colors the surface from adjacent tetrahedra. `field-*.vtu` carries fine-mesh vertex displacement and element sampled stress in VTK format. The `.npz` arrays retain the full quadratic displacement degrees of freedom and sampled stress, and the tagged `.msh` files preserve the meshed boundaries.

## First-pass scope

This pass supports a single homogeneous solid per case in static, small-strain elasticity. Use rated elastic properties and project-specific limits for engineering decisions. Stress is sampled at element quadrature points and stress peaks near sharp restraints can remain mesh-dependent. Assembly contacts, bolt preload interacting with the continuum mesh, fatigue, plasticity, buckling and dynamic structural analysis remain roadmap work. [Bolted-joint fit and degraded cases](bolted-joints.md) · [Native motion and clearance](native-motion.md)
