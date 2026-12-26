# STEP-backed shop drawings

Generate a vector PDF of the assembly and selected parts from one accepted native revision or a checked exchange STEP. Each sheet uses model-space dimensions from the reopened solids. The input revision, direction and units stay attached to the drawing package. [Watch the fixture replay](../examples/milestones/27-shop-drawing.mp4) · [Download PDF, STEP, DXF and dimension checks](../examples/counterbore-shop-drawing.zip)

| Operation | MCP | HTTP |
|---|---|---|
| Measure the model, check declared spans and resolve sheets | `drawing_plan` | `POST /v2/drawings/plan` |
| Generate the drawing bundle and sign its artifact manifest | `drawing_generate` | `POST /v2/drawings/generate` |

The example fixture starts with two 10 mm blanks. The drawing case flags a 12 mm requirement. Outpace rebuilds the native plates to the required thickness, drills and finishes the counterbored parts, and reruns the drawing check on the accepted revision. To reproduce it from a checkout, build the Rust compiler and run `python -m examples.shop_drawing /tmp/mccad-shop-drawing-example`.

## Select the sheets

A native source supplies the project, branch and revision. A part sheet names a native part definition in its local frame. Specify `{"kind":"exchange","handle":"<checked export handle>"}` for imported CAD. The handle comes from `cad_export` or a published assembly edit. Supply the exact occurrence ID for an imported part sheet. An assembly sheet uses the installed positions of the accepted assembly. Up to 16 sheets can be selected per request.

```json
{
  "source": {
    "kind": "native",
    "project": "counterbore-fixture",
    "revision": "<accepted SHA-256 revision>"
  },
  "sheets": [
    {"target": "assembly"},
    {
      "target": "part",
      "part": "plate",
      "checks": [{"axis": "z", "nominal_mm": 12, "tolerance_mm": 0.02}],
      "section": {"axis": "y", "at_mm": 12, "dxf": true}
    }
  ]
}
```

A plan gives overall spans, declared dimensional comparisons, circular internal openings on the upper XY face, and section boundaries. Pass the returned `plan_sha256` as `planned_sha256` when generating to bind the drawing request to the reviewed inputs and measurements. A failed span stays visible in the report and PDF. The run remains available for review of the discrepancy.

## What the files contain

- `drawing.pdf` contains aligned top, front and right views, an isometric view, optional sections, and part-local opening coordinates. Views use Open CASCADE's visible and hidden edges from B-rep geometry. The paper curves use a 0.015 mm display deflection while reported dimensions come from the solids. [OCCT hidden-line projection](https://dev.opencascade.org/doc/refman/html/class_h_l_r_b_rep___algo.html)
- `drawing-report.json` records the CAD pin, STEP digests, measured spans, comparisons, opening diameters, and DXF verification. Upper opening diameters describe the actual circular edge on the top face. Depth, blind or through status, and thread designation need separate callouts.
- `section-N.dxf` contains a 1:1 millimetre section in the selected part frame. It preserves lines, arcs and circles and verifies closed wires, curve measurements and positions after reopening. Use it as section geometry in CAD or CAM. A process-specific machining profile still needs stock, tool, fixture and release checks.
- Native bundles include the assembly and individual part STEP files. Exchange bundles retain the checked assembly STEP and occurrence identities from the export. The signed manifest covers the exact files.

In the Mac app, choose a **Drawing review** result and open its PDF with **Open drawing**. The Checks inspector lists the measured dimensions alongside the requested targets. CAD Chat can plan and generate drawings against the attached accepted native revision.

The first pass covers principal views, dimensional extents, circular top openings, one planar section per sheet, and explicit span checks. GD&T, dimensioning from arbitrary faces, detailed threads, automatic machining profiles, and controlled shop release remain on the roadmap.
