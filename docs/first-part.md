# From sketch to checked STEP

[Watch the 19-second replay](../examples/milestones/18-first-part.mp4) · [Download the fixture STEP, GLB and editable source](../examples/first-part.zip) · [Replay script](../examples/first_part.py)

The MCP client solves a rectangular outline and circular bore, extrudes the plate, cuts the hole and places two occurrences on an optical bench. The initial plate is 50.8 × 30 × 6 mm. Changing the width to 75 mm places the two solids in conflict. The exact kernel reports 900 mm³ of common volume and names both occurrences.

Two repaired placements clear the interference. The demo chooses the smaller footprint by setting the second occurrence's local X coordinate to 90 mm. The accepted revision rebuilds to assembly and part STEP files, an editable normalized source graph, a GLB, a model BOM and signed checks. The Mac review window can open any signed option with `desktop_present` and highlights the exact conflict participants.

The archive includes FreeCAD 26.3 and Gmsh 4.15.2 readbacks of its assembly STEP. FreeCAD reopened two valid solids and confirmed the 15 mm gap. Gmsh independently imported those volumes and generated a 2,182-element volume mesh. Both applications use the OpenCASCADE kernel family. Each readback record includes the STEP checksum and measured bounds. [FreeCAD Part import](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Part_Import.md)

## Run the workflow

After the [local install](revisions.md#install), choose an empty demo workspace.

```sh
uv run --locked python -m examples.first_part out/optical-locator
```

Add `--app-executable /path/to/Outpace.app/Contents/MacOS/McCAD` to use the bundled Mac engine. With the app running against the same `MCCAD_OUT`, you can inspect the preview and final model in the window. The script keeps account credentials and signing keys out of the export. Use `artifact_read` to transfer individual files from a running workspace.

| Step | MCP | HTTP |
|---|---|---|
| Solve an anchored rectangle or circle | `sketch_solve` | `POST /v2/sketch/solve` |
| Build and check a trial against a named project and base | `change_preview` | `POST /v2/changes/preview` |
| Accept one passing preview by its handle, project and proposed revision | `change_commit` | `POST /v2/changes/commit` |
| Rebuild and check the chosen files | `revision_build` | `POST /v2/build` |

An incomplete sketch returns its unresolved dimensions. Contradictory dimensions return the conflicting input indexes. The `sketch.dimension` operation updates a named dimension on an existing rectangle or circular feature. `occurrence.place` sets the position in the occurrence's parent frame in millimetres.

A preview records the proposed revision SHA, base, changed dependencies, exact interferences and file hashes. The project head advances when the signed preview is accepted. A stale base, unexpected project or revision, modified command, or solid interference blocks acceptance. Repeating the same accepted command returns its original revision. The existing `revision_write` path remains available for callers saving a draft directly.

This pass covers anchored, axis-aligned rectangular and circular profiles and linear project history. The [line-and-arc sketch pass](constrained-sketch.md) adds named point relations and direct inspector edits. The [feature stack pass](feature-stack.md) adds dependency-aware ordered edits. Arbitrary topology remapping and live subscription qualification remain on the [roadmap](roadmap.md).

## Reproduce the video

```sh
.tools/film/bin/python -m examples.film.first_part \
  out/optical-locator out/optical-locator/replay.mp4
```

Use the [film environment](milestones.md#reproduce-the-film). The outline and circle follow the stored profile dimensions. Each solid is rendered from the verified GLB emitted by the corresponding CAD preview. The red finish marks a participant in the reported interference. The report's overlap volume comes from the solid kernel.
