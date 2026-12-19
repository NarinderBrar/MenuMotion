# Phase D Capability Pipeline Operator Guide

This is a host-side development tool, not an application service. It coordinates
evidence-backed capability work over the Phase D paper collections. It does not
grant human acceptance, replace scientific review, or establish the Phase E
intake-to-export workflow.

## State and paths

- Source paper collections are read-only. The default collection is
  `$MENUMOTION_DATA/Papers_50_Diverse`.
- All mutable state lives under `.cache/phase-d-pipeline/<run-id>/`.
- The SQLite database is the scheduling source of truth. CSV files are exports
  only and are never read back by the scheduler.
- A run ID pins the repository, collection, selection sources, rules and checks
  files. Changing any of those requires a new `--run-id`. Limits (`--timeout`,
  `--max-attempts`, `--max-output-bytes`) are per invocation and can change.
- Each stage records the artifact it produced in the state database; later stages
  read that record, never the newest file on disk.

## Offline sequence

```
make phase-d-pipeline-check
make phase-d-pipeline-pilot PHASE_D_RUN_ID=phase-d-default
make phase-d-pipeline-report PHASE_D_RUN_ID=phase-d-default
```

Equivalent direct stages:

```
uv run --locked --all-packages python -m scripts.phase_d_pipeline inventory
uv run --locked --all-packages python -m scripts.phase_d_pipeline assess
uv run --locked --all-packages python -m scripts.phase_d_pipeline plan
uv run --locked --all-packages python -m scripts.phase_d_pipeline status --json
uv run --locked --all-packages python -m scripts.phase_d_pipeline report --json
```

`inventory` imports both batches, checks PDF hashes against the manifest, caches
bounded line-addressed text slices, and records blocked/unavailable identities.
`assess` emits deterministic proposals with evidence references; it never sets
review state. Each paper's cached assessment depends only on that paper's
evidence, sources, the rules content and the catalog, so changing one paper does
not reassess the others. `plan` freezes source-specific benchmarks and
deduplicates gaps into bounded handoffs, one task per gap. Gaps whose papers lack
downloaded numeric/calibration/mesh inputs still become tasks, but they stay
`benchmark_ready` (waiting on inputs, listed in `last_error`), not `ready`.

Task IDs are `T-<gap_key>-<ladder>-<fingerprint prefix>`; read them from `status --json`.
When inputs change, `plan` creates a new task and marks the superseded,
not-yet-started task `stale`. Started or finished tasks keep their records.

## Reviewed inputs

Two reviewable files in `docs/benchmarks/phase_d_batch_02/` replace the keyword
placeholder once a paper has really been assessed:

- `sources.json` registers downloaded inputs (URL, version, licence, SHA-256 and
  a repo-relative `local_path`, normally under `.cache/phase-d/sources/`). Every
  `inventory` re-hashes the local copies; a missing or altered copy is reported
  as `unavailable_locally` or `hash_mismatch`, never trusted.
- `assessments/<paper_id>.json` holds one reviewed assessment per paper, with
  evidence pinned by hash, templates that must exist in the catalog, and gaps
  that name their required sources. If the paper text or a required source
  changes, the assessment is downgraded to `stale` or blocked automatically.

Once any reviewed assessment exists, keyword-placeholder gaps appear only as
`unreviewed_gap_hints` in the plan and never become tasks. Export the batch
tracker with:

```
uv run --locked --all-packages python -m scripts.phase_d_pipeline --run-id batch-02 export-tracker
```

It writes `docs/benchmarks/Phase_D_Batch_02_Papers.csv`, with separate fields for
PDF integrity, text review, source assessment, implementation, render
verification, generalization, full workflow and author acceptance.

Template ladder: every task has a `ladder_target`. A gap whose real inputs are
present gets one `verified` task. A gap whose real inputs are missing gets a
`placeholder` task that is `ready` at once, with a synthetic benchmark (fixture
policy: declared seed, units and ranges, labelled illustrative, no values from the
papers), plus a `verified` task that stays `benchmark_ready` until the inputs are
registered. When the inputs arrive, an unstarted placeholder is superseded by the
now-ready verified task. Task IDs are `T-<gap>-<ladder>-<hash>`. Demand ranking is
not implemented yet; see
[the build plan](Phase_D_Capability_Pipeline_Build_Plan.md#template-first-tasks).

## Isolated execution and verification

```
uv run --locked --all-packages python -m scripts.phase_d_pipeline run-task --task T-<gap>-<ladder>-<hash> --runner fake
uv run --locked --all-packages python -m scripts.phase_d_pipeline resume --runner fake
uv run --locked --all-packages python -m scripts.phase_d_pipeline verify --task T-<gap>-<ladder>-<hash>
```

Fake runner scenarios are `success`, `agent_failure`, `timeout`, `interrupted`,
and `repair_exhaustion`. A task gets one initial attempt plus one explicit
targeted repair, run with a second explicit `run-task`; failures are never
auto-retried. If the isolated baseline cannot be built, the claim is released and
no attempt is consumed. `resume` reconciles completion markers first, leaves an
attempt alone while its lease is live (another controller may still be running
it), marks it `interrupted` only after the lease expires, and releases claims
abandoned before an attempt was recorded. Interrupted attempts are not restarted
automatically.

The isolated checkout is HEAD, plus the exact tracked diff, plus every untracked,
non-ignored file under `scripts/`, `services/`, `packages/`, `tests/`, `docs/`
and `infra/`. Ignored files such as `.env` are never copied. A patch may change
only the task's allowed paths: adapters, the planner package, `tests/test_*.py`
and `docs/benchmarks/**`. Patches that touch anything else, including the
pipeline itself, fail the attempt.

Live agent execution is opt-in and never the default:

```
uv run --locked --all-packages python -m scripts.phase_d_pipeline run-task \
  --task T-<gap>-<ladder>-<hash> --runner opencode --model <explicit-model> --enable-agent
```

The runner preflights the installed OpenCode CLI for `--dir`, `--format`, and
`--model`, runs only in an isolated checkout, records usage as measured only
when provider metadata supplies it, and otherwise leaves token/cost values
unknown. No credentials, commits, pushes, publishes, approvals, global config
changes, or recursive delegation are permitted. These rules are instructions
in the prompt. OpenCode is not sandboxed beyond `--dir`: it inherits the host
environment and filesystem access. Usage is summed over every usage event
OpenCode emits.

Verification runs only allowlisted commands from
`docs/benchmarks/phase_d_pipeline/checks_v1.json`, inside the attempt's isolated
checkout. The checkout's own `src` directories come first on `PYTHONPATH`, so
the patched code is what gets tested, not your working tree. Verification refuses
to run if the checkout changed after the attempt recorded its patch. Required
checks are the planner catalog tests, the tests the patch adds or changes (a
patch without tests fails) and ruff on the changed Python files. Passing all
required checks sets `technically_verified`, not `accepted`. Re-verifying marks
older verification records stale and keeps them. The optional microscopy check
is skipped when the real TIFF source is unavailable.

## Human review and reporting

```
uv run --locked --all-packages python -m scripts.phase_d_pipeline record-review \
  --task T-<gap>-<ladder>-<hash> --status accepted --reviewer <name> --rationale "<evidence-based decision>"
```

Reports are written to `.cache/phase-d-pipeline/<run-id>/reports/`:

- `batch_report.md`: batch coverage, task states, holdout notes, claim boundaries.
- `usage_report.md` and `exports/usage.csv`: measured values only, no invented savings.
- `exports/papers.csv`, `tasks.csv`, `attempts.csv`, `verifications.csv`, `reviews.csv`.
- `report.json`: machine-readable summary.

`paper-042` is marked `development_contaminated`; it is not an unseen holdout
because it already drove `native_microscopy@1`. Unverified PDFs, missing text,
and missing supporting source files are reported as blocked or unavailable.
`original-*` papers have no collection text, so they are reported blocked for
evidence. An accepted task cannot be reviewed again. `changes_requested` marks
the task failed so that one targeted repair can run if attempts remain.
