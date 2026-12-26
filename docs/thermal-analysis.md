# Steady thermal analysis on CAD

Outpace solves steady heat conduction on one placed solid from an accepted native revision or a checked STEP assembly. The result binds temperatures, heat flux and mesh files to the exact solid. Agents can inspect a failed limit, propose a geometry change and run the same case on the new revision. The Mac inspector switches between the full CAD view and the analyzed occurrence colored by temperature.

[Watch the 31-second CAD and solver replay](../examples/milestones/49-thermal.mp4) · [Download exact STEP, editable source, meshes and results](../examples/heat-spreader-analysis.zip)

## Plan, solve and review

| Step | MCP | HTTP |
| --- | --- | --- |
| Resolve the occurrence and named planar faces | `thermal_case_plan` | `POST /v2/analysis/thermal/plan` |
| Solve both meshes using the signed plan | `thermal_run` | `POST /v2/analysis/thermal/run` |
| Read limits, temperatures, mesh comparison and energy balance | `thermal_result` | `POST /v2/analysis/thermal/result` |

The private team service lets editors and administrators plan and run solves. Project viewers can read the signed results.

Set the solid's conductivity in W/(m·K) and record its provenance. Select each face with a point in assembly coordinates and its outward unit normal. Assign one condition per named face. Use fixed temperature in °C, uniform face heat input in W, or convection with ambient temperature in °C and a film coefficient in W/(m²·K). Optionally add a total power in W distributed uniformly through the solid. Unnamed faces are insulated. Include at least one fixed-temperature or convection boundary.

Planning reopens the occurrence from the checked STEP and captures face bounds, normals, areas and the exact solid's hash. The solver matches those regions in each tetrahedral mesh and assembles the steady heat equation with linear elements. It checks the energy balance and compares extrema and face means on both meshes. When both agree within the specified tolerance, the reported peak is the higher of the two estimates. [scikit-fem finite-element assembly](https://scikit-fem.readthedocs.io/en/stable/advanced.html)

Use `issue_list` to get a limit or mesh-resolution issue linked to the affected occurrence. The Mac inspector shows the actual surface field and its per-run color scale. Use `artifact_read` for the STEP, both Gmsh meshes, the NumPy fields or the VTK file with nodal temperature and per-cell heat flux in W/m². Pass the signed result to `evidence_add` with an occurrence scope and a thermal simulation record. A shop packet that explicitly requires thermal evidence checks the same CAD revision and requires a result within a declared temperature limit.

## Verification cases

With one insulated 60 × 20 mm spreader, a 1 W input face and convection at the opposite face, the analytical hot-end temperature is `T∞ + (Q/A)(L/k + 1/h)`. The benchmark prescribes `k = 15 W/(m·K)`, `T∞ = 20 °C` and `h = 3000 W/(m²·K)`. The coefficients are verification inputs. [OpenStax conduction](https://openstax.org/books/university-physics-volume-2/pages/1-6-mechanisms-of-heat-transfer) · [DOE heat transfer handbook](https://www.energy.gov/ehss/articles/doe-hdbk-10122-92)

| Exact solid and boundary conditions | Analytical peak | Fine mesh peak | Observed check |
| --- | ---: | ---: | --- |
| 8 mm thick, 1 W face heat and convection | 47.0833 °C | 47.0833 °C | Exceeded the 40 °C limit |
| 16 mm thick, identical face conditions | 33.5417 °C | 33.5417 °C | Within the 40 °C limit |
| 16 mm thick, 2 W internally generated and both ends held at 20 °C | 23.1250 °C | 23.1280 °C | Removed 2 W at the fixed ends |

The last case has the one-dimensional profile `T(x) = T₀ + q·x·(L − x)/(2k)`, with `q = Q/(A·L)`. Comparing all fine-mesh nodes with this profile gives a maximum error of 0.0115 °C. The exchange replay also checks a translated STEP solid, rejects a modified STEP after planning, and rejects inconsistent temperatures at the shared edge of two fixed faces.

This first pass uses constant isotropic conductivity and specified boundary conditions. Assembly contact resistance, transient heating, radiation, temperature-dependent materials, conjugate fluid flow and measured hardware qualification remain open.

## Replay

```sh
uv run --locked --extra fea python -m examples.thermal_bench out/thermal --zip out/heat-spreader-analysis.zip
.tools/film/bin/python -m examples.film.thermal_bench out/thermal out/49-thermal.mp4
```
