# Edit a line-and-arc sketch

[Watch the 24-second replay](../examples/milestones/21-constrained-sketch.mp4) · [Download STEP, GLB and editable source](../examples/arc-guide-fixture.zip) · [Replay script](../examples/constraint_path.py)

Outpace builds a guide with three straight edges, a circular arc and a separate bore. The sketch solver finds a missing horizontal degree of freedom and names two conflicting reach constraints when both are supplied. A solved sketch keeps its named relations in the editable source. The native kernel makes a closed wire, extrudes it 8 mm and cuts the bore.

Increasing the straight reach from 60 to 74 mm causes 832.9 mm³ of solid overlap with the stop. Outpace blocks that preview from being accepted. A guide with 63 mm of reach fits the original stop position. Moving the stop to X = 94 mm keeps the full 74 mm reach. The selected assembly STEP reopened as two solids in Gmsh 4.15.2 with a 5 mm gap. The replay shows edges sampled from the first part STEP and renders each solid option from its checked GLB.

## Edit dimensions

In the Mac app, open a saved native revision, choose **Inspector → Features**, expand the sketch feature and select a dimension. Enter a new value and choose **Check preview**. **View** opens the rebuilt solids and **Apply** accepts the passing revision and exports STEP. This workflow runs locally with the same project, base revision and checks used by MCP.

Use `sketch_solve` or `POST /v2/sketch/solve` with `profile: "path"`. The path contains named points, an ordered closed loop and a map of named constraints. Constraints use millimetres and a 1 µm grid. `z` and `height` accept the standard length object with units.

| Constraint | Meaning |
|---|---|
| `x`, `y` | Fix a point coordinate to a signed length. |
| `dx`, `dy` | Set the signed offset from the first point to the second. |
| `horizontal`, `vertical` | Align two points on one axis. |
| `coincident` | Put two points at the same coordinates. |

A line uses a start and end point. An arc adds a through point. Adjacent segments share endpoint IDs. Points used only by constraints can serve as construction references. A valid solution emits `sketch_extrude` with the original relations. Send it in a source graph to `change_preview` or edit a named length with a `sketch.dimension` operation. The exact build checks for degenerate and self-intersecting geometry before returning review files.

Use a [feature stack](feature-stack.md) to add ordered bores and corner treatments to a sketch extrusion. The solver covers axis-aligned relations and signed projected distances on 2D points. Angles, tangent and radius constraints, nested loops and associative projections from other features remain open. A circle can use the existing circle profile and a cut operation, as the bore does in this fixture.

## Reproduce the fixture

```sh
uv run --locked python -m examples.constraint_path out/arc-guide
.tools/film/bin/python -m examples.film.constraint_path \
  out/arc-guide out/arc-guide/replay.mp4
```

Use an empty workspace. The [film setup](milestones.md#reproduce-the-film) is optional. To replay through a signed Mac app's bundled MCP engine, append `--app-executable /path/to/Outpace.app/Contents/MacOS/McCAD` to the first command.
