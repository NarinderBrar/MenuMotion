# Phase D execution plan and agent handoff

Prepared: 2026-11-18. Updated 2026-11-18 with the template-first strategy and the
batch-02 assessment results.

## Objective

Build reusable scientific visualization and figure-animation capabilities using
real papers and their available source assets. Extend MenuMotion's existing typed
templates and engines when possible. A paper is a benchmark for a general
capability, not a request to hard-code a paper-specific video.

**Main aim (owner decision, 2026-11-18):** build as many reusable templates and
capabilities as possible, so that real user projects need fewer model tokens and
cost less. Papers are clues to the variety of visuals users will need, not videos
to finish. Every template added makes later projects cheaper, so the system keeps
improving. See [Template-first strategy](#template-first-strategy).

This handoff explicitly includes **a new batch of ten papers**, alongside an
honest record of unfinished work in the first batch. The first batch was selected
and tracked, but was **not completed across all ten papers**. The previous OpenCode
handoff covered only the D-09 microscopy production extension; it did not assign
the second batch. Do not carry that scope mistake forward.

## Workspace and source paths

Repository:

```text
<repo root>
```

Original seven user-supplied PDFs:

```text
$MENUMOTION_DATA/Papers_test
```

Downloaded collection of fifty papers, ten per domain:

```text
$MENUMOTION_DATA/Papers_50_Diverse
```

The five collection domains are AI, Mathematics, Physics, Engineering, and
Biomedical_Life_Sciences. Consult these collection files before selecting or
downloading anything again:

```text
manifest.csv
manifest.json
papers.bib
README.md
verification_report.json
supporting_resources.csv
verify_collection.py
metadata/
text/
```

Resolve each exact PDF path and SHA-256 from `manifest.csv`, using `collection_id`.
The manifest's `pdf_path` values are relative to `Papers_50_Diverse`; join them to
that collection directory to obtain absolute paths. Do not guess filenames.
Collection file/text checks establish document integrity,
not successful MenuMotion processing. Supporting-resource links are discovery leads,
not proof that usable source data was downloaded or reviewed.

First-batch exported snapshot and supporting artifacts:

```text
$MENUMOTION_DATA/Phase_D_10_Papers
```

Original PDFs, TIFFs, and supplements are read-only sources. Keep derived files
separate. The repository tracker is canonical; exported CSVs are snapshots.

## Template-first strategy

Owner decision, 2026-11-18. It changes how missing data is treated; it does not
relax scientific honesty.

- **A paper's missing data blocks verification, not template building.** A template
  is reusable code that animates the data it is given. It can be built and tested
  with synthetic fixture data, and a real user project later supplies real data.
- **Synthetic data is for building and testing only.** Output rendered from it is
  labelled illustrative and is never presented as a paper's results.
- **Status ladder** for every template:
  1. **Placeholder:** typed input contract, executable template, renders a labelled
     synthetic fixture, contract and failure-path tests pass.
  2. **Verified:** passes a frozen real-source benchmark with inspected queue renders.
  3. **Generalised:** passes on a second, different paper without paper-specific code.
- **The planner offers a placeholder only when the user's paper supplies data that
  satisfies its input contract.** A placeholder never stands in for missing data.
- **Prioritise by demand.** Count visual types across the 50-paper collection
  (figure captions) and build the most frequent families first.
- **Keep templates general**, e.g. "values on a mesh" rather than "micromagnetics".
- **Do not duplicate.** Extend an existing template when it nearly fits; build a
  new one only for a genuinely different visual.
- **Measure the savings.** Compare token use per project before and after using the
  pipeline's usage records; do not assume a reduction.

## Read before implementation

1. `AGENTS.md` and any applicable nested instructions.
2. `docs/Implementation_Plan.md` (Scientific visuals specialist backlog),
   `docs/subsystems/Visual_Templates_and_Contracts.md` (scientific requirements),
   and `docs/benchmarks/Phase_E_Validation.md` (acceptance boundaries).
3. `scripts/capability_pipeline/Phase_D_Batches_03_06_Report.md` and its detailed production-template and
   verification sections.
4. `docs/benchmarks/Phase_D_10_Papers.csv`.
5. `docs/subsystems/Local_Live_Checks.md` and `Makefile`.
6. `.cache/opencode-phase-d/result.md`, if present.

Inspect `git status` and the existing diff before editing. The current checkout
contains intentional uncommitted Phase D implementation and documentation. Preserve
it; do not reset, clean, or overwrite it with an older baseline. Cache artifacts
may be absent on another machine; record that limitation and reproduce the checks
instead of claiming to have inspected unavailable evidence.

## Verified baseline and remaining uncertainty

Phase C is committed at `41be867`. Existing capabilities include source-image
presentation, charts, equations, comparisons, registered overlays, and linear-model
explanation. Inspect the current planner/adapter catalog before adding a template.

The first batch is seven original PDFs plus collection papers `paper-044`,
`paper-042`, and `paper-027`. Current state:

| First-batch ID | Paper or focus | Established state | Remaining work |
| --- | --- | --- | --- |
| D-01 | Nanotechnology: The New Features | PDF/text inspected | Source and capability assessment |
| D-02 | DNA origami dynamic systems | PDF/text inspected | Reviewed structures, motion inputs, source assessment |
| D-03 | Magnetic Control of Tubular Catalytic Microbots | Historical candidate audit matches PDF hash | Fresh validation; raw trajectories unavailable |
| D-04 | Spatio-temporal spiking neural network | PDF/text inspected | Numeric traces and trajectory assessment |
| D-05 | Gaussian population and dopamine-modulated STDP | PDF/text inspected | Numeric training signals and model assessment |
| D-06 | Physics negative-priming study | PDF/text inspected | Verify table values and uncertainty definitions |
| D-07 | DARPSP image classification | Earlier table review reported; matching retained run unavailable | Fresh evidence and capability assessment |
| D-08 | paper-044, artificial-neuron circuits | Supplement inspected | Numeric waveforms missing; screenshots are not numeric samples |
| D-09 | paper-042, fluorescence microscopy | Native TIFF production template and queue renders verified | Author review, calibration/panel questions, full application workflow |
| D-10 | paper-027, turbulent shear flow | PDF file checked | Text, source-data, field/trajectory assessment |

For D-09, `native_microscopy@1` supports a source-preserving guided view of a
single-frame monochrome uint16 TIFF. It uses an explicit display window, exact
private-artifact binding, source/pixel hashes, provenance, and whole-source context
at the beginning and end. It does not establish physical scale, cell motion,
registration, segmentation, or published-panel identity.

Dataset: `10.7910/DVN/EQ27DS`, version 1.1; repository file `11885912`.
Source: `20240123-mch_dblem-cells-6sexp-L1.tif`, 652×492 pixels.
Workbook `Fig3f` row 19 establishes a condition-group mapping to
`Double Em, cells`, location `L1`, rather than confirmed published-panel identity.

Relevant retained evidence:

```text
docs/benchmarks/Phase_D_Microscopy_Input_v1.json
docs/benchmarks/Phase_D_Neuron_Supplement_v1.json
.cache/phase-d/microscopy/input-report.json
.cache/phase-d/microscopy-queue/report.json
.cache/phase-d/microscopy-queue/final/video.mp4
.cache/opencode-phase-d/result.md
```

Recorded baseline checks: 1,330 Python tests, 169 Node tests, 32 Vitest tests,
lint/types/build checks, and 227 integration tests passed. These counts describe
the preceding implementation, not checks performed by the receiving agent.
Twenty focused source/template tests were independently rerun successfully.
All 320,784 display pixels passed the declared uint16-to-display mapping check;
rendered clips used sampled checks with resampling tolerance. Neither result
certifies scientific interpretation. All ten papers still have author acceptance
pending.

## New batch: ten distinct papers across five domains

### Batch-02 status (2026-11-18)

Assessment is complete for all ten papers; no template has been built yet. See
[the collection report](Phase_D_Batches_03_06_Report.md) and
[the batch-02 tracker](benchmarks/Phase_D_Batch_02_Papers.csv).

- 2 covered by existing templates: paper-007, paper-040.
- 2 with real inputs present (ready for a verified template): paper-014, paper-047.
- 6 without obtainable real data: paper-004, paper-011, paper-023, paper-028,
  paper-032, paper-041. Under the template-first strategy each still yields a
  template candidate, built as a placeholder.
- Pipeline plan for run `batch-02`: 8 tasks `ready` (6 placeholder, 2 verified)
  and 6 verified tasks waiting for real inputs.
- Templates built 2026-11-18: six Matplotlib templates cover those eight tasks (four
  placeholders; `ode_trace@1` and `structure_trace@1` verified at adapter level on
  real sources). Image rebuild and real-queue runs are still pending; see
  [the collection report](Phase_D_Batches_03_06_Report.md).

### Selection

Use the following starting selection. These are development-split papers and
exclude the three collection papers already in the first batch. The capability
targets below are questions to assess, not promises that data exists.

| New batch ID | Collection ID | Domain | Paper | Capability assessment target |
| --- | --- | --- | --- | --- |
| D2-01 | paper-004 | AI | Segmentation-guided MRI reconstruction for meaningfully diverse reconstructions | Native image comparison, masks, declared image geometry |
| D2-02 | paper-007 | AI | Geometric Graph Representations and Geometric Graph Convolutions for Deep Learning on Three-Dimensional (3D) Graphs | Explicit graph topology and supplied 3D coordinates |
| D2-03 | paper-011 | Mathematics | Periodic micromagnetic finite element method | Meshes, scalar/vector fields, units and boundaries |
| D2-04 | paper-014 | Mathematics | Bifurcation of spiking oscillations from a center in resonate-and-fire neurons | Source-bound equations, time series and parameter sweeps |
| D2-05 | paper-023 | Physics | Simulating Meson Scattering on Spin Quantum Simulators | Supplied circuit/state data and measured-versus-model distinction |
| D2-06 | paper-028 | Physics | Polymer scission in turbulent flows | Supplied trajectories, temporal sampling and spatial fields |
| D2-07 | paper-032 | Engineering | Robots Pre-train Robots: Manipulation-Centric Robotic Representation from Large-Scale Robot Datasets | Reviewed robot assets, trajectories and coordinate frames |
| D2-08 | paper-040 | Engineering | Linear Battery Models for Power Systems Analysis | Source-bound equations, numeric signals and units |
| D2-09 | paper-041 | Biomedical and life sciences | High-resolution biomechanical mapping of SMILE and SMILE with CXL using Brillouin microscopy: Insights into localized corneal stiffness preservation. | Another imaging benchmark, map calibration and color scales |
| D2-10 | paper-047 | Biomedical and life sciences | Molecular and evolutionary determinants for protein interaction within a class II aldolase/Adducin domain. | Deposited molecular structures, identifiers and reviewed annotations |

### Remaining batches (03–06)

Selected 2026-11-18 to finish the collection. Batches 03–05 hold the 28 remaining
development papers, two per domain where possible. Batch 06 holds the 9 papers the
collection labels validation: it is a **generalisation check** that assesses them
against existing templates only, without building new templates for them, so the
library's coverage of unseen papers is measured honestly.

Batch 03:

| Batch ID | Collection ID | Domain | Paper | Capability assessment target |
| --- | --- | --- | --- | --- |
| D3-01 | paper-001 | AI | Indic-Transformers: An Analysis of Transformer Language Models for Indian Languages | Benchmark tables across languages and models |
| D3-02 | paper-009 | AI | When Diffusion MRI Meets Diffusion Model: A Novel Deep Generative Model for Diffusion MRI Generation | Generated versus reference diffusion-MRI images |
| D3-03 | paper-012 | Mathematics | Finite Element Theory for PHIMATS | Finite-element meshes, shape functions and fields |
| D3-04 | paper-016 | Mathematics | Diffusion approximation for multi-scale stochastic reaction-diffusion equations | Stochastic reaction-diffusion fields and approximations |
| D3-05 | paper-021 | Physics | An inventory of galaxies in cosmic filaments feeding galaxy clusters: galaxy groups, backsplash galaxies, and pristine galaxies | Galaxy catalogues, positions and filament geometry |
| D3-06 | paper-026 | Physics | Phase Separation Driven by Active Flows | Active-flow phase-separation fields over time |
| D3-07 | paper-035 | Engineering | Radar Sensing via OTFS Signaling | Radar delay-Doppler signals and maps |
| D3-08 | paper-038 | Engineering | Diffusion assisted image reconstruction in optoacoustic tomography | Tomographic reconstructions versus references |
| D3-09 | paper-043 | Biomedical and life sciences | Topographic analysis of vascular changes in retrograde trans-synaptic degeneration. | Retinal vascular maps and regional statistics |
| D3-10 | paper-049 | Biomedical and life sciences | Gain and loss: Human and environmental wellbeing - drivers of Kilimanjaro's decreasing biodiversity. | Deposited environmental time series and drivers |

Batch 04:

| Batch ID | Collection ID | Domain | Paper | Capability assessment target |
| --- | --- | --- | --- | --- |
| D4-01 | paper-002 | AI | Vision Language Transformers: A Survey | Model taxonomy and architecture diagrams |
| D4-02 | paper-008 | AI | Geometric instability of graph neural networks on large graphs | Graph perturbations and stability measures |
| D4-03 | paper-017 | Mathematics | Are Convex Optimization Curves Convex? | Optimisation curves and convexity examples |
| D4-04 | paper-019 | Mathematics | Network reliability in hamiltonian graphs | Graph structures and reliability measures |
| D4-05 | paper-022 | Physics | Accretion of Galaxy Groups into Galaxy Clusters | Galaxy group positions and accretion statistics |
| D4-06 | paper-029 | Physics | Helicon plasma in a magnetic shuttle | Plasma density and magnetic-field profiles |
| D4-07 | paper-036 | Engineering | Signal Processing Challenges in Automotive Radar | Automotive radar signal-processing chain |
| D4-08 | paper-039 | Engineering | Optimal Battery Placement in Power Grid | Grid topology and battery placement results |
| D4-09 | paper-046 | Biomedical and life sciences | Single-cell alternative polyadenylation analysis reveals mechanistic insights of COVID-19-associated neurological and psychiatric effects. | Single-cell expression and polyadenylation data |
| D4-10 | paper-048 | Biomedical and life sciences | A screening strategy for bioactive components from Amaranth: An integrated approach of network pharmacology, molecular docking and molecular dynamics simulation. | Screening pipeline and compound measurements |

Batch 05:

| Batch ID | Collection ID | Domain | Paper | Capability assessment target |
| --- | --- | --- | --- | --- |
| D5-01 | paper-005 | AI | Reinforcement learning | Agent-environment loop and learning curves |
| D5-02 | paper-006 | AI | Inverse Reinforcement Learning without Reinforcement Learning | Policy and reward-learning comparisons |
| D5-03 | paper-015 | Mathematics | Stochastic Processes and Diffusion Equations | Stochastic paths and diffusion equations |
| D5-04 | paper-018 | Mathematics | Convex Projection and Convex Multi-Objective Optimization | Convex sets, projections and Pareto fronts |
| D5-05 | paper-024 | Physics | TQml Simulator: optimized simulation of quantum machine learning | Quantum circuit simulation benchmarks |
| D5-06 | paper-031 | Engineering | Co-Robots as Care Robots | Care-robot interaction concepts |
| D5-07 | paper-034 | Engineering | Controllability of reaction systems | Reaction-system state transitions and control |
| D5-08 | paper-050 | Biomedical and life sciences | Using biodiversity features to promote an Ecosystem-Based Conservation framework in terrestrial ecosystems. | Biodiversity features and conservation maps |

Batch 06 (generalisation check):

| Batch ID | Collection ID | Domain | Paper | Capability assessment target |
| --- | --- | --- | --- | --- |
| D6-01 | paper-003 | AI | Joint reconstruction-segmentation on graphs | Generalisation check: graph reconstruction-segmentation |
| D6-02 | paper-010 | AI | Scenario Diffusion: Controllable Driving Scenario Generation With Diffusion | Generalisation check: driving-scenario trajectories |
| D6-03 | paper-013 | Mathematics | Bifurcations of Clusters and Collective Oscillations in Networks of Bistable Units | Generalisation check: network bifurcations and oscillations |
| D6-04 | paper-020 | Mathematics | On Graph Neural Networks versus Graph-Augmented MLPs | Generalisation check: graph model comparisons |
| D6-05 | paper-025 | Physics | Active Flows and Deformable Surfaces in Development | Generalisation check: active flows on deforming surfaces |
| D6-06 | paper-030 | Physics | Plasma Emission Induced By Electron Beam in Weakly Magnetized Plasmas | Generalisation check: plasma emission spectra |
| D6-07 | paper-033 | Engineering | Control Challenges for Resilient Control Systems | Generalisation check: resilient-control concepts |
| D6-08 | paper-037 | Engineering | Accelerated FBP for computed tomography image reconstruction | Generalisation check: CT reconstruction images |
| D6-09 | paper-045 | Biomedical and life sciences | Single-cell RNA-seq data normalization: A benchmarking study. | Generalisation check: single-cell normalisation benchmarks |

Create `docs/benchmarks/Phase_D_Batch_02_Papers.csv` from the actual collection
manifest. Include full PDF paths and hashes. Keep the first-batch CSV intact and
update it only with new evidence. If a selected paper lacks inputs, record the
finding rather than silently replacing it. Any replacement must have a recorded
reason, a distinct ID, and the same domain coverage.

The collection has a proposed development/validation split. **paper-042 was labelled
validation but has already driven implementation**, so it is no longer an
independent holdout. Record this contamination explicitly in evaluation notes;
do not count it as unseen validation or silently rewrite the original manifest.
Use unexposed compatible papers for later generalization checks.

## Execution sequence

### 1. Establish both batch trackers

- Verify local files against the manifests and retain exact hashes.
- Populate all ten second-batch rows before implementing capabilities.
- Reconcile the first-batch status with retained artifacts and current code.
- Use separate fields for PDF integrity, text review, source assessment,
  application processing, capability implementation, render verification,
  generalization, full workflow, and author acceptance.
- Include source URLs/DOIs, dataset versions, asset paths/hashes, evidence paths,
  missing inputs, limitations, and last-check date. Unknown means unknown.

### 2. Assess all ten new papers before choosing the next extension

Read relevant methods, figures, captions, tables, data-availability statements and
supplements. Find official datasets/code/structure repositories where necessary.
Check source licences separately from article licences. Record bounded download
sizes; retrieve small representative inputs before large collections.

For each paper, produce a short assessment of:

1. Scientific claims and candidate visual explanations.
2. Exact available numeric/image/mesh/structure/trajectory inputs and provenance.
3. Existing templates that already support the request.
4. The smallest reusable capability gap and its supported/unsupported cases.
5. Input or interpretation blockers and an honest fallback using original figures.
6. The template candidate the paper suggests, even when its own data is
   unavailable, and the input contract a real user would need to supply.

Do not infer exact numbers from chart screenshots, invent missing trajectories,
or treat conceptual animation as measured dynamics. Check ambiguous extracted
units against the rendered PDF: the microbots paper previously had µm read as mm.

### 3. Freeze a benchmark before each implementation

Choose the next capability by expected demand across papers, scientific
usefulness and reuse, then by source availability. A missing-input paper should
not stall independent work. A placeholder needs a synthetic fixture benchmark
(declared generator, seed, units and ranges, labelled illustrative); a verified
template needs a real-source benchmark. Create a versioned benchmark under
`docs/benchmarks/` containing:

- Exact paper/source identity, hashes, versions, licence and figure/condition binding.
- Supported format, dimensions, limits, units, coordinates, calibration and timing.
- Declared scientific transformations versus display transformations.
- Typed actions, narration anchors, expected ending state and failure cases.
- Numeric and visual acceptance criteria and an artifact-output location.

Prefer extensions to current Manim/Matplotlib/other existing adapters. Add an
engine only after documenting why existing engines cannot satisfy the benchmark.
Evaluate chart digitisation separately; it is not implicitly authorized by a
request to animate a figure.

### 4. Implement and validate one capability at a time

- Reuse existing parsing, provenance, private source-binding and template patterns.
- Preserve original-figure treatment, including Keep original and Exclude.
- Reject unsupported, stale, foreign, unavailable or unbound source artifacts.
- Add meaningful contract, source-fidelity, units and failure-path tests.
- Rebuild affected runtime images and run a real queue still, preview and final
  for the benchmark using a disposable fixture project.
- Inspect actual artifacts for scientific meaning, labels, axes, timing, clipping,
  focus/context, narrated action and ending state. Record quantitative checks
  separately from human scientific/visual acceptance.
- Exercise another compatible paper before claiming cross-paper generalization.

Not every assessed paper needs a new template: existing coverage is a valid
outcome. Missing inputs are not a reason to skip a template, only a reason it stays
at placeholder level. Do not build redundant templates just to match the paper
count; extend an existing template when it nearly fits.

### 5. Deliver a reviewable batch report

Write batch reports (such as `docs/Phase_D_Batches_03_06_Report.md`) and update this plan or the main Phase D
plan with the exact achieved state. Cover all ten rows, reusable capabilities,
existing-template coverage, blocked inputs, validation results, actual artifact
paths, and unfinished work. Preserve outstanding first-batch items.

Full intake → evidence → storyboard → approval → production → export validation
belongs to Phase E and must remain visible as pending until actually exercised.
Do not approve a user project or claim author acceptance on the user's behalf.

## Project commands and runtime checks

Follow `AGENTS.md`; use the Make targets. Run Python with `PYTHONPATH` unset.

Phase D pipeline (see [the operator guide](Phase_D_Pipeline_Operator_Guide.md)):

```sh
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.phase_d_pipeline --run-id batch-02 inventory
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.phase_d_pipeline --run-id batch-02 assess
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.phase_d_pipeline --run-id batch-02 plan
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.phase_d_pipeline --run-id batch-02 export-tracker
```

Project checks:

```sh
make phase-d-unit-check
env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_native_microscopy.py
make phase-d-microscopy-check
env -u PYTHONPATH make verify
env -u PYTHONPATH make integration
```

Use targeted tests during implementation and required broader checks once the
change is ready. The first Make target currently covers the eight input tests;
the separate pytest command covers the twelve native-template tests.

For adapter/runtime changes:

```sh
make rebuild IMAGES="manim matplotlib" REFRESH_SOURCES=1
```

For API/service Python changes, follow `make stack-up` instructions. Services must
be built before dependent sandbox images; the rebuild target handles ordering.
Never use `make rebuild IMAGES=services` or an untargeted services Docker build.
Check renderer fingerprints when diagnosing stale-image failures. If a migration
is necessary, rebuild the API, run `make db-migrate`, then `make integration`.

Tests use fake providers. Agents make no LLM calls from Python, tests or scripts;
real-model and full-paper checks are run by the owner in Studio via Chrome (see
AGENTS.md). Do not infer authorization for paid generation or full-paper runs
from this handoff. Do not commit, push, publish, delete source datasets, or approve
projects unless separately instructed. Follow the receiving environment's
filesystem/network permission requirements.

## Completion criteria and final handoff

**Batch assessment complete:** all ten new papers have checked identity, a source
assessment, an existing-capability/gap decision, and recorded blockers/evidence.
Achieved for batch 02 on 2026-11-18.

**Template placeholder complete:** a typed input contract, an executable template,
a labelled synthetic fixture render, passing contract and failure-path tests, and
documented unsupported cases. A placeholder is not offered for a user project
unless that project's data satisfies the contract.

**Capability technically complete:** a frozen real-source benchmark, supported
input contract, executable typed template, provenance, explicit unsupported cases,
passing required checks, inspected queue artifacts, and documented limitations.

**Cross-paper validation complete:** the same capability passes on another
compatible paper without hard-coded paper-specific behavior; identify whether
that paper was used during development.

**Author accepted / full workflow complete:** only mark these when their separate
reviews and runs actually happen. A CSV row, a downloaded PDF, a passing unit test,
or a rendered clip does not establish either state.

The receiving agent's final response must state:

1. How many of the ten new papers were assessed, supported, and blocked.
2. Which capabilities were implemented versus reused, and each template's ladder
   level (placeholder, verified, generalised).
3. What was actually tested, with report and artifact links.
4. What remains in the first batch, second batch, Phase D, and Phase E.
5. Whether changes remain uncommitted and whether any sources were unavailable.

Do not report “ten papers completed” without naming the completion level.
