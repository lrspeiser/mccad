# Searching hundreds of design approaches

## What the example tells us

The [carrier study](demo.md) evaluates 208 unique section geometries, two materials and three circuits. Each candidate is a complete combination. Four structural families make it a modest topology comparison. The [frontier replay](../examples/verify_front.py) builds all 20 non-dominated candidates and runs two mesh resolutions on each exported STEP. It uses two concurrent local builds with separate native processes. The default API call builds one candidate.

The lightest screened choice is a T section. Switching to a 22 mm wide channel adds 5.67 g and reduces predicted displacement about 41%. A 22 mm closed box roughly doubles the initial mass and cuts displacement about 75%. All three use the lower-density stock, 12 mm depth, 1 mm gauge and two 4.7 kΩ resistors. The correct choice depends on the actual stiffness requirement.

| Example from the [frontier](../examples/result/front.json) | Total mass | Beam estimate | 3D deflection |
|---|---:|---:|---:|
| 18 mm tee | 12.962 g | 0.3878 mm | 0.3933 mm |
| 22 mm channel | 18.632 g | 0.2277 mm | 0.2322 mm |
| 22 mm box | 26.192 g | 0.0960 mm | 0.0997 mm |

**What changed after 40 solves?** The [20 paired results](../examples/verified-front.json) preserved the ordering by deflection. Every finer mesh predicted greater deflection than the beam model, between 1.20% and 8.14% higher relative to the beam estimate. The largest difference occurred on a 32.24 g box. Mesh-to-mesh displacement change stayed below 1.18% relative to the finer result. All 20 met 0.5 mm. The discrepancy matters near a tighter bound. At 0.075 mm the 32.24 g box would pass the beam screen at 0.07371 mm and fail the finer solve at 0.07971 mm. Promote near-limit designs for further analysis before committing to a part.

This comparison covers the analytical frontier only. Other feasible or screened-out designs might re-enter a frontier ranked using 3D results. The observed discrepancy is specific to this geometry family and these loads. Do not use 8.14% as a universal correction factor.

Reject any violated hard constraint first. Candidate A dominates B only if it is no worse on every objective and strictly better on one. The remaining choices form the Pareto frontier. Explain exactly how one is selected from the frontier. The pilot orders by least mass, then least tip deflection, least supply power and stable ID. It can enumerate its finite space completely. Continuous, combinatorial and stochastic design spaces require more limited claims.

## Target workflow for an instrument enclosure

Define the external dimensions, ports, payload, PCB functions, keep-outs, heat rejection, assembly sequence, load cases, fabrication options, volume and budget. The following numbers are an illustrative scheduling plan.

1. **Generate 256 distinct architectural proposals.** Cross four construction families (folded tray, machined frame, extrusion and end caps, printed ribs) with four load paths, four PCB mounting patterns, two connector orientations and two cooling paths. Give each a normalized feature graph and common interface tests. Reject combinations that cannot manufacture or mate. Deduplicate symmetry-equivalent graphs. Report the unique count. Maintain a pool of independently proposed alternatives for replacements.
2. **Expand locally.** Sample 32 dimensional, material or purchased-component configurations per surviving architecture with stratified or low-discrepancy samples. For 256 survivors that is 8,192 designs. Sweep 64 matched load and tolerance scenarios for 524,288 cheap evaluations. Generate tensor batches by operation, shape and scenario. Avoid one language-model call per variant.
3. **Eliminate known impossibilities.** Use units, interface matching, lower mass bounds, stock constraints, bounding envelopes, electrical limits and geometric impossibility proofs. Empirical surrogates supply priorities with uncertainty. Preserve a random sample of predicted rejects for false-negative audits.
4. **Build a diverse shortlist.** Promote up to 512 designs for exact CAD rebuild, interference, material integrals, PCB checks and nominal circuits. Reserve capacity per surviving family and for uncertain outliers. A failed fillet is a geometric failure. An unavailable supplier model is missing evidence. Neither is proof of a weak design.
5. **Increase fidelity.** For example, run 64 coarse structural, thermal or motion studies, then up to 12 finalists through mesh refinement, nonlinear connections where needed, tolerance reruns, circuit corners and independent checks. Evaluate a held-out scenario set only after locking finalists. Publish feasible, infeasible and unresolved sets separately.
6. **Iterate.** Feed measured discrepancies and failure reasons back to families. Propose dimensions or topology changes. Stop on a verified target, exhausted budget or a declared plateau. Store a checkpoint and the best feasible frontier even when no solution meets every requirement.

```text
while budget remains and stop rule is false
    take completed jobs, check provenance, update feasible frontier by fidelity
    compare coarse predictions to higher fidelity on identical cases
    allocate some slots to uncertain, new and underrepresented families
    propose batch, validate interfaces, deduplicate and reuse exact cache hits
    reserve estimated resources before lease, dispatch to matching workers
    settle actual resource use, checkpoint proposals and random state
rebuild selected finalists from frozen sources and score independent cases
```

**Optimizer choice.** Exhaust small spaces. For mixed categorical and continuous choices, compare seeded [pymoo](https://pymoo.org/customization/mixed.html) evolutionary runs to stratified random search. For expensive per-family solves, try constrained [BoTorch batch acquisition](https://botorch.org/docs/v0.13.0/tutorials/multi_objective_bo) with pending trials and observation noise. For fixed topology and smooth sensitivities, use gradients or adjoints. Topology optimization on density fields must enforce minimum length scales, reconstruct manufacturable geometry and repeat the analysis. Discontinuous changes to hole count or mates invalidate gradients. Avoid fitting a single smooth model across unrelated topologies.

**Evidence of improvement.** Fix reference points and objective normalization before comparing hypervolume, the objective region dominated by the feasible frontier. Record held-out feasibility, worst margin, best verified mass, hypervolume versus wall time and versus resource cost, family coverage and failed jobs. Give competing methods identical scenarios, licenses and compute budgets. Repeat seeds. An example plateau rule is less than 0.5% verified hypervolume gain over five complete batches after minimum family coverage. Require a separate cap on cost, wall time and individual solver calls. Label results “best verified under budget” unless exhaustive search or a valid bound establishes more.

## What belongs on a GPU

| Work | Placement | Reason and check |
|---|---|---|
| Topology edits, trimmed surfaces, named faces, sequential constraint branches, STEP and KiCad I/O | CPU processes, parallel across candidates | Irregular branching and kernel state. Benchmark pinned worker pools against fresh processes. Validate volume, contacts and named references. |
| Approximate distances, broad-phase collision, sampled fields, circuit bounds, mass proxies, scenario sweeps | Batched CPU arrays or GPU | Regular data-parallel rows. Recheck close decisions with double precision and exact geometry. Measure transfer, compilation and packing. |
| Many related mechanisms or meshes | Group shared structure, reuse indices and preconditioners, use Warp or qualified FEM backend | High throughput only when batch shapes and memory fit. Audit contact forces, residuals, conservation and mesh sensitivity. |
| Surrogate training and acquisition | GPU when measured beneficial | Calibration and false rejection matter more than prediction speed. Separate training from held-out tests and respect data rights. |

### Measured arithmetic on Apple M5 Max

[Benchmark source](../examples/benchmark.py) and [raw timings](../examples/metal-results.json). Fifteen warm iterations per size, rotating execution order. Same input layout per design, device evaluation synchronized, results materialized. CPU and Metal inputs are prepacked at their respective precision. Single machine, ordinary background load. No timing claims for CUDA, full FEA, CAD operations or cluster throughput.

| Designs × acceleration values | NumPy FP64 | NumPy FP32 | MLX Metal FP32 |
|---|---:|---:|---:|
| 1,248 × 1 | 0.093 ms | 0.050 ms | 0.518 ms |
| 1,248 × 16 | 0.937 ms | 0.450 ms | 1.033 ms |
| 1,248 × 256 | 20.043 ms | 8.175 ms | 2.196 ms |

The largest batch was 3.72× faster on Metal than NumPy at the same input precision. The smallest was about 10× slower. Maximum observed relative difference from float64 across the three batches was below 2.8 × 10⁻⁷. Packing, feature construction, Python objects, frontier selection and solver latency sit outside these measurements. The optional Metal mode in the API runs both paths for validation, so enabling it adds work. A production planner should measure each device and route only batches whose expected gain covers transfer and queue costs.

## Worker plan and economics

Start with a persistent local queue and process pools. Scale to multiple nodes with an authoritative PostgreSQL job ledger and replaceable executors. [Ray resource placement](https://docs.ray.io/en/latest/core/scheduling/placement-group.html) is useful for a Python-heavy cluster, with extra runtime and recovery complexity. A container batch scheduler is attractive for long, isolated jobs and inefficient for millisecond trials. Keep one warm GPU process per device, group small work and separate solver pools from ingestion. Set BLAS, OpenMP and OCCT thread budgets explicitly.

For each resource class, estimate concurrency as the minimum of free cores divided by cores per task, RAM divided by peak resident size, free GPU memory divided by measured batch footprint, license availability and quota. Round down, account for fragmentation and reserve headroom. Example only: 512 ten-second single-core geometry tasks on 32 usable cores take an ideal 160 seconds. If only 16 workers fit memory, that rises to 320 seconds before startup, transfer or retries. Count CPU core-seconds, GPU device-seconds, allocated RAM-hours, storage, egress, licensing and agent tokens separately. Multiplying by configured rates yields a spend estimate. Never assume 256 proposals require 256 GPUs.
