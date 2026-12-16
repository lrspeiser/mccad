# Find mechanisms in imported CAD

Outpace can find repeated surfaces and possible interfaces without reading product names. Use this when a STEP export is unfamiliar, mislabeled or flattened. The result is a geometric hypothesis with occurrence IDs and local measurements. A working roller and a fixed bar can have identical shapes.

## Ask an agent

> Import this STEP. Use only geometry to find possible roller banks, shafts and bearings. Show the evidence for the strongest row, dimension the gaps and isolate the parts. Leave operating inputs unset.

Use the development build with the three tools below. The 0.19.8 download predates this workflow. All three tools take a `request` object on MCP. HTTP accepts that object's contents as JSON in an authenticated POST.

| MCP tool | HTTP endpoint | What comes back |
| --- | --- | --- |
| `mechanism_recognize` | `/v2/mechanisms/recognize` | Signed study, counts, excluded bodies, likely bank IDs, raw analytic surfaces and all matches |
| `mechanism_review` | `/v2/mechanisms/review` | One page of candidate records, constituent bodies, fit evidence, measured gaps and alternative explanations |
| `mechanism_video` | `/v2/mechanisms/video` | Signed video, isolated assembly GLB, provenance and selected candidates |

1. Install the file with `cad_import` or `python -m mccad.imports --install /path/to/assembly.step` in the same workspace. Keep the source SHA-256. For a large import, the server operator can set `MCCAD_IMPORT_WORKERS` to 2–8. The default is one. The optional worker pool audits different body definitions in separate processes.
2. Call `mechanism_recognize` with the source digest only. The scan never reads a prior study, motion trace, game rule or product catalog.
3. Review the signed result with `mechanism_review`. Choose IDs from the returned page. The optional kind filter accepts `parallel_row`, `parallel_path`, `coaxial_stack`, `shaft_in_bore` or `sphere_ring`. Use `offset` and `limit` to page. Candidate IDs remain global within a scan.
4. Send one to six distinct IDs to `mechanism_video`. The camera orbits analytic surfaces in their installed positions. The opening view plots sampled vertices of the actual assembly. Short rows include an end view with surface gaps. Video generation needs the tracking extra, ffmpeg and ffprobe. Recognition works without video dependencies.
5. Read `mechanisms.mp4`, `assembly.glb` and `selection.json` with `artifact_read` on the video handle. On Mac call `viewer_open` with that handle. The isolated model contains actual triangulated bodies with anonymous node labels. Use the **scan** handle for `mechanisms.json`, `surfaces.json`, `summary.json` and `settings.json`.

Example MCP arguments in call order, with placeholders for workspace-specific identifiers and an example group ID.

```json
[
  {"name":"mechanism_recognize","arguments":{"request":{"source":"<source SHA-256>"}}},
  {"name":"mechanism_review","arguments":{"request":{"handle":"<scan handle>","kind":"parallel_path","limit":4}}},
  {"name":"mechanism_video","arguments":{"request":{"handle":"<scan handle>","groups":[0]}}},
  {"name":"viewer_open","arguments":{"request":{"target":{"kind":"bundle","handle":"<video handle>"}}}}
]
```

## What the evidence means

The importer checks the original bytes and signed tree. The scanner uses solid geometry, each occurrence's transform and opaque identifiers. It skips invalid bodies and non-solids, separates outer bands from bores, and checks complete sphere surfaces. Complete cylindrical patches must cover a full turn at one axial span. Trims, facets, splines and modeled tread can hide a working surface. For repeated patterns a body contributes its unique largest complete outer band. Near ties are withheld. Other bands can still contribute fit evidence.

- **Parallel rows and paths.** A straight row needs at least three parallel, similar, elongated cylinders. A bend needs an open chain of at least four mutual neighbors with a turn between 5 and 60 degrees and no sharper turns. Matching end fits on every member strengthen the roller-bank hypothesis. Shorter coaxial subgroups can overlap a parent. Candidate counts do not count independent moving mechanisms.
- **Coaxial stacks.** Short, repeated cylindrical bands along an axis can be washers, pulleys or wheels. A positive gap describes the measured bands only.
- **Shaft and bore.** The check requires axial overlap, near-parallel axes and diametral room for measured offset and tilt. A local match does not establish tolerance, contact, freedom to rotate or absence of collisions elsewhere.
- **Sphere rings.** Equal spheres arranged around a full circle suggest a bearing. The diameter is the size of those spheres. It does not establish the size of material being transported.

The defaults are explicit geometric filters. `min_aspect` is 2.5, `similarity` is 0.05, `max_pitch_ratio` is 5 and `fit_ratio` is 0.025. The latter bounds diametral clearance relative to shaft size. Sizes and coordinates are in mm. Pattern ranking by measured surface area is for review order only. The record contains alternative explanations. Rules can miss real mechanisms or return fasteners as possible rods. There is no calibrated confidence score.

**Throughput stays unknown.** The scan supplies no speeds or directions. Before using [roller_survey](roller-bank.md), confirm the roller IDs, groups, signed speed ratios and product diameter. Before [running a transport study](roller-recovery.md), establish the drive conditions, material response, release pattern, boundaries and exit criterion. A render illustrates the measurement. A rate needs time-dependent evidence.

## Reproduce the negative controls

Run `python -m pytest -q tests/test_mechanisms.py`. The tests include a shelf with deliberately misleading labels, rotated and reversed axes, missing end fits, intersecting and separated shapes, trimmed cylindrical faces, incomplete rings, content tampering and signed MCP and HTTP calls. To test a second assembly, compare the ordered candidate records after relabeling while preserving geometry, transforms and IDs. A renamed export can renumber occurrences, in which case a comparison must first map the bodies.
