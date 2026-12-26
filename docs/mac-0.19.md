# Outpace for Mac · archived 0.19.0 pilot

This pilot predates the Outpace rename. For the current version, [download Outpace](https://outpace.is/). The archived commands below use the original filenames.

[Archived pilot download](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.0/McCAD.zip) · [Checksum and release notes](https://github.com/lrspeiser/outpace/releases/tag/mac-v0.19.0) · [Watch the packaged CAD replay](../examples/milestones/52-mac-release.mp4)

Expand the ZIP and move the app into Applications. Open a `.mccad` archive from Finder, or use **Open CAD** in the app to bring in a project or STEP. The Mac app bundles the viewer, CAD compiler, geometry and solver runtime, and a local MCP server. Copy the configuration in the viewer's connection panel to add the bundled MCP server to an external agent. A private HTTPS workspace remains available for teams that want a shared server. [Mac workflow](mac-app.md) · [Private team setup](team-review.md)

## What was exercised

| Path | Recorded result |
| --- | --- |
| Upgrade and offline recovery | 0.19.0 reopened a workspace from 0.18.0. A clashing preview stayed blocked, and a checked repair survived a forced server exit and committed after restart with a 15 mm STEP gap. The original archive reopened with a 27 mm gap in a separate workspace. |
| Finder and exact sheet CAD | Finder opened the editable four-bend guard in a fresh workspace. The viewer loaded the original revision and both solids. The rebuilt guard retained its four bends, six holes and 3.00 mm installed clearance. |
| Thermal solver | The bundled runtime generated STEP, ran both meshes offline and produced the temperature field and VTK data. Its peak was 33.54 °C against a 40 °C limit. |
| Design search | CPU and bundled Metal each screened 8,192 designs and produced the same 10-candidate frontier and the same checked finalist. |
| Electronics | The bundled MCP server applied a coordinated connector, wall, bracket and cable revision and exported its passive DC model. External KiCad DRC and ngspice verification have their own replay. |
| From-scratch robot | The packaged MCP service generated a 212-solid cargo-robot design and returned assembly STEP, the viewer file, a purchase list, deck DXF and a shop drawing from a typed brief. The offline case uses equipment envelopes. |
| Team connector | Two packaged MCP clients reached one private HTTPS workspace, received identical archives and exercised stale-write rejection and access revocation. Both clients ran on the same Mac. |

The build targets macOS 14 and Apple silicon. The bundled arm64 Mach-O deployment targets were inspected, and the release workflows were run on one Apple silicon Mac with macOS 27.0.1. An actual 14.x install, multi-Mac use, broader accessibility testing and live subscription-backed chat remain open. [Release artifact record](../examples/mac-0.19.0-release.json) · [Chat provider status](chat-providers.md)

## Repeat the package checks

```sh
MCCAD_MAC_SIGN_ID='Developer ID Application identity' /bin/bash desktop/build-mac.sh /path/to/McCAD.app
MCCAD_MAC_NOTARY_PROFILE='profile-name' /bin/bash desktop/notarize-mac.sh /path/to/McCAD.app /path/to/release
uv run --locked python -m desktop.qualify /path/to/previous/McCAD.app /path/to/McCAD.app /path/to/offline-check
uv run --locked python -m desktop.qualify_product /path/to/McCAD.app /path/to/product-check --finder
uv run --locked python -m examples.electromechanical_gate /path/to/eda-check --app /path/to/McCAD.app/Contents/MacOS/McCAD
uv run --locked python -m examples.team_review --app /path/to/McCAD.app/Contents/MacOS/McCAD --output /path/to/team-check
```

The signing script uses the configured Developer ID identity. Apple notarization, ticket stapling and Gatekeeper assessment run on the packaged application. Finder and MCP qualification use new workspaces. [Apple distribution workflow](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)
