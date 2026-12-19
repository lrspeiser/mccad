# Manufacturing files in Outpace

Select a part in the model and choose **Files** in the pane below it. For the full list or assembly BOM, use **Make → Other equipment**. You can also ask Agent for the part and process. Ask to print a multi-part assembly to see a visual selection of the parts. **Make → 3D print → Slice in Bambu Studio** can arrange multiple copies on a single editable plate using saved presets. **Other equipment** provides individual parts at full scale in the formats below. Use the BOM for counts, including repeated occurrences. Downloading files needs no machine configuration and makes no changes to the design.

| Process | Shop request files | Additional files and checks |
| --- | --- | --- |
| 3D print | STEP or STL | Unsliced 3MF with no printer settings. STL coordinates are in mm. Check bed orientation in the slicer. |
| CNC router | STEP, DXF for a verified flat profile | Send STEP for 3D preview or AutoCAM. Blind pockets and tapers need depth information. |
| Laser | SVG or DXF | Millimetre dimensions, closed contours and circular arcs. Check scale, kerf and stock. |
| Waterjet | DXF | Verify pierces and taper with the shop. |
| Mill | PDF | STEP reference, overall dimensions, top opening table and full circular edges when available. |
| Lathe | PDF and STEP | Check turning axis, axial positions, workholding and secondary operations. |
| Sheet metal | DXF, STEP and PDF | Native folded parts include the developed blank and separate bend layout. Keep bend lines out of the cutting job. |
| Injection molding | STEP and PDF | Review draft, walls, shrinkage and tooling with a supplier. |
| Supplier | Single-part ZIP with BOM, STEP and drawing | Includes eligible flat profiles and a review record. |
| Assembly BOM | CSV | Part Name, Part Number, Quantity, Material, Vendor, Description, Thickness, Tolerances, Finish. Unknown fields are blank. Thickness, when provided, is explicitly in inches for import. |

The first five shop intake formats for print, router, laser, mill and lathe follow the Spartans Hub request and BOM import rules. Upload a supported individual file to a request form. The ZIP is for saving or sending the complete package. Shop-specific programs, controller setup, tool libraries and uploads stay with the shop. An approved three-axis LinuxCNC workflow is available separately through [CAM](cam.md).

## Agent and desktop MCP

Agent has three tools on the visible version. `manufacturing_parts` lists IDs and occurrences. `manufacturing_review` checks whether a thin-axis extrusion reproduces the part and supplies current mass and illustrative sourcing costs. `manufacturing_export` returns cards for the selected version. For verified through cuts the review includes contour count, total perimeter and rectangular blank area. Optional `cutting_rates` supplies a process (laser or waterjet), setup per batch, material per square metre, cutting per metre, start cost per contour and handling per piece, all in USD. The resulting scenarios use explicit rates and BOM quantities for 1, 100 and 100,000 assemblies. Ask for an editable alternative to change geometry. Confirm any assumptions and review the new version before using its files.

Desktop MCP clients call `make_guide_read` to get the run and part IDs. Call `export_manufacturing_files` with the same project, branch and run. For example, the choice within the request can be

```json
{"part":"part:arm","process":"router","material":"6061-T6 aluminum"}
```

Supported process values are `print`, `router`, `laser`, `waterjet`, `mill`, `lathe`, `sheet`, `mold`, `supplier` and `bom`. Use only `{"process":"bom"}` for the assembly CSV. Per-part requests accept optional `material`, `tolerances` and `finish`. The receipt includes `request_files`, filenames, checksums and a folder ID under the local workspace's `desktop/manufacturing`. Recheck hashes before opening. Unpack the ZIP for the review record. A downloaded copy remains independent of chat history.

## Scope

The file tool uses the selected run's stored part geometry. It requires a project preview or revision with individual part exports. Constant-thickness profiles must have supported straight or circular edges and pass a solid comparison plus DXF readback. A modeled sheet development takes precedence. A failed check blocks a 2D cut and leaves STEP available through a suitable process. The check cannot certify manufacturability. A PDF is a review drawing in millimetres. Specify functional fits, tolerances, finishes and all missing operations before releasing a part. No quotes, toolpaths, physical tests or orders result from an export.
