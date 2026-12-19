# Phase D batches 03–06 report

Started 2026-11-18. This report grows as each batch finishes. Completion level so
far is stated per batch; nothing here is author-accepted or human-reviewed.

Batches 03–05 cover the 28 remaining development papers; batch 06 is a
generalisation check on the 9 validation-split papers (assessed against existing
templates only). Selection tables are in
[the Phase D handoff](Phase_D_Agent_Handoff_Plan.md#remaining-batches-0306).
Runs use pipeline run `phase-d-all`, which reads every
`docs/benchmarks/phase_d_batch_NN/` folder.

## Batch 03 (assessed 2026-11-18)

Tracker: [Phase_D_Batch_03_Papers.csv](benchmarks/Phase_D_Batch_03_Papers.csv).
Totals: **10 assessed, 4 covered by existing templates, 6 blocked on their own
data, 0 new templates.**

| ID | Paper | Outcome | Templates |
| --- | --- | --- | --- |
| D3-01 | paper-001 Indic transformers | Covered | `benchmark_compare`, `bar_compare` (tables need PDF-checked transcription) |
| D3-02 | paper-009 diffusion-MRI generation | Blocked (no data) | `masked_field_compare` without a mask |
| D3-03 | paper-012 PHIMATS finite elements | Blocked (mesh only, no field results, no licence) | `mesh_field`, equation templates |
| D3-04 | paper-016 stochastic reaction-diffusion | Covered | Equation templates |
| D3-05 | paper-021 galaxies in filaments | Blocked (data on request) | `scatter_fit` |
| D3-06 | paper-026 active-flow phase separation | Blocked (supplement unavailable) | `scalar_field_map` with time |
| D3-07 | paper-035 OTFS radar | Blocked (no data) | `scalar_field_map`, `line_reveal` |
| D3-08 | paper-038 optoacoustic tomography | Blocked (data on request) | `masked_field_compare` without a mask |
| D3-09 | paper-043 retinal vascular changes | Covered, **real data** (PLOS S2) | `scatter_fit` (linear) |
| D3-10 | paper-049 Kilimanjaro land use | Covered, **real data** (Zenodo trees) | `scatter_fit`, `line_reveal`, categorical `scalar_field_map` |

Template extensions made for this batch (no new templates):

- `scalar_field_map@1` `time` column: plays complete grid snapshots in time order
  on one colour scale, with a time label (paper-026, paper-016).
- `scalar_field_map@1` `value_kind: categorical`: discrete legend of source
  categories, for land-cover maps (paper-049).
- `masked_field_compare@1` mask optional: plain reconstruction-versus-reference
  comparison (paper-009, paper-038).

Checks: `make verify` (1406 passed); `scripts/check_field_templates.py` 33/33
still/preview/final renders verified in the pinned runtime, and the new modes were
visually inspected. The worst-case planner prompt grew to 33,762 characters with
the extended schema; `PROMPT_SYSTEM_MAX` is now 36,000. Typical prompts are
unaffected because field templates are offered only when the data fits.

Pending: PANGAEA 942806 (paper-049 climate series) returned HTTP 503 and was not
retrieved; image rebuild and real-queue runs are deferred until all batches finish.

## Batch 04 (assessed 2026-11-18)

Tracker: [Phase_D_Batch_04_Papers.csv](benchmarks/Phase_D_Batch_04_Papers.csv).
Totals: **10 assessed, 4 covered by existing templates, 2 gaps built this batch,
4 blocked on their own data.**

| ID | Paper | Outcome | Templates |
| --- | --- | --- | --- |
| D4-01 | paper-002 vision-language transformer survey | Covered | `pipeline_trace`, `stage_sequence`, `figure_callout` (reproduced figures need licence checks) |
| D4-02 | paper-008 GNN geometric instability | Blocked (code only, no results, no licence) | `distribution_compare` |
| D4-03 | paper-017 convex optimisation curves | Gap built, **verified at adapter level** | `ode_trace` method `map` |
| D4-04 | paper-019 network reliability | Covered | `network_graph`, `equation_explain` |
| D4-05 | paper-022 galaxy-group accretion | Blocked (derived data on request) | `trajectory_playback`, `line_reveal` |
| D4-06 | paper-029 helicon plasma | Blocked (data on request) | `scalar_field_map`, `line_reveal` |
| D4-07 | paper-036 automotive radar | Covered | `pipeline_trace` |
| D4-08 | paper-039 battery placement | Blocked (no data) | `bar_compare`, `network_graph` |
| D4-09 | paper-046 single-cell polyadenylation | Gap built, **real data**, verified at adapter level | `volcano_plot` (new) |
| D4-10 | paper-048 Amaranth screening | Covered, **real data** (PLOS S7) | `bar_compare`, `network_graph` |

Built this batch:

- `ode_trace@1` method `map`: iterates a cited polynomial update rule (gradient
  descent, Newton steps, logistic maps). The
  [paper-017 benchmark](benchmarks/Phase_D_Gradient_Descent_017_v1.json) reproduces
  Fig. 1 exactly: f_n = 9 · 0.64^n to within 9e-16.
- `volcano_plot@1` (new template): source log2 fold change against −log10 adjusted
  p, with the paper's strict thresholds and a declared floor for p = 0. The
  [paper-046 benchmark](benchmarks/Phase_D_Volcano_046_v1.json) uses the
  glutamatergic-neuron rows of S11 (declared filter): 455 sites, all significant
  because S11 lists significant sites only, 17 with p = 0 floored at 1e-300.
  Labels are stacked by significance so they never overlap.
- `scripts/phase_d_xlsx_subset.py`: standard-library extraction of a declared
  column and row subset from an .xlsx supplement, with source and CSV hashes.

Cost guard found this batch: video change requests sent the full template catalog
on every call. They now send only the templates the document's evidence supports
(the planner's `offered_catalog`) plus the scene's current template.

Checks: `make verify` (1410 passed); 45/45 sandbox renders verified; volcano and
iteration frames visually inspected. Worst-case planner prompt: 33,394 characters
(cap 36,000).

## Batch 05 (assessed 2026-11-18)

Tracker: [Phase_D_Batch_05_Papers.csv](benchmarks/Phase_D_Batch_05_Papers.csv).
Totals: **8 assessed, 5 covered by existing templates, 1 gap built this batch,
2 blocked on their own data.**

| ID | Paper | Outcome | Templates |
| --- | --- | --- | --- |
| D5-01 | paper-005 reinforcement learning tutorial | Covered | `pipeline_trace`, `heatmap_reveal` (tabulated maze rewards), `stage_sequence` |
| D5-02 | paper-006 inverse RL without RL | Blocked (code only, no licence) | `line_reveal` |
| D5-03 | paper-015 stochastic processes | Gap built, **verified at adapter level** | `ode_trace` method `euler_maruyama` |
| D5-04 | paper-018 convex projection | Covered | `equation_explain`, `benchmark_compare` |
| D5-05 | paper-024 TQml simulator | Blocked (no data) | `line_reveal`, `pipeline_trace` |
| D5-06 | paper-031 co-robots as care robots | Covered (illustration only; no figures or data) | `flow_chain` |
| D5-07 | paper-034 controllability of reaction systems | Covered | `network_graph`, `pipeline_trace` |
| D5-08 | paper-050 Tanzanian biodiversity | Covered (supplements are PDFs: transcription needed) | `bar_compare`, `benchmark_compare` |

Built this batch:

- `ode_trace@1` method `euler_maruyama`: seeded paths of a cited polynomial SDE.
  Path k uses seed + k, the caption states the seed and "one seeded realisation",
  and noise without a declared seed is rejected. The
  [paper-015 benchmark](benchmarks/Phase_D_GBM_015_v1.json) checks the integrator
  against the exact geometric Brownian motion mean (1.6493 over 480 paths versus
  exact 1.6487). The paper's Fig. 4 caption repeats "μ"; σ = 0.2 is recorded as an
  interpretation pending author confirmation.

Checks: `make verify` (1413 passed); 51/51 sandbox renders verified; SDE frames
visually inspected.

## Batch 06: generalisation check (assessed 2026-11-18)

Tracker: [Phase_D_Batch_06_Papers.csv](benchmarks/Phase_D_Batch_06_Papers.csv).
The 9 validation-split papers were assessed against the existing library only; no
template was built or changed for them.

| ID | Paper | Fit | Outcome | Templates |
| --- | --- | --- | --- | --- |
| D6-01 | paper-003 joint reconstruction-segmentation | Full | Blocked (no outputs) | `masked_field_compare` (segmentation as mask), `benchmark_compare` |
| D6-02 | paper-010 scenario diffusion | Full | Blocked (no outputs) | `trajectory_playback`, `benchmark_compare` |
| D6-03 | paper-013 bifurcations of clusters | **Partial** | Blocked (data on request) | Equation templates; rational ODE terms unsupported |
| D6-04 | paper-020 GNNs versus GA-MLPs | Full | Covered | `network_graph`, `benchmark_compare` |
| D6-05 | paper-025 active flows in development | Full (schematic) | Covered | `stage_sequence`, `figure_callout` |
| D6-06 | paper-030 plasma emission (PIC) | Full | Blocked (no outputs) | `scalar_field_map`, `line_reveal` |
| D6-07 | paper-033 resilient control | Full (conceptual) | Covered | `pipeline_trace`, `network_graph` |
| D6-08 | paper-037 accelerated FBP for CT | Full | Blocked (no outputs) | `masked_field_compare`, `line_reveal` |
| D6-09 | paper-045 scRNA-seq normalisation | **Partial** | Covered | `benchmark_compare`, `distribution_compare`; grouped embedding scatter unsupported |

Result: the library fits the main visuals of **7 of 9 unseen papers fully and 2
partially**. Two gaps for future work, not built: rational right-hand sides in
`ode_trace` (paper-013), and an embedding scatter coloured by group, for
UMAP/t-SNE plots (paper-045).

## Collection summary (batches 02–06, 47 papers)

| Batch | Papers | Covered | Gap built | Blocked on own data |
| --- | --- | --- | --- | --- |
| 02 | 10 | 2 | 2 | 6 |
| 03 | 10 | 4 | 0 | 6 |
| 04 | 10 | 4 | 2 | 4 |
| 05 | 8 | 5 | 1 | 2 |
| 06 (generalisation) | 9 | 4 | 0 | 5 |
| **Total** | **47** | **19** | **5** | **23** |

"Blocked" means the paper's own data is unavailable; in every blocked case an
existing template still fits the visual, so a real project that supplies the
data can use it. Batch 01 (7 original PDFs and 3 collection papers) keeps its
own tracker and still has keyword placeholder assessments.

Template library added in Phase D (7 templates, 5 extensions):

- New: `scalar_field_map`, `trajectory_playback`, `mesh_field`,
  `masked_field_compare`, `structure_trace`, `ode_trace`, `volcano_plot`.
- Extensions: field snapshots over time and categorical maps (`scalar_field_map`),
  optional mask (`masked_field_compare`), iterated maps and seeded stochastic
  paths (`ode_trace`).
- Real-source benchmarks: paper-014 (ODE), PDB 3OCR (structure), paper-017
  (gradient descent), paper-046 (volcano), paper-015 (GBM).

Still pending across Phase D:

- Image rebuild (`make rebuild IMAGES="manim matplotlib"`, `make stack-up`) and
  real-queue still/preview/final runs; until then the stack rejects the new
  templates.
- `make integration`.
- Human scientific review and author acceptance for every assessment and
  benchmark.
- Catalog maturity field (placeholder versus verified) for the planner.
- Phase E full workflow.
