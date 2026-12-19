# Local approval and private production (Task 4.9)

The newer [scene review workflow](Local_Scene_Review.md) uses up to five repair
rounds, retains renderable candidates for human review after QA findings, and adds
saved text/Manim/Blender presentation choices. Its detailed Manim previews use the
actual rendered video. The fallback behavior below applies when no renderable
candidate is available, rather than merely because visual QA requested changes.

## Two-figure recreation fallback (2026-11-19)

When a scene recreates two figures and has a unique narration anchor, generation
fallback uses `image_compare@1` with both sources, relative guided zoom and a return
to the complete images. It preserves narration, timing and evidence references.
Both figure proposals recognize this as `animate_original`, retaining the requested
recreation choice and an explicit fallback explanation. Citing a second figure
while displaying only the first does not satisfy that second figure's treatment.

This replaces a first-image-only fallback that left paired signal figures blocked
for missing reconstruction data. It does not invent underlying measurements or
claim reconstruction succeeded. Render warnings now expose per-figure missing
inputs instead of only reporting a generic treatment mismatch.

Fake-provider regression coverage checks both image bindings, executable comparison
parameters, proposal readiness and unchanged science. The owner checks the actual
paired-image appearance and fallback badges in Chrome before rendering.

## Overview

### Generated-animation style is advisory (2026-11-19)

Font choices, background colours, palette membership and element colours are
review notes, not rejection criteria. Static Manim/Blender policy checks and the
Blender runtime colour helper no longer enforce the suggested palette. The helper
accepts any valid RGB hex colour. If style generation is unavailable, a default
suggestion lets animation generation continue.

Generation prompts describe style as optional, and visual QA records aesthetic
suggestions separately in `style_notes`. Advisory notes are retained in accepted
attempt history and generation notes; they do not cause retries or template
fallback. Execution safety, supported drawing calls, locked scientific text,
source coverage, legibility and actual render failures retain their checks.
Scientific colour meaning (for example, reversing a source legend) remains a
content issue; matching the suggested aesthetic palette does not.

Code prompts explicitly request the structured `{code: string}` response. Failed
gateway requests expose their saved error message instead of always reporting a
structured-output failure. Existing failed generation records remain historical;
the owner must regenerate affected scenes through Chrome to obtain new results.

Fake-provider coverage exercises style-only acceptance on attempt one, advisory
QA notes, missing background/font variations, unavailable style generation and
unrestricted Blender RGB conversion. Rebuild services and both Manim and Blender
sandbox images after changing these policies so adapter fingerprints match.

Owner Chrome check: in the affected robot-balance project, open Change requests,
select Scene 01, use **Regenerate this scene**, submit the request, and review the
new generation checks after the owner-run dispatcher handles it. Repeat for Scene
02 or 05. Font/palette/background differences may appear as style notes but must
not produce `static rejected`. Scene 12 may still need a retry after its model
service becomes available; saved diagnostics identify availability as its failure.

Production uses the existing fixture-only CPU render and composition queue. It
makes no LLM/provider calls and adds no dependencies or scheduler. Migration 023
adds immutable production snapshots and a composition pointer on generation runs;
candidates reuse the existing immutable, owner-scoped candidates table.

## API and snapshot

POST `/v1/projects/{id}/production-estimate` and `/approve` accept
`{base_revision, expected_version, scene_ids?: [], dirty_unsaved?: false}`.
An empty selection means all scenes; explicit IDs retain storyboard order.
The estimate must be shown before the UI enables Approve. Both operations lock
the owned project, check acknowledged draft version/head, fixture/review status,
critical/error plan and unresolved draft issues, adapter support and the D8 cap.
Saved draft changes are frozen with the same append/save primitives as the
revision endpoint, within the reservation and enqueue transaction. Local pending
edits disable the button; `dirty_unsaved:true` also rejects headless requests.
The server cannot observe edits that a client has never transmitted.

The immutable snapshot includes the full approved revision (storyboard, evidence,
Lab and Page), selection, exact adapter chunks/cache keys, narration and estimate.
Prior budget charges and outstanding reserves count against the project's existing
provisional cap. Current CPU adapters and composition are unpriced; a durable
zero-micro-USD reservation is recorded before queueing. Priced or GPU adapters
fail closed: paid production/rate reconciliation is outside this CPU lane.

Optional `voiceover_artifact_id` and `segments:[{start,end,text}]` select a private
project WAV and immutable transcript, with the same baseline/profile fallback and
alignment checks as composition. Estimate does not bind a new transcript; approval
binds it atomically. Script timing follows the compositor's 150 words/minute rule;
silent timing follows narration intervals. No TTS is invoked. The workspace uses
script/silent narration; recording selection is available through the API.

## Graph, status and candidate

Each selected scene renders final-tier two-second animation plates (1080p/30 FPS
for Manim/Matplotlib). Composition trims or holds these to narration duration,
as in Task 4.6. Exact final cache hits reuse private output across revisions;
still/preview quality cannot substitute for final. Chart scenes require their
existing project-owned canonical result bindings. No chart data is synthesized.

Render/composition completion hooks advance the persisted graph inside the existing
completion transaction. Composition is queued only once every selected scene's
chunks are cached. Cached compositions can immediately produce a candidate.
There is no browser-dependent scheduler. A run blocks further approval while
active. `GET /production` returns scenes, queue failures, encode status and candidate
IDs. `/production/{run}/retry/{scene}` retries failed scene chunks and, if failed,
the encode job using a fresh bounded queue attempt window. `/cancel` fences only
this graph's pending render/encode work and returns the project to storyboard
review. Existing unrelated still previews continue working.

`ProductionPanel.tsx` subscribes to durable `job.changed`, `production_progress`
and `candidate_ready` events through `project-events.ts`, with a three-second
status fallback. It shows backend refusal text, estimate, per-scene states, retry,
cancel, private MP4 and manifest links. After cancellation or a frozen approval,
reload the workspace before starting another run so the editor reads the new head.

GET `/candidates/{candidate}` returns the immutable manifest and its canonical hash.
It lists approved revision/hash, ordered scene content hashes, evidence labels,
render artifact IDs/file hashes/tool versions and MP4/VTT/report identities/tool
versions. `/candidates/{candidate}/video.mp4` delegates to the owned composition
reader, which verifies private object size/hash. All routes retain the local
ownership, Host/Origin and no-store boundary. No public/release URL is created.
The candidate freezes Lab/Page source content; exporting those surfaces as release
artifacts remains outside this private video candidate path.

## Verification and live acceptance

Offline checks:

```sh
env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_production.py tests/test_production_integration.py tests/test_composition.py
env -u PYTHONPATH uv run --locked --all-packages ruff check .
env -u PYTHONPATH uv run --locked --all-packages ruff format --check .
env -u PYTHONPATH uv run --locked --all-packages mypy
pnpm test
pnpm lint
pnpm typecheck
pnpm --filter @menumotion/studio build:app
```

The live check requires a disposable T0 synthetic review project with chart result
bindings, current services and CPU adapter/composition images, migration 023 and a
running CPU agent. Prepare its existing plan without calling an LLM in this step.

```sh
MENUMOTION_PRODUCTION_PROJECT=<uuid> make production-t0-check
# Optional explicit IDs instead of positions 2, 3 and 5:
MENUMOTION_PRODUCTION_PROJECT=<uuid> MENUMOTION_PRODUCTION_SCENE_IDS=s2,s3,s5 make production-t0-check
# Same acceptance as an opt-in integration test:
MENUMOTION_INTEGRATION=1 MENUMOTION_PRODUCTION_PROJECT=<uuid> env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_production_integration.py
```

The check approves real selected scenes, waits for automatic composition, fetches
private MP4/manifest, verifies manifest hash, ordered selection, CPU/unpriced
estimate, ffmpeg provenance and 75-second encoded duration. It saves review copies
under `.cache/production/T0/` and leaves the candidate for visual review. A project
whose script word counts do not produce 75 seconds fails that duration assertion;
the script never changes narration to manufacture acceptance. Integration skips
without the opt-in stack/project configuration.

The lead must verify migration replay, live rendering and 75-second T0 output,
charts/captions/badges, event delivery, ownership, retry after an interrupted scene,
cancel fencing, completed-cache reuse and simultaneous approval/cap contention.
Docker/PostgreSQL and live acceptance are unavailable in the coding sandbox.

Offline verification on 2026-11-11: **697 Python tests passed, 156 skipped**,
including twelve production unit cases. Ruff checks/formatting, mypy, JavaScript
tests (nine Node test files and 32 page tests), lint, TypeScript and the workspace
production build passed. The complete Python suite ran outside the sandbox to
avoid the existing TestClient startup restriction. No live stack or paid service
was used, and the T0 acceptance remains unverified here.
