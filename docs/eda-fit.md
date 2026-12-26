# KiCad board revisions and enclosure fit

Outpace imports KiCad board bytes and an optional companion schematic, records their hashes, and extracts the footprint coordinates, pin nets, Edge.Cuts and drill positions. It builds and reopens a board STEP, then checks the placed board and declared component envelopes against native CAD or a checked exchange assembly.

[Watch the connector move and enclosure repair](../examples/milestones/33-eda-fit.mp4) · [Download KiCad, STEP, Gerber, drill and fit evidence](../examples/sensor-interface-eda.zip)

Use the [synchronized electromechanical workflow](electromechanical.md) when a connector move should also update a linked native opening, bracket and harness before the project revision is accepted.

## MCP and HTTP workflow

| Operation | MCP | HTTP |
| --- | --- | --- |
| Upload board and optional schematic | `artifact_register` | `POST /v2/artifacts/register` |
| Import and preserve the board revision | `eda_import` | `POST /v2/eda/import` |
| Read footprint, pin, outline, drill and trace data | `eda_design_read` | `POST /v2/eda/read` |
| Preview a supported connector translation | `eda_plan` | `POST /v2/eda/plan` |
| Compare pinouts and run optional KiCad checks | `eda_validate` | `POST /v2/eda/validate` |
| Check the placed PCB, access volumes and round mounts | `mcad_ecad_check` | `POST /v2/eda/fit` |
| Export native KiCad, PCB STEP, placement, net and optional fabrication files | `eda_export` | `POST /v2/eda/export` |

Upload files as `kicad_pcb` and optionally `kicad_sch`. Call `eda_import` with their registered size and SHA-256, then use the signed handle for subsequent calls. The Mac app also opens a `.kicad_pcb` directly. Source bytes and proposed edits are retained in separate signed bundles.

For `eda_plan`, give the footprint reference and its new absolute KiCad `[x, y]` position in millimeters. The first profile translates front-side SMD footprints on straight-trace boards. It reanchors trace ends that meet their pads and refuses moves when it cannot identify the attachments. Pad numbers, declared net connections, footprint rotation and unrelated source text are preserved. Recheck routing with KiCad after a move.

For `mcad_ecad_check`, give the signed board handle, the checked mechanical source and its board pose. Subtract `board_datum_mm` from the absolute KiCad point and flip Y to map it to CAD before applying `board_pose`. Explicit footprint envelopes add inspectable solids, and an optional axial access prism checks the plug approach. A mount links one round board drill to a cylindrical mechanical occurrence and checks radial clearance and engagement. Results identify the affected occurrences. Select an issue in the Mac **Electronics** inspector to highlight them. The fit uses the specified body envelopes and approach volumes. The envelope `basis` documents the dimensions used.

KiCad checks and fabrication exports use a separate KiCad CLI installation. Outpace discovers `kicad-cli` on `PATH`, checks the usual Mac app path, or uses the local `MCCAD_KICAD_CLI` setting. Request `kicad: true` for board DRC and flat companion schematic ERC and parity. Request `manufacturing: true` for two-layer Gerber and drill review outputs. The report carries the KiCad version and the status of each check. Hierarchical schematic libraries, automatic routing, complete installed connector models and harness routing remain open. [KiCad board format](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/) · [KiCad CLI reference](https://docs.kicad.org/10.0/en/cli/cli.html)

## Reproduce the sensor interface

Run `python -m examples.eda_fit /path/to/empty-workspace --kicad` with KiCad CLI on `PATH`. Add `--app-executable /Applications/Outpace.app/Contents/MacOS/McCAD` to exercise the bundled engine. The connector moves 10 mm along the KiCad Y axis and reanchors two traces. Its body intersects the old wall by 56 mm³, and the plug approach also intersects the wall. Moving the enclosure opening resolves both. The paired mount retains 0.15 mm radial clearance in the model. KiCad 10.0.8 checks the revised board for DRC errors. This fixture provides a PCB layout and declared pinout.

Independent KiCad STEP export reproduced the in-plane spans and drilled area. The Outpace fit solid uses the board’s nominal 1.60 mm thickness. The KiCad board-only export models the 1.51 mm dielectric core in this example. The evidence ZIP includes both files and the comparison. [KiCad stackup example](https://docs.kicad.org/9.0/en/getting_started_in_kicad/getting_started_in_kicad.html)
