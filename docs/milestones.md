# Assembly films

At each major design milestone, publish a short, silent MP4 with the example and show it in the progress update and handoff. Start with a blank workspace, add the actual modeled parts in assembly order, and hold the finished design. Include a view of moving joints when applicable. Keep rendering optional and outside the solver. No CAD interface or interactive viewer is required.

## 04 · Installed laboratory instrument

[Watch the 16-second assembly](../examples/milestones/04-installed.mp4) · [Source geometry and checks](../examples/installed/results/lab.zip) · [Functional brief](../examples/installed/lab.json)

The plate receives two trays, populated boards and lids. The camera follows the eight fastener stacks under the plate, then returns to the complete 61-part assembly. Modeled mass excludes unmodeled items. Finishes, insertion paths and screw turns are illustrative. The film does not verify tool access, thread engagement or safe assembly procedures.

## Reproduce the film

Use a separate Python 3.11 environment for the renderer. Install FFmpeg with libx264, ffprobe and Helvetica Neue or DejaVu Sans. Run from the project root.

```sh
uv venv --python 3.11 .tools/film
uv pip install --python .tools/film/bin/python bpy==4.5.3 numpy==1.26.4 pillow==13.0.0
.tools/film/bin/python -m examples.film.render examples/installed/results/lab.zip \
  .tools/film04 --width 1280 --fps 24 --samples 12
.tools/film/bin/python -m examples.film.encode .tools/film04 examples/milestones/04-installed.mp4
```

CPU rendering is the default. Add `--device METAL` to the render command on a compatible Mac. Use a fresh frame directory after changing render settings or code. Preview individual frames by passing `--only 0 90 270 383` to the renderer and `--preview 0 90 270 383` to the encoder. Omit both options for the full film.

New installed-instrument builds include `sequence.json`. For the original 0.4 archives the renderer derives the same tracks from `plan.json`. It verifies the archive member hashes, the placement digest and a one-to-one match between occurrence IDs and tracks. Each transform ends at the world pose computed by the model compiler. The renderer uses the exported part STL meshes with those transforms. The encoder counts seated parts from track end times and checks the decoded frame count and dimensions. Review the first frame, every stage transition and the last frame before publishing.
