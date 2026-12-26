# Mechanical CAD qualification

This suite runs the enclosure, display mount, precision fixture and FRC cargo briefs through a real MCP client. It checks five revised assemblies and restores each accepted `.mccad` archive in a separate workspace. The FRC case uses Outpace's modeled hardware and equipment envelopes. It runs offline with the detailed vendor STEP option off. [Watch the 31-second replay](../examples/milestones/47-mechanical-gate.mp4) · [CAD, drawings and readback evidence](../examples/mechanical-cad-suite.zip)

| Accepted assembly | Part-definition STEP files | Placed solids | Change exercised |
|---|---:|---:|---|
| Instrument enclosure | 6 | 14 | Revise the case, connector opening and board clearance |
| Round display mount | 2 | 3 | Rebuild for a larger display and taller laptop |
| Panel display mount | 2 | 3 | Repeat the brief with a panel-side design |
| Probe fixture | 5 | 5 | Resize the base and repair the guide-to-seat fit |
| FRC cargo base | 42 | 212 | Grow the frame and revise the payload deck |

Gmsh imported all five assemblies and all 57 part-definition files. The corpus contains 55 distinguishable part volumes at 0.001 mm³ resolution. The verifier compares each reopened solid with its expected centroid and volume at limits of 0.001 mm and 0.001% relative error. Blender imported all five review GLBs for the replay. Poppler rendered the requested drawing PDFs. The readback also parses DXFs and checks CSV fields and row structure. Outpace restores the five editable archives with the exact accepted revisions. Gmsh uses the OpenCASCADE kernel family, as does Outpace. The DXF syntax check uses the same ezdxf library as the exporters. [Gmsh CAD import and volume measurement](https://gmsh.info/doc/texinfo/gmsh.html#index-gmsh_002fmodel_002focc_002fgetMass)

The general editor also reproduced the complete revised FRC CAD graph from the original through one atomic preview and acceptance of 291 typed operations. It applied 126 feature replacements, 162 occurrence moves and three frame moves. `assembly.frame.place` moves an existing frame in its parent's coordinates, with optional rotation. Its parent and dependent occurrences are resolved by the existing assembly compiler. The change contract allows up to 384 operations against one pinned base. The synthesized robot remains the source for the robot's engineering and purchasing package.

## Observed failures

| Injected case | Observed result |
|---|---|
| Oversize probe guide | Exact overlap with the seat appeared as `SOLID_INTERFERENCE`, with links to both occurrences. The accepted repair reopened clear. |
| Guide-to-seat tolerance | The nominal gap passed. The worst-case stack returned `TOLERANCE_LIMIT`, linked to the guide and seat. |
| Thin stock assignment | The packet and preflight linked the stock mismatch to the base. Correcting the blank cleared that issue. The other components still carry stockroom quantity checks. |
| Stale alternative | The edited branch rejected the second approval with `STALE_BASE` and retained its accepted head. |
| Unsupported dimension | The feature plan rejected a non-editable loft dimension with `FEATURE_DIMENSION`. |
| Changed-face identity | The metrology replay returned an ambiguous reference for manual remapping. |

The suite verifies the signed diagnostics and the geometry links supplied to review clients. Full interaction through each native inspector, DXF verification in a different CAM tool and independent shop handoff remain open before primary-CAD release.

## Replay

Run from the repository root after building the locked Rust model compiler. The reader uses the `fea` environment for Gmsh and Poppler's `pdftoppm` on `PATH`. The film uses the existing isolated Blender environment.

```sh
uv run --locked --extra fea python -m examples.mechanical_gate out/mechanical-gate
uv run --locked --extra fea python -m examples.mechanical_review out/mechanical-gate
uv run --locked --extra fea python -m examples.mechanical_readback out/mechanical-gate --package
.tools/film/bin/python -m examples.film.mechanical_gate out/mechanical-gate out/47-mechanical-gate.mp4
```

The ZIP contains editable projects, assembly and part STEP, viewer GLBs, drawings, DXFs, purchasing and inspection worksheets where generated, the typed edit batch and a checksum for each archived file. The report includes the observed importer errors, revision IDs and issue records.
