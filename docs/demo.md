# Running the local carrier study

Use a checkout of this repository, [uv](https://docs.astral.sh/uv/) and Python 3.11 or 3.12. The working directory is the repository root. This is a local single-user demonstration. There is no GUI. The supported control paths are the typed Python API, HTTP and MCP. The shipped data and component specifications are illustrative.

The [revision and enclosure guide](revisions.md) describes the newer tools and the Rust compiler. The carrier commands below remain available.

## Install and reproduce

```sh
uv sync --locked --python 3.11 --extra fea
uv run --locked --extra fea python - <<'PY'
from pathlib import Path
from mccad.api import Request, Build, explore, build
from mccad.study import Study

study = Study.model_validate_json(Path("examples/carrier.json").read_text())
result = explore(Request(study=study))
print(result["summary"])
manifest = build(Build(study=study, verify_fea=True))
print("out/" + manifest["run"], manifest["fea"])
PY
```

For CAD and the analytical screen only, omit `--extra fea` and set `verify_fea=False`. Native binary dependencies can require additional OS libraries. Linux Gmsh wheels may need libGLU. The saved run used macOS on Apple Silicon and Python 3.11. On Apple Silicon add `--extra metal` and select `backend="metal"` to compare MLX against NumPy. To run the electrical verification install ngspice on the worker PATH and add `verify_spice=True`. The optional simulations default off. A requested missing backend fails explicitly.

```sh
cargo build --locked --release
uv run --locked --all-extras python -m pytest -q
uv run --locked ruff check mccad examples tests
uv run --locked --extra metal python -m examples.benchmark
```

The last command requires Metal. Tests skip an unavailable optional simulator or device. The [lockfile](../uv.lock) pins Python packages. ngspice and system libraries are external. The server uses `MCCAD_OUT` or `./out` for private run directories. It does not install a service or change the client's MCP configuration.

## MCP stdio

Configure the server with an absolute checkout path. For a CPU-only installation omit the Metal extra. Once installed, `uv run --no-sync` can use that environment as-is.

```json
{
  "mcpServers": {
    "mccad": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/mccad", "run", "--locked", "--extra", "fea", "python", "-m", "mccad.mcp"]
    }
  }
}
```

| Tool | Example arguments | Result |
|---|---|---|
| `catalog_list` | `{}` | Synthetic stock, board assumptions and resistor options |
| `study_screen` | `{"request":{"study":{"max_tip_mm":0.25}}}` | Counts, rejection reasons, selected candidate and up to 25 frontier entries |
| `candidate_build` | `{"request":{"study":{"max_tip_mm":0.25},"verify_fea":true}}` | A local run ID, hashes and optional simulation results |

The 0.25 mm limit in the example changes the selected design from a tee to an 18 mm channel weighing 17.12 g. Use the same study when supplying `candidate_id` from a previous screen. Omitting it selects the lightest feasible row for those inputs. IDs are derived from study inputs, catalog constants and candidate parameters. They are local references, not secure capabilities. The MCP process writes files in its output directory. For remote binary retrieval use the authenticated HTTP endpoint with the same output root. The local MCP server exposes no arbitrary file reads or execution requests.

## HTTP over loopback

The [OpenAPI 3.1 description](openapi.json) includes all four carrier endpoints. Regenerate it with `uv run --locked python -m mccad.contract > docs/openapi.json`. Request shapes come from the same Pydantic models as MCP. Cross-field checks such as depth versus gauge still run on the server.

```sh
export MCCAD_TOKEN="$(openssl rand -hex 32)"
uv run --locked --extra fea python -m mccad.http
```

From a client process with the same token, send the request object directly. The following examples are independent API calls.

```sh
base=http://127.0.0.1:8765/v1
curl -fsS -H "Authorization: Bearer $MCCAD_TOKEN" "$base/catalog"
curl -fsS -H "Authorization: Bearer $MCCAD_TOKEN" -H 'Content-Type: application/json' \
  -d '{"study":{}}' "$base/screen"
curl -fsS -H "Authorization: Bearer $MCCAD_TOKEN" -H 'Content-Type: application/json' \
  -d '{"study":{},"verify_fea":true}' "$base/build"
```

Fetch `GET /v1/artifacts/{run}/assembly.step` using the same bearer header and the returned `run` value. Verify its SHA-256 against the build response. The server serves only manifest-listed files and the manifest. It accepts neither user file paths nor Python code. The 64 KiB request limit, bounded options, per-process timeouts and loopback token are pilot controls. It has no tenant isolation, persistent queue, remote authorization or robust sandbox. Do not expose it as a public service.

Validation errors and builds with no eligible candidate return HTTP 422. A screen with no feasible result returns zero candidates on the front and a null selection. A missing optional worker returns 503. No partial run is published on worker failure. Local requests are synchronous. Repeating a build creates a new run directory. Runtime manifests hash the actual bytes of each output. STEP timestamps and generated identifiers can differ across runs.

## What is being modeled

- Fixed 140 mm span by default. A plane at x = 0 clamps the carrier. Length runs along +X, width along Y and the top is z = 0. A 24 × 16 × 1.6 mm board is centered at the tip end. The assembly includes a solid substrate. The assumed populated mass is 2 g, lumped at the tip for bending. There is no modeled fastening joint, solder, cable, component height or board stiffness.
- Four widths, four gauges and four depths. A plate's depth is its gauge. Tees, channels and boxes use all three dimensions. This yields `4 × 4 × (1 + 3 × 4) = 208` geometries, then two materials and three resistor pairs for 1,248 candidates. The validator caps a request at 4,096. Edit [carrier.json](../examples/carrier.json) within the [Study schema](../mccad/study.py).
- Rectangle sections give area `A`, neutral axis and second moment `I` by the parallel-axis rule. Beam mass in grams is `A L ρ × 10⁻⁶` for mm², mm and kg/m³. Weight uses 9.80665 m/s². The given upset is a total equivalent static acceleration in g. The default is 8 g with a further 10 N downward end load.
- With total end force `P` including the board, total distributed body load `W`, Young's modulus `E` and furthest fiber distance `c`, use `δ = (P/3 + W/8)L³/(EI)` and `σ = (P + W/2)Lc/I`. These are small-deflection [cantilever formulas](https://www.engineeringtoolbox.com/cantilever-beams-d_1848.html). Nominal yield ratio is assumed yield divided by nominal bending stress. Shear deformation, torsion, buckling, local stress, impact dynamics and fatigue need other tests. Short or deep sections can violate beam assumptions.
- R1 and R2 are equal nominal resistors with independent ±1% tolerance. A 3.3 V source drives a divider with a 100 kΩ receiver in parallel with R2. Lowest output uses high R1 and low R2. Peak source power uses both low. Fixed receiver and supply are test fixtures. Bounds cover these resistance corners only. The PCB is a two-resistor example with three probe pads and four traces. Its reader test checks nets and counts. KiCad ERC, DRC, schematic, manufacturing clearances and a production library were not validated.
- Default hard limits are 100 g total, 0.5 mm deflection, yield ratio at least 2, output at least 1.55 V and source power at most 6 mW. Ranking minimizes mass, deflection and supply power. Rejection counts overlap. CPU float64 always decides. The optional GPU run compares all seven numerical columns with relative tolerance 2 × 10⁻⁵.

## Replay simulations directly from the files

```sh
uv run --locked --extra fea python -m mccad.fea examples/result 6
uv run --locked --extra fea python -m mccad.fea examples/result 4
ngspice -n -b examples/result/divider.cir
```

The mechanical adapter loads only [carrier.step](../examples/result/carrier.step) and [case.json](../examples/result/case.json). Use trusted input only. It verifies the file hash, single solid, volume, axial extent and end regions. The case assumes a prismatic carrier and zero rotation of the coordinate system. Those checks cannot prove an arbitrary shape satisfies these assumptions. Gmsh generates linear tetrahedra. scikit-fem uses quadratic displacement fields, a fixed base, uniform traction over the far end and gravity-like body load. The reported tip displacement is the mean downward motion of that end. Requested mesh sizes are in mm.

| Saved evidence | Result | Interpretation |
|---|---|---|
| [STEP read-back](../examples/result/geometry.json) | 4,060 mm³ and two assembly solids | Carrier volume matches section integration. Board is the second solid. |
| [Beam screen](../examples/result/summary.json) | 12.962 g, 0.1271 N, 0.3878 mm and 38.17 MPa | Lightest feasible choice on the sampled grid. |
| [Elasticity](../examples/result/fea.json) | 980 and 2,276 elements, 0.39234 and 0.39328 mm | 0.24% change between meshes, finer value 1.41% over the beam estimate. Vertical reaction imbalance below 10⁻⁸. This is a consistency check, with no stress convergence claim. |
| [ngspice 47](../examples/result/spice.json) | 1.612115 V nominal | Matches the separate loaded-divider formula within 10 µV. Worst-case analytical bound is 1.5960 V. |

Every run is exploratory. Review both `within_2pct_mesh_target` and `fine_within_tip_limit` when FEA runs. A failed check is retained and never causes silent re-ranking. A single build analyzes the selected design. To repeat the separate full frontier experiment, run `uv run --locked --extra fea python -m examples.verify_front > comparison.json`. This creates 20 local run bundles and 40 elasticity solves. Match by candidate ID across runs. STEP digests may change on export.

The [saved comparison](../examples/verified-front.json) links to the [replay archive](../examples/step-cases.zip) by ID. Each directory holds its carrier STEP, matching case, candidate and two-mesh results. To replay the lightest one from that archive use the following commands.

```sh
unzip -q examples/step-cases.zip -d out/cases
uv run --locked --extra fea python -m mccad.fea out/cases/c3bcfef0bcc1b640609aa71a 4
```

[Saved outputs](../examples/result/) omit the full trial log and run-specific manifest. An actual build includes `candidates.jsonl`, `study.json` and `manifest.json` for replay. The example STEP writer emits an automotive-design schema. The DXF is a YZ section and the STL coordinates are in mm. None of the sample artifacts is approved for fabrication.
