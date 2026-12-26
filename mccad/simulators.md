# Choosing a simulator for an Outpace project

[Watch the Pymunk walkthrough](https://outpace.is/#sim) to see why a pottery wheel pedal stops early. Compare a harder push with a lower stop and inspect the simulation inputs.

**Build reusable adapters for repeated physical problems. Let the agent set up each experiment.** Keep one solver interface for many products. A new object usually needs different geometry, loads and acceptance criteria. A new solver integration needs version checks, input limits, benchmarks and a way to reproduce its results.

## What can I run?

Ask in any project chat, “Which checks would distinguish these two options, and what inputs are missing?” Outpace can call `simulator_catalog`. With `include_research=true`, the tool also returns this guide. Only the modules explicitly listed as supported can be downloaded. The survey below describes potential integrations, not an installer menu.

- **To enable downloads** open **Projects → … → Allow verified simulator downloads**. The setting starts off. When enabled, the agent can fetch reviewed modules on demand. Turn it off to prevent further downloads. Installed versions still work.
- **To run a case** describe the physical question and ask the agent to state assumptions before interpreting the result. The desktop MCP tool `run_simulator` also accepts a case directly. External MCP clients must set `allow_download` to true for a user-authorized first install.
- **To inspect the result** open Simulation in the project or use the result in the originating chat. A direct MCP call returns its result to the calling client. Check the inputs against the active CAD revision.
- **To remove modules** quit Outpace and remove their cached wheels and JVM libraries from `~/Library/Caches/Outpace/Simulators`. They are separate from CAD and the signed app. Removing the cache requires another authorized download to run the module.

The loader supports a fixed list of package versions. It checks the package digest against a pin in Outpace before each run. For Python modules it extracts only the solver package in a temporary directory, runs a time-limited child process and caches the wheel after a successful first run. The worker receives numerical parameters. On Mac, the Pymunk bindings use the matching native library signed with Outpace. macOS library validation stays enabled. A separate process is not a security sandbox. The tool does not accept scripts, package names from outside the catalog, arbitrary URLs or uploaded plugins.

## Compare power designs for any assembly

Open the saved STEP and use **Projects → … → Attach test data**. Choose 4–16 independent CSV recordings with the same columns. Ask chat “Hold out run T4. Can we predict voltage dips and keep the pump operating? Compare changes.” Select **Review power study** to inspect the reserved run, switch recordings and see the estimated changes. **Show files** opens the original model records and sampled traces. A new attachment replaces the previous inputs for this STEP. Prior results retain their evidence.

This path uses local time series. It works with any unmodified STEP import. The geometry identifies the project revision and supplies no electrical parameters. A binary logger needs an adapter and a reviewed channel map. Keep product names and hardware assumptions in the adapter and profile. Never put them into the forecast, scoring logic or chat instructions.

### Power CSV

Supply one UTF-8 CSV per run. Use seconds, volts and amperes. The first line below is an example header for a heated pump.

```csv
run_id,t_s,segment,bus_v,limit_v,trip,keep_pump_a,flex_heater_a,source_id,pack_v,total_a,metric_flow_lpm
```

- Keep one unique run_id per file. Use letters, digits, hyphens or underscores, up to 32 characters. Supply increasing timestamps in t_s. Include only active periods. Increase segment after a stop. Gaps over 100 ms reset history. Use at least five seconds of varying load and distinct timestamps at microsecond resolution.
- Supply measured bus_v, a constant positive limit_v and the recorded controller trip flag (0 or 1). A measured voltage dip and a controller event are distinct.
- Provide at least one branch current. Label protected loads keep_NAME_a and deferrable loads flex_NAME_a. Include each current once. The sum is a partial estimate unless a measured total_a column is present. Positive values mean discharge.
- Optional source_id identifies one physical source across sessions. Include total_a plus synchronized pack_v upstream of the wiring to estimate wiring resistance separately. A new source falls back to the pooled model. Empty samples in optional metric_NAME columns mean unavailable. Metrics describe observed performance only.
- Use up to 40 columns, 100,000 samples and 900 active seconds per run, 48 MB per CSV or 128 MiB per supported WPILOG and 1 GiB total. See the synthetic pump example in tests/test_power_design.py.

### What the study measures

The power_design tool takes the reserved run_id as reserve. It trains the source model, warning model, risk margins, load cap and option ranking without that recording. Each additional recording is scored with its own fit on the remaining development recordings. A reserved run never participates in a fit. Use distinct operating cycles. Repeated recordings or a previously inspected case weaken any claim of independent validation.

The equivalent circuit fits an intercept, fast resistance and slow loss driven by current filtered at 0.5 s. This simple approximation omits temperature and state of charge. The intercept need not equal a rested open-circuit voltage. Measured current replay estimates contemporaneous voltage. A separate ridge model forecasts the minimum 100–350 ms ahead from present and past voltage and current at 10 ms intervals. A second screen adds the lower fifth percentile of training residuals in each forecast decile. This is an empirical risk estimate. Two consecutive low estimates trigger a warning on the second sample. Cluster positives up to a second apart. Only a cluster onset 100–350 ms before the trip in the same active segment counts. Sensor latency is unknown.

The comparison ranks unchanged schedules by worst development voltage margin. The screen applies the modeled voltage difference to the observed trace at fixed current requests. This preserves unexplained losses. Negative current can reverse the sign of the difference. Flexible demand can be spread by up to 100 or 250 ms with a soft cap at the training 80th percentile. Overdue work takes priority. Deferred and unfinished charge are in ampere-seconds, which cannot establish equivalent mechanical work. The solver never changes hardware or controller settings. A physical test with matched workloads is needed for performance or safety claims.

The local files include sources.json for input digests, models.json for each training set and fit, calibration.json for development diagnostics, review.json for details and power-N.csv for traces. Index zero is reserved. Scenarios are numbered in displayed order from zero. Blank or NaN estimates indicate unavailable history. A peak between 10 ms samples may be missed. Use the raw controller event timestamp for lead scoring.

## Check an imported assembly against match telemetry

Open the original STEP. In **Projects → … → Attach test data**, select two different WPILOG files up to 128 MB each. For motor replay the first filename in natural order supplies calibration and the second is held back for checking. Attaching again replaces the pair for this STEP workspace. With verified downloads enabled, ask chat to compare remedies and check the prediction against those matches. Open the measured versus predicted chart or watch the comparison directly from the result. **Show files** reveals the trace or the simulated trials, prototype guides and film.

The STEP chat calls the same catalog and run tools. Only the reviewed profile for the exact imported geometry is offered. A different revision, saved move or missing profile blocks reuse. The initial profile covers the 971 championship feeder. It maps roller occurrences, guide corridors, boundaries, motor channel and test conditions. The design prompt contains no product-specific instructions. More assemblies need a reviewed profile in `simulators/<STEP SHA256>.json`. No CAD, telemetry or precomputed scores ship in that file.

- **Roller contact** requires the vision component and FFmpeg. Compare the installed design, a timed reversal and the best CAD-clear prototype using identical sampled starts. The sampling seed differs from the design search. A clear counts every object passing in ten seconds. Simulated failure can mean late delivery or loss as well as a blockage. These tests use prescribed drive and material assumptions.
- **Brownout check** uses JDK 17+ and digest-pinned WPILib BatterySim and WPIUtil. Ask “Can we predict brownouts with these two match logs?” and select **Compare match voltages** in the result. Each match checks a model fitted on the other. The adapter requires matching team, project, event, match type and supply channels, distinct matches, a logged threshold, enabled intervals and controller flags. It estimates voltage from the recorded motor supply currents at that instant. It also scores the default BatterySim parameters. Neither replay provides lead time.
- **Advance warning** is a separate ridge regression using up to 200 ms of logged voltage and partial current history. It predicts the voltage minimum 100–350 ms ahead. The first alarm must start in that window before a controller trip. Positives separated by at most a second form one episode within an enabled segment. Late alarms remain unmatched. Gaps above 100 ms break segments. Select **Show files** for full resolution voltage, warning and event CSVs in log seconds. Effective resistance includes unobserved loads. These are offline estimates with sensor timing uncertainty, unsuitable for protection decisions or claims about a different design.
- **Motor replay** needs a local JDK 17+ on macOS. The adapter downloads only three digest-pinned MapleSim and WPILib libraries and checks them again on reuse. It reads the two attached logs locally. Both must have the expected team and project and different matches at the same event. The agent sees summary metrics. Raw logs stay on the Mac.
- **Interpretation** uses the logged applied voltage to drive a fitted first-order response through MapleSim's motor state. Score enabled, connected samples at 10 ms intervals after 100 ms and at least 2 V in magnitude. The chart samples active periods at reduced density. The check tests motor response. It cannot establish the actual ball count, identify jams, prove the CAD matches the event hardware or validate a hypothetical design.

## The can-opener test

| Question | Useful model | What remains open |
|---|---|---|
| Does the cutter clear the can? | Use the saved STEP assembly and motion sweep. In the tested pose the cutter already touched the lid at 0°. | Rigid contact cannot establish puncture or fracture. |
| How quickly would a lever take up some play? | Pymunk, with a **hypothetical** 0.2 mm approach gap, 100 mm effort arm, 8 mm tip arm, 12 N effort and 0.115 kg uniform equivalent rod. The test reached first contact at about 1.43° and 4 ms. | The real 0.2 mm side clearance measured elsewhere is a different dimension. The proxy omits compliance, grip motion, friction and cutting. Its time is not a prediction of human opening speed. |
| What does it take to cut the lid? | First measure force against travel for representative lids in a controlled fixture. Use those data to calibrate a nonlinear material and contact model if needed. | Material, thickness, edge geometry, support and fracture behavior matter. An uncalibrated solver cannot validate a cutting claim. |
| What slows down a batch? | SimPy with ten units and three assumed stations taking 25, 45 and 15 seconds. The example gives 490 seconds, including filling and draining the line. | Actual setup, capacity and downtime require measured inputs. |

## Integration priorities

**First** use the current CAD, motion, circuit and thermal checks when they resolve the question. Reuse the existing MuJoCo path for suitable robot dynamics. Support ngspice for generated circuits when its executable is available. The two new optional downloads cover a planar lever and a serial process.

**Next** prioritize a tested ngspice distribution, a CalculiX input and result adapter for deformation and stress, and a shared FMI interface for coupled systems. Add a robotics world simulator when sensor or controller behavior matters. Do not install several overlapping rigid-body engines for a single check.

**Specialist work** should use a separately configured solver, licensed installation or explicitly authorized remote job. Keep geometry local unless the user approves transfer. Check licensing, packaging, platform support and resource needs before adding a download. A vendor's published capability does not establish compatibility with a given Mac.

## Survey by engineering question

This is a representative engineering inventory. The linked project and vendor pages describe solver capabilities. The integration choices are Outpace recommendations. Only the first two rows are new downloadable adapters in this release.

| Simulator or toolchain | Best question to ask it | Suggested integration |
|---|---|---|
| [Pymunk](https://www.pymunk.org/en/latest/) | When does a planar mechanism first touch a rigid stop? | **Downloadable** 7.4.0 on Apple silicon with the packaged Python 3.12 runtime. The current adapter models a pivoted lever. |
| [SimPy](https://simpy.readthedocs.io/en/latest/) | Where does a production line queue? | **Downloadable** 4.1.2. The current adapter models serial, single-server stages with fixed times. |
| [MuJoCo](https://mujoco.readthedocs.io/en/stable/overview.html) | How do articulated bodies, joints, contacts and actuators interact? | Existing engine support. Extend the mechanism exporter and test actuator assumptions. |
| [Box2D](https://box2d.org/) | How does a simple planar linkage move? | Alternative to Pymunk if native embedding is needed. |
| [Bullet / PyBullet](https://github.com/bulletphysics/bullet3) | What does a second rigid-body or collision model predict? | Independent comparison for selected cases. |
| [Project Chrono](https://projectchrono.org/) | How does a vehicle interact with terrain or flexible components? | Specialist vehicle adapter. |
| [MBDyn](https://www.mbdyn.org/) | How do constrained multibody dynamics couple to other physical systems? | Specialist input-deck exporter. |
| [Gazebo](https://gazebosim.org/docs/latest/getstarted/) | How does a robot operate with sensors in a simulated world? | Prioritize for robotics users needing a world and controller loop. |
| [Webots](https://cyberbotics.com/) | Can a robot controller complete an environment task? | Alternative local robotics application bridge. |
| [CoppeliaSim](https://www.coppeliarobotics.com/) | Can a manipulator execute a workcell sequence? | Existing application bridge for workcell users. |
| [Isaac Sim](https://developer.nvidia.com/isaac/sim) | Does perception work under changing views and lighting? | Dedicated compatible GPU host with explicit data-transfer approval. |
| [WPILib simulation](https://docs.wpilib.org/en/stable/docs/software/wpilib-tools/robot-simulation/introduction.html) | Does the actual competition robot program respond to simulated inputs? | Team-specific controller integration, separate from mechanical validation. |
| [ngspice](https://ngspice.sourceforge.io/) | Does a circuit meet voltage and transient limits? | Existing optional DC harness verification. Add a reviewed package and more test decks. |
| [KiCad simulator](https://www.kicad.org/discover/spice/) | Does the schematic simulate with the selected component models? | Exchange schematics and SPICE models with the existing application. |
| [Xyce](https://xyce.sandia.gov/) | Does a large circuit benefit from a parallel circuit solver? | Specialist deck adapter with compatibility checks. |
| [PyBaMM](https://pybamm.org/) | How does a battery cell respond to a duty cycle? | Parameterized battery adapter after validating cell parameters. |
| [openEMS](https://www.openems.de/) | How do high-frequency fields behave around a device? | Mesh and port adapter for electromagnetic studies. |
| [Meep](https://meep.readthedocs.io/en/latest/) | How do waves propagate in optical or electromagnetic structures? | Specialist field adapter. |
| [CalculiX](https://www.calculix.de/) | Will a loaded part deflect beyond a specified limit? | Priority structural adapter with mesh convergence and reactions. |
| [Code_Aster](https://code-aster.org/en) | How do structural and thermal effects interact? | Specialist finite-element workflow. |
| [Elmer](https://github.com/ElmerCSC/elmerfem) | What happens when several physical fields interact? | Specialist multiphysics adapter. |
| [SOFA](https://www.sofa-framework.org/) | How do deformable bodies interact in a real-time scene? | Specialist deformable contact research. |
| [Abaqus](https://www.3ds.com/products/simulia/abaqus) | How do large strains, contact or damage affect a component? | Licensed workflow with a calibrated material law. |
| [Ansys Mechanical](https://www.ansys.com/products/structures/ansys-mechanical) | What stresses and deflections develop in a loaded assembly? | Licensed project and report bridge. |
| [COMSOL Multiphysics](https://www.comsol.com/multiphysics) | How does a coupled electrical, heat or mechanical design respond? | Licensed model templates for recurring coupled studies. |
| [OpenFOAM](https://openfoam.org/) | How do flow and cooling change with geometry? | Dedicated meshing and solver environment. |
| [SU2](https://su2code.github.io/) | How does aerodynamic performance respond to shape changes? | Aerodynamics and optimization studies. |
| [Ansys Fluent](https://www.ansys.com/products/fluids/ansys-fluent) | How does an established CFD workflow predict heat and flow? | Licensed specialist bridge. |
| [SimScale](https://www.simscale.com/) | Would a managed remote analysis help with a large model? | Optional external service only after upload and cost approval. |
| [EnergyPlus](https://energyplus.net/) | How does a building design change heating and cooling demand? | Building-specific interface and load assumptions. |
| [OpenModelica](https://openmodelica.org/) | How do mechanical, electrical and control subsystems interact? | Prioritize a reusable systems interface. |
| [Simscape](https://www.mathworks.com/products/simscape.html) | How does a physical plant behave with its controller? | Licensed user-installed environment. |
| [Dymola](https://www.dymola.com/) | How do existing Modelica system models behave together? | Licensed environment or trusted model exchange. |

## What each adapter must do

1. Declare its exact supported question, units, version, prerequisites and resource limits.
2. Resolve CAD occurrences, coordinate frames and revision. Ask for missing facts that could change the decision. Keep assumptions visible.
3. Run a bounded local case or request permission for an external resource. Reject unknown code and unsupported inputs.
4. Save the inputs, solver version, observations, limitations and check status. Keep the specific result linked to the chat and version.
5. Compare a small reference case with an independent calculation. Refine the time step or mesh and validate important claims against physical observations.

For interoperable systems, consider [FMI](https://fmi-standard.org/) and [FMPy](https://fmpy.readthedocs.io/en/latest/). FMI is an exchange standard. Treat a supplied model unit that contains native code as executable software. Do not automatically execute an arbitrary file from a chat.
