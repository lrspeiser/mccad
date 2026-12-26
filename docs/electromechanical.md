# Synchronized board and enclosure revisions

Outpace can preview a connector move, move the linked enclosure opening and bracket, and regenerate cable geometry, cut lengths, PCB exports and a passive DC model. The mechanical project advances after approval of the passing package. Its accepted revision records the exact board checksum. [Watch the assembly and repair](../examples/milestones/48-electromechanical.mp4) · [Download the editable project, CAD, fabrication and solver files](../examples/electromechanical-fixture.zip)

## Plan and accept a change

| Step | MCP | HTTP |
| --- | --- | --- |
| Stage all outputs from one pinned base | `electromechanical_plan` | `POST /v2/eda/change/plan` |
| Accept the checked package | `electromechanical_commit` | `POST /v2/eda/change/commit` |
| Inspect diagnostics and retrieve the files | `issue_list`, `artifact_manifest`, `artifact_read` | `POST /v2/review/issues`, `POST /v2/artifacts/manifest`, `POST /v2/artifact` |

Begin with a passing `mcad_ecad_check` review of the accepted native project revision. Give the plan that review handle, the connector reference, its expected side and pin nets, and the new absolute KiCad position. Identify the wall occurrence, its box cutter and the bracket occurrence. Declare the harness socket, pin mapping, waypoint alternatives and DC load. The program maps the board displacement into the native part and frame coordinates and snaps the linked dimensions to the compiler's 1 µm grid. A supported opening is a direct box cut in a wall with one placement. Shared walls and cutters need an explicit modeling change before they can be linked.

The preview retains the results for the old wall and its repaired geometry. It checks the revised pinout, plug withdrawal and exact swept route. Optional manufacturing review runs the KiCad CLI and packages Gerber and drill files with the board STEP, placement table, BOM and pin netlist. A passing route supplies the cut data and SPICE deck. Set `dc.verify_ngspice` to compare the generated deck with the resistance calculation. [KiCad CLI reference](https://docs.kicad.org/10.0/en/cli/cli.html)

Accept one passing preview by handle. The commit verifies the packaged file hashes, then applies the exact native command against the pinned project head. The new revision records the PCB and optional schematic checksum. The downloadable example includes the exact manifest named by the approval receipt. Share the native project with the PCB and other files in the checked package. The updated Mac chat profile can stage the same option and present the checked assembly after approval.

## Sensor module qualification

Moving J1 by 10 mm reanchors both routed trace ends. Applying that move alone makes its envelope overlap the original wall by 56 mm³ and blocks its withdrawal corridor. The linked wall cut and bracket move by the same displacement. The direct cable then hits the bracket, and the tight alternative falls below the minimum bend radius. The accepted detour has a 68.13 mm centerline and 1.50 mm of modeled clearance.

| Check | Observed result |
| --- | --- |
| Connector on the wrong face | Pinout validation flagged the back-side footprint. |
| Swapped pins | The package was blocked and withheld the cut list and SPICE deck. |
| Trapped direct cable | The exact swept body intersected the bracket and the package was blocked. |
| Final PCB | KiCad 10.0.8 reported zero DRC errors at the selected severity and produced two-layer Gerber and drill files. |
| Independent CAD readback | Gmsh reopened nine assembly solids, the separate bracket, board and cable, and measured the 68.13 mm STEP centerline. |
| Final harness | At 5 V with a 15 Ω load, the calculated wire drop was 15.8 mV. ngspice reproduced approximately 4.98423 V across the load and 0.33228 A loop current. |
| Published circuit reference | The generated deck format reproduced 0.1 A through the 90 Ω equivalent series circuit and 1 V across its 10 Ω element. [OpenStax, Example 10.2](https://openstax.org/books/university-physics-volume-2/pages/10-2-resistors-in-series-and-parallel) |

The circuit check covers the declared passive harness and load. The fixture supplies a PCB layout and declared pinout. The [steady thermal benchmarks](thermal-analysis.md) verify a single-solid solver. Schematic authoring, broader harness topologies, coupled thermal studies and hardware qualification remain open in M3.

## Replay

Run from the repository root with the model compiler built, KiCad CLI available through `MCCAD_KICAD_CLI` or `PATH`, and ngspice available through `MCCAD_NGSPICE` or `PATH`. Use a new workspace directory.

```sh
uv run --locked python -m examples.electromechanical_gate out/sensor-module --external
uv run --locked --extra fea python -m examples.electromechanical_readback out/sensor-module
.tools/film/bin/python -m examples.film.electromechanical_gate out/sensor-module out/48-electromechanical.mp4
```
