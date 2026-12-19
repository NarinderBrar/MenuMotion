# Local reviewed lab (Task 7.3)

`feedback_delay_lab@1` now runs `information-horizon-gaussian@1` from a saved
`LabSpec` in `reviewed_simulation` mode. The science core and its numerical
implementation are unchanged. Catalog status is implemented; **availability still
requires the existing code-owned `reviewed_model_available` gate**, whose default
remains false. Implementation does not constitute domain review: Task 7.2's
provisional tolerances, missing authorised proposal and efference-copy discrepancy
remain open. No shared spec, migration or dependency changes were made. The catalog description
lists the supported core IDs and chart columns. Assembly now binds the code-owned
model version, model-output labels and a provisional rounded-MSD reference only
after the existing gate passes; other simulations still fail assembly. Validation
permits these output columns on a provenance dataset only for that gated template.

## Runtime and inputs

- `packages/lab-runtime/src/simulation.ts` owns template validation, presets,
  deterministic trial scheduling, aggregation, limits and declared reference checks.
  `apps/studio/lab/ReviewedLab.tsx` owns the plain CSS UI; `reviewed-worker.ts` is a
  built module worker at `/reviewed-worker.js`. The original science worker/Node
  protocol remains available unchanged. `Chart.tsx` extracts the existing SVG/table
  renderer for use by both modes. The explorer continues using `/worker.js`.
- Model parameter IDs are exactly the names in `lab-science/src/inputs.ts`, with
  their native units (seconds, µm, radians, ticks, µm²/s and integer substeps).
  `efferenceCopy` is numeric 0/1 in the unchanged spec. `trials` is an optional
  integer parameter/constant. Unknown names and model versions are unavailable;
  there are no guessed `dp`/`nz` aliases or generated kernels.
- Values resolve as core defaults, then `constants`, parameter defaults, and the
  active chapter's preset/control values. All spec slider endpoints, defaults and
  chapter presets are checked against the core limits; current values must also
  remain within spec bounds. Sliders show units, sources and assumed flags. Changing
  chapters restores that chapter's preset. Pause cancels the run; Resume restarts
  it with the same seed. Reset restores the chapter preset and restarts.
- Charts use `timeS` on x and any of `feedbackMsdUm2`, `yokedMsdUm2`,
  `feedbackSurvival`, `yokedSurvival` on y (other combinations of these columns are
  also supported). `dataset_id` identifies the simulated series and needs no NPZ.
  Capture-time survival uses actual hit flags, including endpoint captures.
  Tables remain available without WebGL. The code-owned model-output banner is
  present even if the spec incorrectly labels itself an illustration or recorded data.
- The assumptions panel shows authored assumptions, Gaussian/fixed-precision
  limitations, seed, model version and provisional reference status. G and its paired
  Monte Carlo SE appear on completion; neither is experimental evidence.

Example fixture: `apps/studio/tests/reviewed-lab-fixture.ts` emits a complete
protocol load fixture and independent core expectations, without loading test code
or external data. `packages/lab-runtime/tests/fixtures/simulation.ts` supplies its
minimal typed LabSpec. Use physical parameter IDs and chart columns above in real
drafts; the existing storyboard editor's CSV-oriented chart/control authoring is
unchanged. It can open the working simulation preview via `LabPreview`, which now
loads simulation specs without fetching canonical CSV results.

## Limits and fallback

Normal runs default to 256 trials; requests must be integers in [2, 512]. The
worker validates this independently of the UI. Every single trial must fit 200,000
weighted work units and the core's original validation/output budgets. Trials
retain the original seed-offset rule. The runner yields after each trial, reports
progress, handles aborts and enforces a ten-second deadline shared with any reference
runs. Partial/timed-out output is discarded. An outer UI watchdog terminates a
stalled worker after eleven seconds. Checks happen between bounded trials rather
than interrupting the numerical integrator; a cancellation can finish one trial
before taking effect. The worker itself can process cancellation via a newer run;
the UI cancels by terminating it.

If WebGL or Workers are unavailable, or worker construction/execution fails, the
same seeded runner runs on the main thread with at most 128 trials and a visible
notice. Integration time steps, physics and noise remain identical. Charts are SVG;
they do not require a GPU or network. This is a reduced ensemble, not interpolation
or a separate approximation to the dynamics.

A spec may declare up to eight interactive reference checks: `G`,
`feedbackRestrictedMeanS`, `yokedRestrictedMeanS`, and
`freeMotionMsdAtMemoryTimeUm2` (analytic diagnostic). Numeric model overrides,
`seed` and `trials` are supported for the ensemble checks; different overrides run
separately under the same deadline and trial caps. Results show source, actual value
and pass/fail against the spec's explicit absolute tolerance. Unsupported metrics
fail explicitly. The full 7.2 suite, including its half-decay sweep descriptors and
SE-based tolerance policy, remains the **offline acceptance suite**, rather than
silently treating those descriptors as single-ensemble metrics. Do not copy the
long runner's 4096-trial cases into an interactive spec capped at 512 trials.

## Thumbnails and isolation

The existing `lab_previews.py`/`lab_thumbnail.py` pipeline now accepts this template
with an empty canonical-results transfer. It runs the real built lab at the selected
chapter preset. Thumbnail rendering forces the deterministic 128-trial main-thread
profile, independent of GPU/worker availability. It waits for simulation completion
before screenshotting; the label is forced to model output. Per-chapter identity
includes preset, seed, model version, constants, reference cases, profile name and
bundle digest as well as the existing chart/assumption inputs. The sandbox still
uses no network and the unchanged separate-origin CSP (`connect-src 'none'`).
The 128-trial thumbnail may differ from a 256-trial interactive chart; this is an
explicit ensemble-size difference, not video consistency (Task 7.4).

## Verification

```sh
pnpm test
pnpm lint
pnpm typecheck
pnpm --filter @menumotion/studio build:lab
pnpm --filter @menumotion/studio build:workspace
node --experimental-strip-types --test packages/lab-runtime/tests/simulation.test.ts
env -u PYTHONPATH uv run --locked --all-packages pytest
uv run --locked --all-packages ruff check .
uv run --locked --all-packages ruff format --check .
uv run --locked --all-packages mypy
make reviewed-lab-browser-check
```

Use the already-installed optional Playwright tooling; if absent, the browser
script skips cleanly (it also skips without Chromium or the built bundle). The
existing optional pinned package can be supplied with `uv run --locked
--all-packages --with playwright==1.56.0 python
apps/studio/tests/reviewed_lab_browser.py`. No dependency is added to the project.
The check needs no database or application server: it routes a synthetic host at
the allowed Studio origin and serves the lab on an ephemeral loopback port, without
contacting the real Studio. Chrome's local-network navigation checks are disabled
only in that synthetic-host harness; the lab CSP and origin/message validation
remain active. Reports and full-page screenshots go to
`.cache/studio/reviewed-lab/`.

The runtime tests cover bounds, unsupported models/controls, deterministic CPU
agreement, progress, cancellation/deadlines, fixed output labels and reference
execution. Default (256) and fallback (128) ensembles pass G(0), all four half-decays,
free-motion MSD and heading correlation using the unchanged provisional tolerance
file. Existing science tests retain all closed-form/limit checks. Thumbnail tests
cover preset/seed/model/constants/reference identity and simulation without NPZ.
The browser check exercises worker and both fallback paths, gains against the CPU
core, a direct worker request above the trial limit, keyboard sliders, chapters,
pause/reset, reference display and no external requests.

Lead after merge: rebuild the services/labshot image, open a gate-authorised saved
simulation draft, check the workspace iframe and autosaves, and request chapter
thumbnails through the real queue/gVisor boundary. Confirm repeat requests reuse
images and a preset/seed edit invalidates the appropriate images. Those live
queue/object-store checks were not run in this lane. Run the existing explorer
browser check as well. Scientific acceptance still requires Task 7.2's domain review;
this lane does not enable it through a prompt or manuscript assertion.

Measured in this lane (2026-11-11): 72 Node and 32 page tests passed;
721 Python tests passed, 159 skipped for absent integrations/optional tooling, with
one existing Starlette/httpx deprecation warning. Lab/workspace builds, Prettier,
TypeScript, Ruff lint/format and mypy passed. Real Chrome passed all three browser
profiles including the direct worker-cap rejection. Browser artifacts were reviewed
locally and remain ignored. Sandbox process/thread restrictions stalled the existing
worker/CLI and Starlette fixtures; the complete suites passed outside the sandbox
with automatic approval. Offline UV used the existing cache; no packages were
fetched. Nothing was pushed or merged and the implementation plan was not edited.
