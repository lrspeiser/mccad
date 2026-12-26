# Parallel-axis sheet folds

A native `sheet_fold` describes one strip with up to eight parallel bends and up to twelve round through-holes on its straight flanges. The same feature produces a folded solid and a developed blank. The Mac feature inspector exposes the editable dimensions and opens the checked flat DXF or STEP. [Watch the 32-second guard replay](../examples/milestones/51-sheet-fold.mp4) · [Download the editable guard and drawing package](../examples/sheet-fold-guard.zip)

## Model and edit the strip

Specify width, thickness, ordered flange lengths, and one fewer bend than flanges. Flange lengths run from an end or tangent to the next tangent or end. Each bend supplies its inside radius, signed turn and K-factor. The first flange runs along local +X. The bend axes are parallel to local Y, and a positive first turn goes from +X toward +Z. A hole identifies its one-based flange, offset from its start, coordinate across the strip and radius. The compiler rejects holes that touch a flange boundary or another hole. The solid builder also checks self-intersection and verifies volume against the actual mid-thickness profile and cutouts. [Typed model](../contracts/model.json)

Read `model_tree` for the available controls. Use `feature.dimension` in a `change_preview` and accept the checked revision with `change_commit`. Global controls are `width` and `thickness`. Use `section` with a one-based index into the relevant list for `flange_length`, `bend_radius`, `bend_angle_deg`, `bend_k_factor`, `hole_offset`, `hole_across` and `hole_radius`. Use `feature.replace` to add or remove a flange, bend or hole.

## Retrieve the fabrication geometry

Build the accepted revision and retrieve the signed files with `artifact_manifest` and `artifact_read`. A part whose terminal feature is a sheet fold includes the following files.

| File | Contents |
| --- | --- |
| `part-<part>.step` | Folded solid, with holes normal to their own flanges |
| `flat-<part>.step` | Developed sheet blank at the declared thickness, with holes |
| `flat-<part>.dxf` | Millimetre cut outline and holes on `CUT`, with separate `BEND_UP` and `BEND_DOWN` centerlines |
| `flat-<part>-bends.csv` | Bend direction, radius, K-factor, allowance and the tangent and centerline coordinates in flat X |
| `flat-patterns.json` | Flat dimensions, flange intervals, ordered bends, hole locations, and artifact hashes |

Each flat bend allowance is `abs(angle in radians) × (inside radius + K × thickness)`. The flat centerline bisects that allowance. Round holes keep their flange-local coordinates through development. The flat geometry uses the specified neutral axis. The folded STEP models the declared wall thickness around the inside radius. Outpace verifies each volume against its own formula. [Autodesk sheet-metal rules](https://help.autodesk.com/cloudhelp/ENU/Fusion-Sheet-Metal/files/SM-RULES-REF.htm)

The bend table follows the strip from its first edge. Bend tooling, order of operations, springback, relief geometry, cross-axis bends and machine qualification remain open.

## Guard verification

The four-bend guard initially overlaps a modeled component envelope by 1,205.59 mm³. Increasing both side flanges from 14 to 19 mm raises the roof to 28 mm and restores 3.00 mm of clearance. The accepted blank is 146.808 × 40 mm. The example opens both STEP variants in Gmsh, independently reads all four bend directions and six holes with `dxf-parser`, and restores the editable history in a separate workspace. A STEP-backed PDF verifies the folded width, height and overall span. [Gmsh CAD tools](https://gmsh.info/doc/texinfo/gmsh.html) · [DXF parser](https://github.com/gdsestimating/dxf-parser)

```sh
npm install --prefix .tools/sheet-fold-dxf --ignore-scripts --no-audit --no-fund dxf-parser@1.1.2
uv run --locked --extra fea python -m examples.sheet_fold_demo out/sheet-fold \
  --dxf-parser .tools/sheet-fold-dxf/node_modules/dxf-parser --zip out/sheet-fold-guard.zip
.tools/film/bin/python -m examples.film.sheet_fold out/sheet-fold out/51-sheet-fold.mp4
```
