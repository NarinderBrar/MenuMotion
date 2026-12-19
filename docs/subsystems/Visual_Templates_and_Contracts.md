# Scientific visual templates and contracts

Date: 2026-11-18. This records the final Phase C additions and the bounded
capability inventory. Earlier slice notes describe the implementation at their
respective dates. Scientific and visual author acceptance remains pending;
broader paper coverage requires further validation. Bounded local export/workflow
validation is recorded in
[the Phase E validation record](../benchmarks/Phase_E_Validation.md), including
controlled paper fixtures, actual artifacts and remaining quality limits.

## Registered source-image overlays

`image_compare@1` now accepts an optional `registration` object with contract
`registered-overlay-v1`. The executable example is
[registered_overlay.json](../../adapters/manim/examples/registered_overlay.json).
Omitting this object preserves the existing static/relative-view behavior and
historical scene parameters. Registration and relative focus cannot be combined.

This is a supplied registration, not an automatic registration algorithm. It requires:

- Both accepted, cited source images and distinct condition labels, as before.
- Cited evidence for calibration/alignment, two or more paired source-pixel
  landmarks, positive physical pixel sizes and a common explicit unit (`nm`,
  `um`, `mm` or `m`). Pixels are assumed square; anisotropic calibration is unsupported.
- An isotropic scale equal to moving/reference physical pixel size, limited to
  0.25–4, and an explicit translation in reference-pixel units. Coordinates
  describe pixel edges with x right and y down. No rotation, warp or reflection.
- Landmark residuals at most one reference pixel, landmarks inside their actual
  source images, overlapping fields and a bounded common canvas.
- An exact unique narration anchor, a timed reveal and initial/final reading holds.

The common canvas retains the union of both full source extents. The display
resamples with bilinear interpolation, reveals B over A, and ends in a labelled
50/50 display blend. Opaque originals remain visible in separate overviews;
condition labels, B opacity and both physical pixel sizes remain on screen.
Missing source support is masked. There is no intensity normalization, subtraction,
inferred motion or quantitative difference map. The stored source images never change.
Rendering uses a bounded display raster (at most 1200 by 650 pixels); this adds no
scientific resolution and does not create a resampled analysis dataset.

Both figures require Animate original permission. Keep original and legacy enhance
reject the overlay, exclusion blocks either source, and it cannot fulfil a request
to recreate a figure. The figure proposal states that calibration and landmarks
need review. Citation and geometric consistency checks cannot establish that two
images depict corresponding physical locations; authors must review that assertion.

Preflight resolves both private, project-owned source hashes and checks actual
dimensions. The sandbox repeats the geometry checks on the bytes it receives.
Provenance includes the complete registration plan hash, both source hashes,
dimensions, common-canvas transform and opacity for every rendered frame.

## Cited affine-model derivation and equation-to-plot transition

`linear_model_explain@1` uses `linear-model-actions-v1`. The executable example is
[linear_model_explain.json](../../adapters/manim/examples/linear_model_explain.json).
It binds one cited equation and supports only `y = a x + b` with explicit finite
numeric coefficients and nonzero slope. Parentheses around b, signed decimal
numbers and numeric exponent notation are accepted by a closed numeric grammar;
there is no expression evaluator or generated code. Exact decimal comparison
prevents rounded coefficients from binding a different curve. Symbols, functions,
arbitrary algebra, fits and inferred parameters are unsupported.

Stable objects are `equation` and `curve`. The two typed actions are:

1. `rearrange`: show the source relationship, subtract b from both sides, then
   divide by a to isolate x. Keep the previous equation rows visible.
2. `plot`, depending on `rearrange`: reveal the computed y(x) line left to right
   on fixed, numbered axes over the declared domain, with explicit x/y units.

The final state retains all three equation rows and the complete curve. Each
action has an ID, target, fractional window and exact unique narration anchor;
windows cannot overlap and must leave visible reading holds. Numerical bounds
refuse degenerate/unreadable ranges. Decimal coefficients are displayed without
scientifically ambiguous programming-language exponent notation. Render-time
geometry checks reject equation overflow at the readable font size.

The only evidence label is `model_output`. A persistent caption says the curve
is computed, the domain selected and no measurements are shown. The domain and
units require source/author review; a selected domain does not establish an
observed or validated range. Planner and production preflight check coefficients
and narration, and the sandbox checks coefficients against the actual cited
equation bytes. Preview/final use the same state function, camera and objects;
their resolution/frame sampling changes, with representation recorded in provenance.

## Capability and acceptance inventory

Every template is registered in the actual adapter catalog, with a closed parameter
schema, input kind, evidence-label permissions and representative still. The planner
uses those executable requirements and offers templates only when the relevant
evidence kinds exist. Unsupported requests remain explicit. Per-scene parameters
and inputs participate in existing scene, snapshot and render hashes; cache reuse
therefore follows the approved plan. No migration or historical document rewrite
is needed. The planner version is `combined-plan-v20-phase-c`; the system-prompt
budget is 28,000 characters to accommodate the added executable schemas.

| Capability | Required inputs and semantics | Preview/final and checks | Local artifact directory |
| --- | --- | --- | --- |
| `cargo_transport@1` | Cited illustrative carrier/cargo/destination; attach, carry, release | Same action windows and ending; actual object-position checks | `.cache/cargo-actions/` |
| `bar_compare@1`, `benchmark_compare@1` | Canonical source categories/values; defined intervals and replicate units when supplied | Fixed zero baseline; actual artist/source-array and emphasis checks | `.cache/priority-charts/` |
| `heatmap_reveal@1` | Canonical unique matrix cells; zero distinct from missing | Fixed colour scale; values/masks/emphasis checks | `.cache/priority-charts/` |
| `histogram_reveal@1` | Raw observations, declared bins covering every value | Fixed bins/axes; every observation counted under declared endpoint rules | `.cache/priority-charts/` |
| `distribution_compare@1` | Raw grouped observations; type-7 box or Scott-bandwidth KDE semantics | Same statistics, observations, scales and actions | `.cache/priority-charts/` |
| `image_compare@1`, static/relative | Two cited opaque reviewed PNGs; relative views imply no registration | Whole-image still/ending, labelled conditions, source aspect/pixel/crop checks | `.cache/image-comparison/` |
| `image_compare@1`, registered | Same sources plus explicit physical calibration/landmarks | Same transform/blend plan; source-coordinate pixel checks in every frame | `.cache/image-comparison/overlay/` |
| `equation_explain@1` | Exact cited term split; narration-quoted labels | Same highlight windows; actual equation/label pixels checked | `.cache/explain-actions/equation_explain/` |
| `pipeline_trace@1` | Cited stages and intermediate outputs; illustrative order | Same token/stage targets; measured token position/highlight checks | `.cache/explain-actions/pipeline_trace/` |
| `linear_model_explain@1` | Cited numeric affine equation, declared units/domain | Same algebra and curve actions; visible equation rows and timed curve endpoint checked | `.cache/explain-actions/linear_model_explain/` |

These are bounded priority capabilities. Cargo handling supplies an illustrative
2D interaction kit, not microbot-specific fluid mechanics or magnetic steering.
Additional reviewed geometry, more general equation derivations and specialist
formats require their own paper/benchmark under Phase D. Technical artifact checks
remain distinct from author scientific approval and word-level narration alignment.

## Reproduction and review

```sh
make phase-c-unit-check
make phase-c-integration-check
make verify
make rebuild IMAGES="manim matplotlib" REFRESH_SOURCES=1
make cargo-actions-check
make priority-charts-check
make image-comparison-check
make explain-actions-check
make model-frames-check
make integration
```

The image check now exercises static, relative zoom and registered overlay modes.
The explanation check exercises term highlights, pipelines and affine derivation.
Both export representative stills, full detailed previews, 1080p finals, contact
sheets and JSON reports. Synthetic fixtures explicitly identify their origin and
are removed from the local service after completion; saved files remain available
for review. No live model calls are required.

`make model-frames-check` independently detects the saved affine clip's axis
strokes and compares curve pixel positions with the source equation's values. It
writes `source-values-report.json` beside the model contact sheet.

Verification completed locally: `make verify` passed 1,310 Python tests,
169 Node tests and 32 Vitest tests, plus lint, formatting, mypy, TypeScript,
contracts and bundles. The final Python check includes all 315 source files.
`make phase-c-integration-check` passed all five production-preflight tests;
`make figures-browser-check` passed treatment/autosave/reload/mobile regressions.

Integration coverage completed in batches: 227 passed and one opt-in production
pilot skipped. The initial long `make integration` was terminated after 24 Manim
cases had completed; a separate batch passed the remaining three Manim finals,
and another passed all 200 other cases (plus the skipped pilot). Logs are
`.cache/phase-c-integration.log`, `.cache/phase-c-integration-final-renders.log`
and `.cache/phase-c-integration-rest.log`. The isolated fixture left by the
terminated run was identified by its UUID/title/time window and removed; unrelated
test schemas were preserved.

Real-queue image acceptance passed all nine mode/tier cases (static, relative
zoom and registered; still, 30-frame preview and 60-frame 1080p final). Registered
source-coordinate samples agreed within three RGB levels in every frame.
Explanation acceptance passed all nine kit/tier cases (equation highlights,
pipeline traces and affine derivation). All equation-row and action-window checks
passed. Independently measured affine source values agreed within one pixel
across all tiers. Both new final MP4s were independently probed: 60 frames,
1920×1080, 30 fps. Contact sheets were inspected for labels, framing and ending
states; these engineering fixtures do not replace author scientific acceptance.

Review the new artifacts:

- [Registered final clip](../../.cache/image-comparison/overlay/final/video.mp4)
  and [contact sheet](../../.cache/image-comparison/overlay-final-contact-sheet.png).
- [Affine-model final clip](../../.cache/explain-actions/linear_model_explain/final/video.mp4)
  and [contact sheet](../../.cache/explain-actions/linear_model_explain/contact-sheet.png).
- [Image report](../../.cache/image-comparison/report.json),
  [action report](../../.cache/explain-actions/report.json), and
  [independent value report](../../.cache/explain-actions/linear_model_explain/source-values-report.json).

Interrupted image/action checks can resume with
`make image-comparison-check RESUME_PROJECT=<uuid>` or
`make explain-actions-check RESUME_PROJECT=<uuid>`. Each output directory records
the disposable project UUID in `fixture.json`; resume accepts only its own named,
unapproved synthetic fixture. Cached chunks are reused and normal completion
removes the fixture. Worker sessions renew per chunk for longer all-tier runs.

Scientific integrity decisions apply the installed
[scientific-visualization skill](../../.agents/skills/scientific-visualization/SKILL.md).
Scientific guidance attribution is recorded [below](#scientific-skill-attribution).

## Consolidated workflow and scientific requirements

These requirements and dated implementation notes are preserved from the retired
scientific visuals plan. Historical rollout notes describe their recorded slice;
the capability inventory above and the Phase E record define verified scope.
Remaining specialist and review work is tracked in the
[main implementation plan](../Implementation_Plan.md#scientific-visuals-specialist-backlog-phase-d).

## Author choices and scientific source boundaries

Keep three top-level choices for every accepted extracted figure:

| Choice | Behaviour |
| --- | --- |
| Keep original (default) | Show the complete original figure unchanged. Labels/captions can sit outside it. |
| Exclude from video | Do not show it or recreate its panels in video scenes. Keep its evidence available for the lab and page. |
| Animate | Assess available sources and propose original-image animation or reconstruction. |

Within Animate, expose two treatments in the storyboard:

| Treatment | Behaviour |
| --- | --- |
| Animate original | Pan, zoom, highlight, annotate, or progressively reveal source panels; preserve the underlying scientific image. |
| Recreate as animation | Rebuild supported charts, diagrams, mechanisms, equations, or structures as typed visual elements. |

The current `animate` treatment means “Recreate & animate”. Preserve that intent
for saved projects. The explicit `animate_original` subtype preserves original-image animation
without silently reinterpreting historical requests.
Legacy `enhance` continues to follow the documented original-image compatibility rule.

An unsupported reconstruction must report its missing inputs and nearest feasible
treatment. Changing to that alternative requires the author to choose it through
the normal editing workflow. A successful image animation must not masquerade as
the requested reconstruction.

### Source assessment and scientific boundaries

Assess all available sources together. Prefer supplied validated data for exact
quantities, but cross-check units, conditions, series, and figure correspondence.
Report contradictions rather than silently selecting a convenient source.

| Source | Supported use | Boundary |
| --- | --- | --- |
| Supplied datasets | Rebuild plots; animate verified measurements, uncertainty, and comparisons | Validate columns, units, conditions, and figure/series mapping. |
| Paper text and captions | Reconstruct described processes, workflows, and explanatory mechanisms | Missing dimensions, timings, and geometry remain unknown or explicit illustrative assumptions. |
| Paper equations | Explain relationships; generate model curves when parameters and computation are supported | A computed curve is model output, never an experimental measurement. |
| Paper tables | Recreate tables or charts from verified extracted values | Verify headers, units, footnotes, uncertainty, and row/column alignment. |
| Figure image | Recreate visible diagram topology; guide viewers through observations and panels | Appearance does not recover hidden geometry, measurements, or dynamics. |
| Time series, trajectories, volumes, or reviewed model results | Animate actual temporal/spatial results through a supported adapter | Require the corresponding data and supported input format. |

Required rules:

- Static microscopy does not establish cell motion. Static simulation plots do
  not establish intermediate time steps. Use image animation or request data.
- Do not infer a true 3D structure from shading or a single projection alone.
- Preserve scale bars, units, legends, uncertainty, comparison conditions, and
  scientifically relevant image context. Record crops and transformations.
- Redrawn explanatory mechanisms use the existing illustration labels;
  source observations and computed results retain their appropriate evidence labels.
- Mixed-panel figures can use separate treatments and renderers per panel while
  preserving parent identity, panel labels, and reading order.
- Quantitative reconstruction from a chart image requires a separate digitisation
  workflow. It is deferred until calibration, approximate-value provenance,
  uncertainty, and author review are implemented. Never treat extracted pixels
  as exact source measurements or silently enable digitisation.

### Per-figure animation proposal

For each animation request, produce and persist:

| Field | Purpose |
| --- | --- |
| Figure and panel identity | Bind the exact accepted crop, source hash, page, and optional panel regions. |
| Scientific category and viewer goal | State what is shown and what the viewer should understand. |
| Requested and proposed treatment | Preserve author intent and distinguish reconstruction from image movement. |
| Source bindings | Identify datasets/columns, table cells, equations, text anchors, images, and reviewed assets used. |
| Planned actions and timing | Specify reveals, highlights, comparisons, movement, and holds. |
| Capability and readiness | Distinguish supported, missing input, unavailable template/worker, and unsupported request. |
| Fidelity and assumptions | Distinguish source-preserving, data-derived, model-derived, and illustrative elements. |
| Missing information and alternative | Explain what is needed and what can be done now. |
| Production binding | Record executable adapter/template versions, parameters, and provenance. |

Keep fidelity metadata separate from existing evidence labels. New metadata must
not create an unreviewed replacement evidence-label system.

Examples of author-facing proposals:

> Figure 3: Recreate as an animated chart using results.csv. Reveal the measured
> curves, then highlight the reported difference. No additional data is needed.

> Figure 4: Animate the original microscopy panel with a guided zoom and
> annotations. Reconstructing movement requires a time series.

Use plain language in the product. Renderer details belong in diagnostics except
where they help the author make a meaningful choice.

### Research coverage checklist

Assess these elements against the evidence and author instructions:

1. Research context.
2. Problem or gap.
3. Research question or objective.
4. Novelty relative to the stated baseline.
5. Methodology.
6. Experiments or evaluation performed.
7. Results and findings.
8. Validation, uncertainty, and reliability.
9. Limitations and failure cases.
10. Impact and implications.

Map each element to supporting evidence and planned scenes, or mark it missing,
not applicable, or intentionally omitted with a reason. Existing narrative prompts
already cover much of this; add structured reporting and review rather than
another disconnected story generator.

Do not force ten scenes or fixed time allocations. Combine related elements to
fit the requested duration. Do not invent novelty, validation, future work, or
impact when absent from the source. Missing source content is informative;
fabricated claims and violations of explicit author choices remain blocking.

## Figure workflow implementation (2026-11-17)

Intake now defaults new choices to Keep original. Animate exposes Recreate as
animation (stored as the existing `animate`) and Animate original image (new
`animate_original`). Legacy `enhance` retains its documented original-image
meaning when creating a new storyboard. Existing saved projects are not silently
upgraded or regenerated.

Older storyboards can explicitly Enable figure review for this draft. This uses
the normal versioned autosave path, preserving saved figure choices where
available and otherwise retaining the existing scene presentation. The server
reuses recorded plan assessments; clients cannot supply their own assessments.
Saved revisions and approvals stay immutable, and enabling review makes no model
calls. Ordinary edits do not add the workflow to older projects automatically.

New plans record `storyboard.figure_workflow` with versioned choices, immutable
source assessments, and hashed per-figure proposals. Proposals bind the source
crop hash/page, actual cited evidence, dataset columns, scene hashes, supported
adapter/template versions, parameters, timing, assumptions, and missing inputs.
Binding times describe the storyboard; recording-adjusted frame timing remains
authoritative in the production graph and narration snapshot.
The optional field is omitted when absent, preserving historical contract hashes.
Python/JSON Schema/TypeScript contracts are updated; storage uses existing JSON
documents and needs no database migration.

The Video inspector displays the proposals and private original-image links.
Choices autosave through normal draft concurrency controls. Applying an image to
linked scenes or removing linked video scenes is an explicit author action;
exclusion retains evidence for the lab/page and cannot remove the final scene.
An unsupported reconstruction offers original-image animation as a choice, never
an automatic substitute. Derived proposals are regenerated by the server after
edits; clients cannot forge readiness or replace source assessments. Current
figure checks run again at approval, and the production snapshot includes the
approved workflow with the rest of the immutable document.

Manim's source-image template now supports `motion: none` and `motion: guided`.
Keep original displays the whole image from the first frame without movement.
Guided mode reveals the source, visits a source region even without callouts,
and holds the whole image during the final tenth of the shot. Missing motion
parameters retain legacy renderer behaviour for historical scene specifications.

Readiness means ready for author review of the declared sources and capability;
it does not certify scientific correctness or runtime worker availability.
Paper-derived diagrams/equations remain illustrative unless source data/model
results support stronger labels. Quantitative reconstruction needs an actual
bound dataset and selected columns/units; merely uploading a CSV is insufficient.
Static observations cannot supply invented dynamics. Specialist reconstruction
templates and assets absent from this release are reported as unavailable.
Table-cell verification is documented in source review below; image digitisation
remains deferred.

Mixed figures can bind multiple scenes/renderers to one parent figure, retaining
per-scene parameters and image regions. This slice does not add automatic panel
segmentation or independent treatment pickers for every panel. Image-aware
classification requires a configured image-capable analysis route; text-only
plans retain explicit uncertainty and source-bound paper explanations.

Verification commands:

```sh
make verify
make rebuild REFRESH_SOURCES=1 IMAGES="manim matplotlib"
make integration
make figures-browser-check
make storyboard-browser-check
make figure-modes-check
```

The two browser checks use synthetic API responses. The image-mode check renders
synthetic source samples in the offline gVisor sandbox, writes a contact sheet
and provenance report under `.cache/figure-workflow/`, and confirms static-frame
identity versus guided reveal/zoom/whole-image return. No live model calls are
needed. Visual samples and mobile screenshots were inspected locally.

Local results: full verification passed with 1,122 Python tests (216 skips),
163 Node tests and 32 Vitest tests, plus lint, types, formatting, contracts and
production bundles. The full integration suite passed 189 tests with one opt-in
pilot skipped; the updated legacy-enablement/revision suite also passed all
12 checks. Both browser checks and the six sandbox image samples passed.
Services and Manim/Matplotlib images were rebuilt in the required order; the
idle host dispatcher was reloaded with its original settings. No real model
calls, paper regeneration or publication was performed for verification.

## Source review implementation (2026-11-17)

Historical evidence note: the mathematics table counts below were reported
at the time; no matching retained run was available in the later inventory.
They are not new Phase E verification.

**Coverage.** The scenes stage (and the detailed shot list) returns an untrusted
`coverage` list. `planner/coverage.py` corrects it against the real evidence and
scene IDs: unknown references are dropped; "covered" without evidence becomes
`missing_in_source` with a warning (an unsupported claim); evidence without a
scene becomes `omitted`; a scene that does not cite the element's evidence is
flagged; unreported elements are `missing_in_source` (not assessed). Absence is
information, never invented content. Author omissions that the plan covers are
blocking errors; instruction parsing is described below.

**Paper tables.** The parser enables Docling TableFormer (accurate mode, CPU,
offline) and reports up to 40 tables per PDF as header rows, body rows, caption
and footnotes (`parse-v4-tables`). The API bounds the records. `evidence/tables.py`
verifies each table before use: rectangular rows, units from headers,
uncertainty (`±`, `+/-`, parentheses), footnote marks, and every numeric cell
matched as a whole number in the page's native text layer. `compare_series`
rejects a chart series that differs from a verified column. Verified tables are
reported in review; chart binding is described under Tables as chart data below.

**Source checks.** `planner/source_checks.py` checks chart scenes against the rows
the chart actually draws (dataset row filter and scene filter applied): band
units versus y units (error), an omitted uncertainty column, missing or
non-numeric values, very wide scales, saturating fits over negative x, mixed
conditions drawn as one series, and a figure whose intake-linked dataset differs
from the plotted dataset. Scene issues attach to their scenes.

**Review.** `planner/source_review.py` runs these after assembly. Warnings and
errors join the plan issues (errors block approval); informational coverage
notes stay in the summary. `/plan` returns `source_review` when present, and the
storyboard Video tab shows a Source review panel: coverage per element, table
verification, and data checks. Older plans are unchanged.

**Tables as chart data.** `evidence/table_datasets.py` turns each verified
manuscript table whose numeric columns all have units into a `recorded_data`
dataset (`tb-…`): text columns get unit `1`, `±` values get a matching
`<column> uncertainty` column, and dashes stay empty. Its `dataset_hash` is the
hash of the canonical CSV rebuilt from the frozen parse report, so no CSV is
stored; `frozen_rows` rebuilds the rows for planning checks, previews and canonical
results. Only real papers get table datasets (fixtures stay synthetic). Source
review compares every unfiltered chart axis drawn from a table with its verified
cells (`table_series_mismatch` is an error), and the review panel marks tables
that can be used in charts. On the *Mathematics* paper 8 of 10 tables became
datasets; two were refused for numeric columns without units.

**Author omissions.** The instructions parser reads explicit omissions such as
"skip the limitations and impact" or "no related work" into
`InstructionReport.omitted_elements`. It only accepts element words directly after
the verb and ignores qualified phrases ("don't show results without uncertainty",
"methods in detail"), because a covered omission blocks approval.

Prompt versions: `combined-plan-v13-coverage`, `production-shot-list-v3-coverage`,
`production-scene-detail-v3-no-storyboard-task`. Every stage prompt stays under
the 19,700-character budget.

Verification: `make verify` passed (1,198 Python tests, 216 skips; 168 node and
32 vitest tests; lint, mypy, tsc, contracts, bundles). `make parser-build` and
`make stack-up` rebuilt the parser and services; `make integration` passed 189
tests with one opt-in pilot skipped. Offline parsing of a real paper
(*Mathematics* 14:4172) extracted 10 tables; all 10 verified, 225/225 numeric
cells matched their page text. No live model calls were made.

## Scientific planning guidance

### Current integration, checked 2026-11-17

The application already uses curated guidance adapted from four installed
AI Video Generator subskills: viral hook, faceless channel, luxury aesthetic,
and before/after. `planner/video_skills.py` loads the versioned resource
`planner/resources/ai_video_skills.json`; the combined planner and detailed-scene
planner include its directives. Plan summaries record its version, resource
digest, source paths, and source hashes through `skill_provenance()`.

This supplies cinematic planning guidance for the existing renderers. It does
not invoke an external video-generation service. Installed skill files are not
automatically executed by application LLM calls. For example, the Codex provider
disables automatic skill instructions and the OpenCode provider denies skill use.

The initial audit found scientific safeguards in prompts and validators but no
equivalent resource integration for the installed scientific skills. The first
implementation slice below now adds that integration to planning requests.
Coding-agent access to skill files remains separate from runtime API integration.

### First implementation slice (2026-11-17)

`planner/scientific_skills.py` now loads a reviewed, typed resource from
`planner/resources/scientific_skills.json`. Five scientific skills contribute
concise task-specific directives to key-topic selection, figure analysis, shot
lists, scene detail, labs, pages, and scene/layout repair. Existing cinematic
guidance stays active. Runtime requests need no `.agents/skills/` directory,
tool execution, or additional third-party service.

Plan summaries record the selected directives, original source/reference hashes,
resource version, and digest by used scope. Prompts carry the selection digest;
planning identity includes the guidance so updated resources receive fresh
gateway requests. Historical plans are unchanged. Prompt catalog serialization
omits representative-frame descriptions and null metadata to retain executable
schemas and scientific guidance within the existing prompt limits.

This is prompt integration, not a new scientific verification engine or richer
animation implementation. Deterministic source/units checks, structured coverage,
source-aware proposals, and executable action plans remain pending where unchecked.
The separate extractive evidence provider has not been changed by this slice.
Scoped author-requested revision prompts remain a follow-up integration point;
automatic scene/layout repair prompts are included in this slice.
API services and long-running host dispatchers must load the updated code before
new requests use it; saved plans are not automatically regenerated.

Verification for this slice: `make verify ONLY=py` passed with 1,105 tests and
215 skips; lint, formatting, and mypy passed. The restricted-sandbox run timed
out; the rerun with local test access passed. `make integration` passed with
188 tests and one opt-in pilot skipped. Resource/document formatting passed.
`make stack-up` rebuilt a healthy local stack, and an in-container check confirmed
all five scientific guidance resources. The existing host dispatcher was restarted
with its original settings after confirming no running model requests, queued
projects/revisions, or active child processes; it returned to idle. No live model
calls or new video generations were made for verification.

### Planned stage-specific guidance

| Installed skill under `.agents/skills/` | Application stage | Guidance to adapt |
| --- | --- | --- |
| `scientific-critical-thinking` | Source assessment and research coverage | Match claims to evidence; distinguish association from causation, missing reporting from absent work, and supported conclusions from assumptions. |
| `scientific-visualization` | Figure proposal, chart design, and visual review | Preserve raw observations, units, uncertainty, missing values, scales, transformations, comparison conditions, and accessible encodings. |
| `statistical-analysis` | Quantitative source assessment and comparison planning | Identify statistical summaries, sample/replicate units, uncertainty definitions, and assumptions; flag information needed to interpret comparisons. |
| `uncertainty-and-units` | Data mapping and model/plot specifications | Verify dimensional consistency, conversions, parameter units, and reported uncertainty. |
| `scientific-writing` | Storyboard narration and research summaries | Preserve qualifications, distinguish findings from interpretations, and keep statements traceable to source evidence. |

Read each applicable skill and its relevant references before implementing its
resource adaptation. Use only relevant rules; a narration request does not need
the entire scientific skill catalog. Domain-specific skills can be added when a
target paper requires them and their supported inputs can be supplied.

### Implementation requirements

- [x] Create reviewed, versioned scientific guidance resources alongside the
  existing AI-video resource. Record source skill paths, source hashes, resource
  versions, adapted directives, and intended stages.
- [x] Select the relevant resources explicitly per planning stage and include them in
  bounded prompts. Preserve required scientific rules when trimming context;
  report missing prerequisites rather than silently dropping them.
- [x] Persist the selected resource versions/digests in plan provenance and
  include them in prompt/cache identities. A guidance change affects new work
  without rewriting historical plans or approvals.
- [x] Define precedence: source evidence and deterministic scientific constraints
  govern factual content; author choices govern treatment within those constraints;
  cinematic guidance shapes presentation. Promotional examples cannot justify
  invented findings, exaggerated comparisons, or unsupported physical motion.
- [x] Keep LLM calls tool-free and typed. Skills recommending searches, Python,
  external services, or simulations do not authorize runtime tool execution.
  Required computation uses separately implemented, reviewed application code;
  missing data and unavailable capabilities become explicit issues.
- [x] Add fake-provider and prompt-contract tests proving the relevant guidance reaches each intended
  prompt, provenance/cache identities change with resources, unrelated skills are
  omitted, and scientific constraints survive competing cinematic instructions.

Further deterministic validation and representative scientific artifact review
remain tracked in the main implementation plan. Prompt guidance alone does not
verify evidence or grant scientific approval.

Acceptance: source assessment, visual planning, and narration receive their
applicable scientific guidance with recorded provenance. Existing cinematic
guidance remains active. Fixtures with missing units, ambiguous uncertainty,
unsupported causal claims, or image-only dynamics surface specific issues and
do not acquire fabricated facts through skill instructions.

## Architecture and compatibility

Use typed specs and trusted adapters. Evidence review, source assessment, and
planning remain in the host dispatcher; the API intake loop remains deterministic.
Preserve existing review rounds and final publication sign-off.

Include treatment, sources, assumptions, actions, and production bindings in
the relevant immutable hashes. An edit creates a new revision, invalidates the
affected approvals and outputs, and reuses unaffected work. Never rewrite a
historical approval or candidate to adopt the new plan.

Extend strict Python models, generated schemas/TypeScript, persistence, and UI
together. Decide whether existing JSON storage suffices after the contract is
defined; do not assume a database migration is necessary. If one is required,
rebuild the API, run `make db-migrate`, then `make integration`.

For implementation, run relevant `make verify ONLY=py` / `make verify ONLY=js`
checks, `make figures-browser-check`, and applicable integration/render checks.
Use `env -u PYTHONPATH` for Python tools. Tests use fake providers. Agents make no
LLM calls from Python, tests, scripts or smoke checks; live checks are done by the
owner in Studio via Chrome (see [AGENTS.md](../../AGENTS.md)). Rebuild changed images
through repository make targets in the documented source-fingerprint order.

The first delivery is Phases A and B, followed by the priority templates in
Phase C. Phase D is incremental. Track acceptance artifacts and remaining work
per phase without marking the entire capability backlog complete prematurely.

## Executable actions and preview correspondence

Extend the existing typed production plan rather than introduce a competing
workflow. Each shot requiring explanatory animation must specify:

- Scientific viewer goal and source bindings.
- Objects/components, their stable IDs, relationships, and reviewed asset versions.
- Initial state and expected ending state.
- Typed actions with target IDs, start/end times, dependencies, and supported
  parameters: for example attach, transport, release, separate layers, highlight
  a term, transform an equation, or compare verified curves.
- Camera framing and any timed view change, including what must remain visible.
- Narration/recording anchors, reading holds, and transition boundaries.
- Which movements are illustrative, measured, or computed from reviewed results.
- Expected visual outcomes and how each can be checked or reviewed.

Capabilities must advertise supported actions and required assets. Reject an
unsupported action before production or report the missing extension. Free-text
promises must not pass as executed animation parameters. Do not allow arbitrary
generated render code to bypass typed contracts.

### Preview and final output

A storyboard can use representative stills or simplified schematic movement.
An animation preview should exercise the approved action sequence cheaply, using
simplified assets and low render settings where appropriate. Final production
must execute that sequence with the reviewed production geometry, annotations,
materials, lighting, and intended camera work.

Both representations derive from the same source-bound scientific plan. Record
preview simplifications and preserve object/action correspondence. A camera
orbit or movement over a still image cannot substitute for a requested physical
interaction or reconstructed mechanism.

Original figures, intentionally static plots, titles, and reading holds remain
valid when chosen for their scientific purpose. Detailed quality does not mean
continuous motion or 3D in every shot. The check is whether the planned visual
explanation is delivered faithfully.

## Scientific skill attribution

The reviewed runtime directives adapt the installed Scientific Agent Skills by
K-Dense. Source files and references are identified by hashes in the application
resource. Bibliographic metadata checked against arXiv on 2026-11-17:

Kassis, T., Agarwal, V., He, Y., Patel, D., & Brueckner, A. M. (2026).
*Scientific Agent Skills: A Library of Procedural Knowledge for Research Agents*.
[arXiv:2609.00065](https://doi.org/10.48550/arXiv.2609.00065).
