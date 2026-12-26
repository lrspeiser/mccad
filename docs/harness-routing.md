# Harness routing and passive DC simulation

Outpace uses a signed board-fit review to locate the actual PCB connector and its approach direction. It reads pin nets from the pinned KiCad revision, compares them with the declared remote pinout, and builds a smooth cable solid for each provided route. The Mac **Harness** inspector can switch between the actual swept options and highlight the obstruction or failed constraint.

[Watch the 28-second replay](../examples/milestones/34-harness.mp4) · [Download STEP, cut list, SPICE and check results](../examples/sensor-harness.zip)

The [synchronized connector workflow](electromechanical.md) runs these same cable checks against the proposed panel opening and bracket before accepting the native revision.

## Plan and compare cable routes

| Operation | MCP | HTTP |
| --- | --- | --- |
| Check pin mapping, bends, interference and plug withdrawal | `harness_plan` | `POST /v2/eda/harness` |
| Export the checked DC loop and verify it optionally | `simulation_export` | `POST /v2/analysis/simulation-export` |

1. Use `mcad_ecad_check` to pin the board, enclosure, connector envelope and connector access direction. Give the resulting handle to `harness_plan` along with the footprint reference and plug dimensions, termination and straight service travel. The plug face and direction follow the signed footprint, board pose and connector envelope.
2. Declare the remote endpoint, its unit entry direction and pin-to-net map. Enter each wire’s source and remote pins, AWG, color, insulated diameter, strip length, optional service allowance and contact resistance. The tool matches each connection to the source PCB pad and refuses to issue a cut list for a mismatched pin map.
3. Supply the bundle diameter, minimum bend radius and required clearance. Pass one or more alternatives with `id`, `via_mm` and `bend_radius_mm`. Waypoints and the remote endpoint use the assembly’s millimeter world frame. Outpace connects the points with tangent straight segments and circular arcs, checks the remaining straight lengths, sweeps the round cable body, and tests it against the installed solids. It also tests a distinct swept plug cylinder over the declared straight withdrawal travel. [CadQuery sweep API](https://cadquery.readthedocs.io/en/stable/classreference.html)
4. Open a candidate in the Mac **Harness** picker. Every buildable option has its own checked STEP and viewer file. When a route passes, the shortest passing option supplies the selected cable and centerline STEP and the per-wire cut list. Cut length includes the routed centerline, declared service allowance and two strip allowances.

The fit model represents one point-to-point round cable bundle and a cylindrical plug envelope. The board-side envelope and mating frame come from the signed board fit. The remote position and entry direction are declared inputs. Functional service-loop motion, branching, strain relief loading, real installed connector models and fabrication qualification need separate evidence.

## Export a DC loop from a checked cable

Pass the checked harness handle, two distinct wire IDs, a source voltage and a resistive load to `simulation_export`. The export carries the PCB, cable and centerline STEP, cut data, fit evidence and a runnable `harness.cir` deck. It computes the resistance from nominal annealed copper at 20 °C and adds the supplied contact resistance. Set `verify_ngspice: true` to compare ngspice with the analytical DC result. The server uses a separately installed `ngspice` on `PATH` or the local `MCCAD_NGSPICE` setting. The circuit uses the declared source and load to measure wire loss. [NIST Copper Wire Tables](https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf) · [ngspice batch output](https://nmg.gitlab.io/ngspice-manual/analysesandoutputcontrol_batchmode/batchoutput.html)

The sensor harness demo authors its guard and enclosure, imports and moves the KiCad connector, and tests three cable options. The direct cable hits the guard. A detour with 2 mm bends fails the 4 mm requirement. The 4 mm detour clears with a 68.13 mm centerline and 1.50 mm nearest modeled gap. Its 5 V, 15 Ω DC example has a 15.8 mV wire drop.

Reproduce it with `python -m examples.harness_route /path/to/empty-workspace --ngspice`. Use `--app-executable /Applications/Outpace.app/Contents/MacOS/McCAD` for the bundled engine. The demonstration uses declared crimp and contact inputs.
