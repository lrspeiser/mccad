# From raw assets to engineering evidence

Two entry points should converge on the same analysis record. Authored graphs already carry material, frame and interface IDs. Imported files receive an explicit companion case with the information a file cannot supply. Today's [runnable case](../examples/result/case.json) covers one cantilever. The general pipeline below is the design for subsequent releases.

## Import and simulation contract

| Input | Recover or derive | Still required before claiming a valid result |
|---|---|---|
| STEP or BREP | Solids, boundaries, placement, measured dimensions and available product data | Confirm length units, material per region, constraints, load directions, contacts, intended joints and case limits. |
| STL or 3MF | Triangulation and available metadata. Check watertightness, orientation and component count. | Confirm scale, tessellation error, shell versus solid and domain assumptions. Reject open volume for solid mass. Never infer precision bores from coarse triangles. |
| DXF profile | Curves, loops, layers and possible stock outline | Confirm units, closed regions, thickness, extrusion or fold rule, material and datum. |
| KiCad schematic, PCB and libraries | Connectivity, footprints, outline, areas, layers, routes and loaded components | Supply missing simulation models, stackup details, rail conditions, source impedances, load cases, enclosure transform and assembly variants. |
| SPICE deck | Netlist and existing analyses after allowlisted parsing | Bind external models from a verified registry. Remove scripts and file directives outside the allowed subset. Reject unknown behavior. |
| URDF or MJCF | Frames, joints, inertial tags and available collision shapes | Validate inertia tensors, limits, actuator curves, friction and controller assumptions. Resolve visual assets separately from collisions. |

A target simulation request names immutable assets, purpose and evidence. For example, `simulation_run` might refer to a clamp by “planar face normal −X through datum origin on occurrence tray.1, area 29 ± 0.05 mm²”. Return `NEEDS_BINDING` with measured candidates if zero or multiple sets match. Never silently fix the largest face. Hash the selected topology, transformation and areas. Rebind and compare after any healing, defeaturing or remesh. A solver result must link back through element set → geometric region → design feature → requirement.

**Compilation path**

1. Quarantine, detect actual format, parse with limits, preserve original hash and establish units. Report missing models, likely duplicates and repairs before accepting them.
2. Instantiate a case template with confirmed loads, support motion, gravity vector, transient history, damping, friction, ambient conditions, contacts and material curves. Separate load combinations and axes. A rated acceleration does not specify an impact pulse.
3. Build an analysis-specific geometry copy. Suppress tiny cosmetic features only under declared error tolerances. Preserve stress raisers, load paths, interface offsets and thermal contacts. Export the simplification map and the difference in volume, inertia and boundary areas.
4. Generate a mesh with physical sets using [Gmsh](https://gmsh.info/doc/texinfo/gmsh.html). Check orientation, Jacobians, aspect ratios, disconnected regions, loaded areas, shell offsets and refinement through thickness. Verify integrated force and moment after mapping. Record mesh settings, random seed, version and element order.
5. Emit named solver inputs. Solve structural and thermal systems, run circuits and motion where applicable, and reduce traces into metrics. Record units, field extrema locations, convergence histories, reaction balance, power balance and warnings. Support replay from the bundle without the original design agent.
6. Refine near critical regions and compare quantities of interest, not just node counts. Check singular support peaks independently. Reject unconstrained modes, non-convergence and numerical sensitivity. Escalate near-boundary rankings to higher fidelity or label them unresolved.

## Mass, weight and resilience

For homogeneous solids integrate volume and centroid on closed B-reps using [BRepGProp](https://dev.opencascade.org/doc/refman/html/class_b_rep_g_prop.html). Multiply volume by density. For bought parts prefer measured or supplier mass with source, uncertainty and revision. A vendor envelope usually contains internal voids. Avoid counting a populated board both as a lump and as separate components.

- For each occurrence transform the local center to the assembly frame. Sum `mᵢ` and compute `c = Σ(mᵢ cᵢ) / Σmᵢ`. Weight is `m g` under the chosen gravity vector. Report kg, N, center location and assumptions separately.
- Rotate each local centroidal inertia with `R I Rᵀ` and apply the parallel-axis term `m[(d·d)I₃ − ddᵀ]` about the common center. Check symmetry, physical principal moments, unit scale and invariance under rigid transformation.
- Include adhesive, plating, cables by length, fasteners, coolant, fill state, copper coverage and process allowances. Record missing contributions. A missing density produces unknown mass. For a bound use the maximum credible mass of each uncertain contribution and flag correlations.
- Compare against a weighed assembly and balance point. Keep prediction errors by part class. Avoid inferring strength from density alone.

| Failure mechanism | Early test | Qualification route and reported evidence |
|---|---|---|
| Excess deflection, yielding or permanent set | Beam and plate estimates, load path and nominal stress | Linear elasticity, then nonlinear materials and displacement if warranted. Report displacement, appropriate equivalent or principal stress, allowable source and signed reserve for each case. |
| Local buckling and joint failure | Slenderness, bearing, clamp load and edge distance | Buckling modes plus imperfect nonlinear model, preload, contact and friction variation. Report instability load, slip and loss of clamp. |
| Vibration, cyclic fatigue and shock | First-mode estimate, excitation bands and equivalent-static cases | Modal and forced response, cycle spectrum, material/process-specific fatigue evidence, time-domain shock and instrumented correlation. Equivalent-static checks alone cannot establish life. |
| Heat and electrical faults | Rail budgets, component derating, loss maps and approximate thermal resistances | Circuit corners, transient startup, component faults, coupled conduction and convection, thermal expansion and measured temperatures. Report hotspots and margins at actual duty cycle. |
| Tolerance, wear and service | Worst-case stack, mating envelope, insertion and tool clearance | Correlated manufacturing distributions, thermal growth, cable flex, wear and removal sequence. Record interference probability, access and replacement path. |
| Supply interruption | Count qualified alternates and independent sources | Re-run mechanical, electrical, thermal and commercial checks for each substitute. Record single-source dependencies and requalification scope. |

For an upper limit use signed margin `limit − predicted` in the original unit. For a positive material allowable report `allowable / demand` and its required threshold. Never average away a failed case. Report worst-case result, serial or lot assumptions, quantiles and confidence bounds where justified. Use common random samples for ranking and fresh holdouts for finalists. Zero observed failures in a small simulation sample cannot certify very high reliability. Verify critical models on analytic benchmarks, independent solvers and physical tests before any design release.

## Electrical and mechanical design as one system

**Source.** The connectivity graph owns pin UUIDs, net intent, voltage domains, buses, return paths, required isolation, test points, firmware interfaces and rail budgets. A component revision ties symbol pins to footprint pads, device-model terminals, land pattern revision, reference orientation, mechanical height and sourcing limits. Reject partial maps and incompatible substitutions. A PCB revision adds stackup, thickness, copper weights, impedance classes, drill rules, board cutouts, keep-outs, placement and routes.

**Physical contract.** Share one board frame and datum scheme across schematic, placement, board STEP and enclosure. Translate KiCad's board axes explicitly, including side flips and rotation convention. Track connector insertion vectors, strain relief, pin access, cable radius, fastener heads, occlusion, antenna clearances and thermal pad pressure. Check transformed hole centers and normals both ways. Export a board outline plus component height and overhang envelopes when detailed vendor solids are unavailable. Mark proxy collisions and unknowns.

**Compiler sequence**

1. Resolve qualified components and assign pins. Emit a versioned schematic, PCB, project and library lock. Check unpowered inputs, incompatible drivers, missing pull-ups, required bypass networks, net classes and connectivity. Diff schematic net names and pin pairs against the source graph.
2. Place fixed interfaces first, then optimize clusters for return paths, thermal separation, routing congestion, service and assembly. Route power and critical nets under explicit rules. Route remaining nets, fill zones, check lengths, impedance constraints, vias, annular rings, manufacturability and test access. Report unrouted nets. Autorouting is a separate engineering effort.
3. Run [KiCad CLI](https://docs.kicad.org/10.0/en/cli/cli.html) electrical and design rule checks with pinned libraries and rules. Validate schematic-to-board parity, drill registration, top/bottom rotation and centroid conventions. Produce fabrication layers, drill, assembly, BOM and STEP only under a passing release profile. Keep rule reports beside the package.
4. Generate isolated [ngspice](https://ngspice.sourceforge.io/docs/ngspice-manual.pdf) test benches for DC, AC, startup, transient, tolerance, supply and fault cases. A missing model is a visible coverage gap. A SPICE deck alone cannot establish high-speed layout integrity or electromagnetic compliance.
5. Map dissipated power by component and copper region to the thermal mesh. Iterate temperature-dependent losses and cooling until declared temperature and power residuals converge. Bound the iterations and report oscillation. Transfer the temperature field to expansion and stress cases. Recheck clearances, contact pressure and electrical derating.
6. Generate a rigid-body model from occurrence frames, center of mass, joint limits, actuators, collision meshes and loads. Use CPU trajectories for reference and batched motion for parameter sweeps. Send reaction forces back to structural load cases. A rigid-body trajectory does not settle elastic failure.

**Example change propagation.** Moving a power connector by 2 mm invalidates its panel opening, mating envelope, nearby copper, harness length, service clearances, affected meshes, connector load cases and assembly drawing. An unchanged resistor network can reuse its DC evidence if its electrical and thermal conditions are unchanged. The dependency graph should make that decision mechanically.
