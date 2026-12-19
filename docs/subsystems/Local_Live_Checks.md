# Local Live Checks

This document catalogs every live verification, smoke test, and check target defined in the `Makefile`.

> **Policy (owner, 2026-11-18):** agents make no LLM calls, whether from Python, tests,
> scripts or smoke checks. Any check that would call a real model (`--live` scripts,
> the intake dispatcher, provider smoke runs) is run by the owner, and end-to-end
> behaviour is tested by the owner in Studio via Chrome. Agents finish the code, run
> `make verify`, rebuild, and ask the owner to test in Chrome. See [AGENTS.md](../../AGENTS.md).

## Target Matrix

| Target | What it verifies | What it needs | Mutates & Restores | Report Location |
| --- | --- | --- | --- | --- |
| `cpu-smoke` | gVisor runtime availability and CPU render container execution | images (`cpu-smoke`), gVisor runtime (`runsc`) | No | see script |
| `integration` | Runs full suite of integration tests across API, services, queues, and storage | stack, worker, images, network (`MENUMOTION_INTEGRATION=1`) | see script | pytest output / `.cache/` (see script) |
| `revisions-smoke` | Local project revisions workflow and revision rules | stack (see script) | see script | see script |
| `contracts-check` | Python and TypeScript contract and spec generator output consistency | None (local spec tools) | No | see script |
| `scorer-check` | Eval scorer evaluation logic and output consistency | see script | see script | see script |
| `s5-check` | S5 lab iframe spike behavior and messaging | Node.js | see script | see script |
| `studio-browser-check` | Real local profile UI and hostile-page request handling | stack (API `http://127.0.0.1:8000`), browser (Playwright Chromium) | Yes (restores name) | see script |
| `jobs-smoke` | Local job queue dispatch and worker execution | stack, worker (see script) | see script | see script |
| `upload-browser-check` | Real browser upload retry and reload verification | stack (API `http://127.0.0.1:8000`), browser (Playwright) | Yes (synthetic projects removed) | see script |
| `ingest-check` | Safe ingest pipeline security and sandbox invariants | see script | see script | see script |
| `ingest-smoke` | Local ingest smoke execution on sample inputs | see script | see script | see script |
| `parser-unit-check` | Parsing unit test suite with DuckDB backend | DuckDB (`duckdb==2.0.0`) | No | pytest output |
| `parser-check` | Parser logic and schema extraction checks | see script | see script | see script |
| `parser-smoke` | Local parsing execution against fixtures | see script | see script | see script |
| `intake-smoke` | Local intake stage progression and data flow | see script | see script | see script |
| `intake-browser-check` | Local intake browser workflow in Playwright | stack, browser (Playwright) | see script | see script |
| `intake-check` | Intake service validations and state handling | see script | see script | see script |
| `dashboard-browser-check` | Local dashboard UI rendering and interactions | stack, browser (Playwright) | see script | see script |
| `llm-smoke` | Local LLM gateway connectivity and routing | stack / LLM gateway (see script) | see script | see script |
| `evidence-media-check` | Evidence media extraction and container processing | images (`menumotion-evidence-media:local`) | see script | see script |
| `evidence-check` | Evidence fixture evaluation and integrity | see script | see script | see script |
| `evidence-smoke` | Local evidence pipeline execution | see script | see script | see script |
| `evidence-t0-check` | Repeatability of T0 evidence extraction across 3 runs | see script | see script | see script |
| `plan-check` | Plan fixtures generation and schema compliance | see script | see script | see script |
| `render-check` | Builds render image and executes render jobs integration suite | images (`menumotion-render:local`), stack, worker (`MENUMOTION_INTEGRATION=1`) | see script | pytest output |
| `workspace-browser-check` | Live workspace review with multiple scenes | stack, `MENUMOTION_WORKSPACE_PROJECT` (disposable review project), browser (Playwright) | No (see script) | see script |
| `figures-browser-check` | Intake figure treatments, autosave/reload, mobile and frozen controls using synthetic APIs | built app served locally, Playwright/Chrome | No project changes; local screenshots | `.cache/studio/figures-panel.png` |
| `phase-e-unit-check` | Figure/source contracts, mixed panels, numeric conflicts and approval gates | local Python environment | No services or model calls | pytest output |
| `phase-e-integration-check` | Choices through real sandbox production, fixture final review, private export, cancellation/retry, selective reuse and history | stack, gVisor, current Manim/compose images | Isolated test schemas/private objects; cleaned afterward; controlled plans, no models | `.cache/phase-e/<case>/` and pytest output |
| `phase-e-artifact-check` | Export hashes, exact timed frames, static/guided actions and whole-source ending | three completed lifecycle cases, compose image, gVisor | Local review files only | `.cache/phase-e/<case>/artifact-review.json` and contact sheets |
| `storyboard-browser-check` | Storyboard playback, figure proposals, treatment edits and render blocking using synthetic APIs | built app, Playwright/Chrome; starts a temporary local server | No project changes; local screenshots | `.cache/studio/figure-workflow.png` |
| `figure-modes-check` | Static and guided source-image samples through the offline Manim sandbox | `menumotion-manim:local`, gVisor | Local synthetic samples only; no model calls | `.cache/figure-workflow/` |
| `lab-browser-check` | Read-only live lab check against served stack | stack, `MENUMOTION_WORKSPACE_PROJECT`, browser (Playwright) | No ("No draft mutations") | see script |
| `previews-browser-check` | Live scene preview smoke on disposable review project | stack, worker (CPU worker), images (render images), `MENUMOTION_WORKSPACE_PROJECT`, browser (Playwright) | No (see script) | see script |
| `lab-thumbnails-check` | Chapter thumbnail rendering and selective re-render on takeaway edit | stack (database and object store), images (`menumotion-labshot:local`, gVisor), `MENUMOTION_WORKSPACE_PROJECT` (<T0 uuid>) | Yes (edits takeaway, restores original) | `.cache/studio/lab-thumbnails/` |
| `compositor-t10-check` | Video compositor integration test suite (T10) | stack, worker, images (`MENUMOTION_INTEGRATION=1`) | see script | pytest output |
| `lab-storyboard-browser-check` | Live direct-edit/T12 storyboard check in browser | stack, `MENUMOTION_WORKSPACE_PROJECT` (disposable review UUID), browser (Playwright Chromium) | Yes (restores lab including on failure) | see script |
| `production-t0-check` | Live CPU T0 acceptance against an existing bound project (no model calls) | `MENUMOTION_PRODUCTION_PROJECT` (<uuid>), stack/API (`http://127.0.0.1:8000`), worker | Yes (approves and renders production candidate) | see script |
| `worker` | Restarting host CPU worker loop for local live checks | `PROJECT` (UUID), stack/API (`http://127.0.0.1:8000`) | Processes jobs from queue (see script) | stdout / process logs (see script) |
| `verify` | One line per check: tests, lint, types, and contracts | python, node/pnpm (optional `ONLY=py` or `ONLY=js`) | No | stdout (prints failing test names or tool tail) |
| `rebuild` | Rebuild bundles, images, and stack in required order | docker, database, node/pnpm (optional `IMAGES`, `SKIP_STACK`) | Recreates stack containers, runs migrations | stdout / docker build output |
| `lanes` | Status, commits ahead, dirty files, and agent state across worktrees | git worktrees (optional `BASE`, `LOGS`) | No | stdout |
| `compare-images` | Compare PNG stills or thumbnails with baseline and print numeric SSIM verdict | `BASE`, `CAND` (paths/directories), optional `DIFF` directory | No (writes diff PNG if requested) | stdout, optional diff PNG under `DIFF` path |
| `reviewed-lab-browser-check` | Offline check of built reviewed lab, worker, and fallback paths | built lab (`make lab-build`), Playwright browser (no stack/database) | No | see script |
| `submit-changes-smoke` | Host-only disposable T0 scoped revision through temporary Claude Code | stack/API, Claude Code provider (`--provider claude-code`) | Yes (disposable T0 project) | see script |
| `lab-reference-long` | Long science reference case simulation and comparison | Node.js (`node --experimental-strip-types`) | No | stdout / see script |

Phase C render checks: `make cargo-actions-check`, `make priority-charts-check`,
`make image-comparison-check` (static, relative and registered), and
`make explain-actions-check` (term highlights, pipelines, affine derivation/plot).
These use disposable synthetic fixtures through the real local queue; stills,
full clips, contact sheets and reports are retained in their `.cache/` directories.
See [the capability inventory and scientific boundaries](Visual_Templates_and_Contracts.md).
`make phase-c-unit-check` runs focused source/contract regressions without rendering.
`make phase-c-integration-check` exercises production input binding;
`make model-frames-check` verifies saved model-curve values against rendered axes.

Phase D input checks: `make phase-d-unit-check` validates the bounded TIFF
contract using generated fixtures. `make phase-d-microscopy-check` verifies one
paper-bound raw TIFF and its display mapping without model calls or production
jobs. `scripts/check_phase_d_microscopy_queue.py` runs a disposable fixture project
through the real still/preview/final render queue and verifies source pixels,
window, focus timing and provenance. See
[the source benchmark and its limits](../../scripts/capability_pipeline/Phase_D_Batches_03_06_Report.md).

Phase D pipeline checks: `make phase-d-pipeline-check` runs offline controller,
runner and export regressions. `make phase-d-pipeline-pilot` runs inventory,
assessment, planning and reporting against the read-only paper collection; no
coding agent is invoked. `make phase-d-pipeline-report` regenerates the CSV and
Markdown exports for an existing run. Live bounded task execution requires an
explicit `--enable-agent --runner opencode --model ...`; see
[the operator guide](../../scripts/capability_pipeline/Phase_D_Pipeline_Operator_Guide.md) for state layout,
verification boundaries and human-review gates.

Phase D field templates: `scripts/check_field_templates.py` renders every synthetic
fixture and the paper-014 / PDB 3OCR benchmarks through the real Matplotlib
adapter (validate, plan, render, verify) at all three tiers. It needs the pinned
runtime, so run it in the sandbox image with the working tree mounted:
`docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/work:ro"
-v "$PWD/.cache/phase-d/field-templates:/out" -w /work -e
PYTHONPATH=/work/services/agent/src:/work/services/api/src:/work/packages/spec-types/python:/work
--entrypoint python menumotion-matplotlib:local -m scripts.check_field_templates --output /out`.
Regenerate fixtures with `python -m scripts.phase_d_template_fixtures`, then run
Prettier on `adapters/matplotlib/examples/field_templates.json`.

## Typical order after a merge

1. `make verify`
2. `make rebuild`
3. `make worker PROJECT=<uuid>` in a second terminal when a check needs a worker
4. `make integration`
5. browser/live checks
6. `make compare-images` against saved baselines
