# Local Matplotlib adapter (Task 4.3)

`MatplotlibAdapter` is the reviewed offline `matplotlib` registry entry. Its templates include line/scatter and
the Phase C bar/benchmark/heatmap and histogram/distribution additions below. All are charts, accept
`recorded_data` and `model_output`, and have closed parameter schemas identical
to the runtime planner catalog. Rendering uses no LLM, generated code or network fetch. The adapter does not import NumPy or Matplotlib on the host.

| Template | Required params | Optional params |
| --- | --- | --- |
| `line_reveal@1` | `dataset_id`, `x`, `y` | `group_by`, `band`, `filter`, `reveal` |
| `scatter_fit@1` | `dataset_id`, `x`, `y`, `fit` | `band` |
| `bar_compare@1` | `version`, `dataset_id`, `x`, `y`, `actions` | `uncertainty` |
| `benchmark_compare@1` | `version`, `dataset_id`, `x`, `y`, `group_by`, `actions` | `uncertainty` |
| `heatmap_reveal@1` | `version`, `dataset_id`, `x`, `y`, `value`, `actions` | None |
| `histogram_reveal@1` | `version`, `dataset_id`, `x`, `bins`, `actions` | None |
| `distribution_compare@1` | `version`, `dataset_id`, `x`, `y`, `summary`, `actions` | None |

Exactly one private input named `results` contains a canonical NPZ. The API joins
`canonical_results` and `artifacts` on project, artifact ID and SHA-256; an arbitrary
uploaded artifact cannot supply it. `dataset_id` is descriptive binding metadata;
the input hash identifies the actual immutable result. `results_ref` is not used.
The worker checks transfer identities and download hashes. The adapter checks
regular-file status, exact file names, bounded size and hash, then calls
`menumotion_api.results.npz.read_result`. Content validation necessarily happens once
the local input is available; `validate(spec)` checks only contracts and bindings.
Unknown columns, nonnumeric coordinates, empty selections and invalid fits fail.

Filtering accepts equality or a list of allowed scalar values for each column;
all filter predicates must match. Series are ordered by group representation and
then stably by numeric x. `band` names two numeric boundary columns, drawn as a shaded polygon per
group and included in the exact value check. `reveal` defaults to
`left_to_right`; `by_series` reveals complete series in deterministic order.
`scatter_fit` supports no fit, ordinary least squares, or the stdlib
`menumotion_api.evidence.derived.fit_saturating` fit of `a*x/(b+x)`. Fits are deterministic
101-point overlays, checked separately from the original source points.

Evidence captions are independent of template params. A uniform `evidence_label`
column takes precedence over `metadata.json`'s `evidence_label` key. Recognized
values display “Recorded data” or “Model output” (plain labels since 2026-11-13; the test-era wording “staging fixture”/“synthetic” was wrong on real papers)
on every frame. Missing labels display “Data”; unrecognized or conflicting column
labels fail. The chosen caption is recorded in `RenderResult.tool_versions`.
No label param or contract field was added.

| Tier | Resolution | FPS | Default frames |
| --- | --- | --- | --- |
| still | 960 × 540 | 30 | 1 |
| preview | 640 × 360 | 15 | 30 |
| final | 1920 × 1080 | 30 | 60 |

The still contains the completed source chart. Legacy line/scatter reveals use
absolute frame progress; priority charts use their explicit action windows and
reading holds. Chunk boundaries cannot change content. The pixel budget allows
up to 32 frames at preview size and four at 1080p, retaining the SDK limits of
2 MiB per PNG and 8 MiB per chunk. Agg, fixed 100 DPI, DejaVu Sans,
fixed SVG hashsalt and stripped PNG metadata eliminate timestamp/font randomness.
Text bounds are measured after canvas drawing and rejected if outside the frame.
No automatic shrinking masks overflow. RGB/RGBA follows the requested alpha flag.

After drawing, `chart_check.extract_artists` reads Line2D x/y arrays, scatter
PathCollection offsets and both boundaries of shaded band polygons (including
closing vertices). Ordered point arrays compare with source selections using
exact float equality, including multiplicity, series boundaries and overlays.
Any extra, missing or changed point fails `plotted_values`. Each frame's arrays
receive a binary float64 SHA-256; the frame hash map and its SHA-256 are recorded
in `tool_versions` because the shared RenderResult schema has no dedicated field.

`verify()` on the rendering instance rereads the mounted NPZ and recomputes every
frame hash. `MatplotlibAdapter(input_directory).verify(result, spec)` supports
independent source checks without scientific libraries, including a changed source
with an updated input hash. The original source hash is also checked, detecting
changes to rows not yet visible in an early reveal. The host worker independently
rechecks the downloaded NPZ after sandbox execution. API manifest validation has
no mounted source; it checks report structure and relies on sandbox/worker source
verification, as well as the existing PNG/hash/size/frame-set validation.

Version identity hashes reviewed adapter, chart check, SDK, harness, layout,
reference utilities, priority charts, canonical NPZ reader, unit checker and
saturating fitter sources plus the
pinned `matplotlib==3.11.2` string. Installed runtime versions do not affect host
cache keys; Python, Matplotlib, NumPy and Pillow runtime versions are recorded in
the result. Rebuild the services base after source changes.

The fixed registry selects `menumotion-matplotlib:local`. It uses the reference
sandbox's existing limits: non-root, gVisor, no network, read-only root/input,
512 MiB RAM, 2 CPUs, 128 PIDs, 64 MiB scratch and 16 MiB output, a 40-second
container hard kill and 45-second host timeout. These limits need live calibration.
Render artifact producer naming remains the existing API default because that is
outside this lane's image-selection/input-transfer scope.

Build on the lead's network-enabled machine:

```sh
make rebuild IMAGES="manim matplotlib"
```

The image bootstraps pip and pins NumPy 2.5.4, Matplotlib 3.11.2 and their runtime
dependencies. Dependency resolution and real rendering must be verified by the
lead; this sandbox has no network or scientific plotting dependencies.

```sh
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_matplotlib_adapter.py
MENUMOTION_INTEGRATION=1 env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_matplotlib_integration.py
```

Native unit cases skip unless Matplotlib imports. Integration skips unless opted
in and the image exists, and requires the existing local PostgreSQL/S3 stack,
Docker permission and runsc. It exercises both templates at all tiers through
the real queue, including cache reuse, using the staging fixture
`evals/fixtures/janus-feedback/package/data/speed_vs_fuel.csv`, with
`x=h2o2_wt_pct`, `y=speed_um_per_s` and a saturating scatter fit. The NPZ is labeled
`recorded_data`, limited to charts, and makes no experimental claim. Every case
rebuilds a one-row-changed source and checks that original render verification
fails. Eval truth directories are never read.

## Wave-5 chart review fixes

Grouped charts reserve a right-hand legend column outside the data axes and inside
frame bounds. Entries use the actual group values in deterministic group order.
The legend shows at most 12 entries; larger selections still draw every group and
add “N groups plotted, first 12 in legend” on a second caption line. The fixed
Okabe–Ito colour-blind-safe palette has eight colours; additional groups use
successive dash styles. Legends participate in the existing measured bounds guard;
excessively long group labels are rejected rather than clipped or shrunk.

Bands use their group's colour at 20% opacity. The exact artist check reads polygon
vertices back from the shaded collection, compares both ordered boundaries with
selected rows and hashes them with the line values. A one-row change in either
boundary fails independent source verification, even with an updated input hash.
Empty reveal groups preserve empty boundary arrays. Single-row bands have zero
horizontal area, consistent with their source support.

Adapter and chart-check source changes advance the existing source-hashed version;
no schema, stored plan or preview changes are needed. See
[local checks](Local_Live_Checks.md) for verification and rebuild steps.

## Phase C categorical charts (2026-11-17)

`bar_compare@1`, `benchmark_compare@1` and `heatmap_reveal@1` bind categorical source
rows and execute versioned reveal/emphasis plans. They keep axes/colour limits
fixed and inspect actual bars, intervals, matrix masks and emphasis against source
values. Preview and production preflight check the owned canonical data before
render jobs are created. Duplicate pairs are refused rather than averaged.

See [the complete source/action contracts, examples, bounds and scientific guidance
attribution](Visual_Templates_and_Contracts.md). Run `make priority-charts-check` for a
representative still and full preview/final clips from the real queue. These
new templates require `chart-actions-v1`; older line/scatter params retain their
existing meaning. Legacy rendering details above describe those earlier templates.

## Phase C distributions (2026-11-17)

`histogram_reveal@1` counts every raw observation in declared left-closed bins (the
last bin is closed) and refuses values outside them. `distribution_compare@1` draws
every observation per group with a box (type-7 quartiles; Tukey or min/max whiskers)
or a violin (Gaussian KDE, Scott bandwidth). Captions state each rule. See
[the distribution contracts](Visual_Templates_and_Contracts.md); `make priority-charts-check`
also renders both templates and a violin case.
