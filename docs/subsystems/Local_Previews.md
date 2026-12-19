# Local scene previews (Task 4.5)

`menumotion_api.previews` requests one `still` chunk per supported scene through the
existing `render_chunk` queue, sandbox and immutable render cache. Migration
`019_scene_previews.sql` indexes each project/scene/content-hash combination. No
LLM, planner, provider, new dependency or job kind is involved.

The render cache identity includes the complete adapter spec, exact adapter
version and scene content hash. Requests serialize on the owned project lock and
deduplicate by scene/hash. Completed previews survive revision freezes and
restores; pending work fenced by a new revision is queued on that new fence.
Terminal job failures appear in the listing; the existing queue handles retries.
Editing the scene or advancing the revision permits new work after a terminal
failure. Unsupported templates and missing bindings have an explicit reason.

## Inputs and representative frames

Matplotlib consumes `Visual.results_ref` as the private input named `results`.
The existing render-input resolver requires a project-owned canonical NPZ with
its exact SHA-256, and the worker/adapter verify its plotted values against the
arrays. Build and bind results before sealing the revision, following
[Local_Canonical_Results.md](Local_Canonical_Results.md). Preview requests do not
silently change revision content or substitute generated chart points.

Figure/equation parameters can already identify an owned artifact UUID. Evidence
figure IDs resolve through the figure's artifact hash; evidence equation IDs
produce a deterministic private UTF-8 text artifact from the validated expression.
Only the render spec receives the resolved UUID; the stored scene stays intact.
The existing adapter checks MIME, dimensions, equation allowlist and checksums.

The SDK describes the representative frame with a time and description, not an
integer frame number. Manim and Matplotlib implement that state at still-file
index **0**, with one frame at 960×540 and 30 FPS. The reference adapter uses
512×288. API/event `frame` is `{index: 0, time_s, description}` from the catalog;
for Manim/Matplotlib `time_s` is 1. The preview layer does not replace it with a
midpoint or render an entire animation.

## Evidence footer and events

After normal render verification, completion appends an opaque 33-pixel footer
at these resolutions and writes a separate private PNG artifact. Source pixels
remain unchanged. The footer uses a fixed bitmap font, fixed colours, deterministic
PNG encoding and the scene's validated enum only: Recorded data, Model output,
Illustration or AI illustration. No caption text is accepted by the endpoint.
The stdlib PNG decoder supports all five RGB/RGBA filters, checks CRCs and bounds
dimensions/decompression. Stamping is outside the adapter cache: the raw render
manifest and verification hashes remain valid.

The stamped artifact, preview index and event commit in the render completion
transaction, with attempt fencing checked again after storage/stamping. Each
completed scene emits `scene_preview_ready` with exactly
`{scene_id, content_hash, artifact_id, evidence_label, frame}`. A cache hit can
materialize the footer immediately; an already indexed still emits no duplicate
event. Objects written before a failed transaction follow existing project object
cleanup behaviour.

## API and workspace

All endpoints enforce local ownership and the existing no-store/access boundary.

- `POST /v1/projects/{id}/previews`, body `{draft_version: n}` or `{revision: n}`,
  requests missing previews. `{}` selects the current draft. A stale draft/version
  returns 409; selecting both revision and draft returns 422. The normal
  `X-MenuMotion-Local-Request: 1` header is required for writes.
- `GET /v1/projects/{id}/previews` accepts the same optional selection as query
  parameters and reads without queueing. Both routes return `{previews, timeline}`.
  Each preview includes scene ID, content hash, artifact ID/link, status, reason,
  evidence label and frame metadata. Missing hashes never inherit an older image.
- `GET /v1/projects/{id}/previews/stills/{artifact_id}` serves private PNG bytes
  only when that artifact belongs to a scene preview in that owned project.
  Stored size and checksum are verified; no object-store URLs are exposed.

`ScenePreview.tsx`, `scene-previews.ts` and `scene-previews.css` add rail/inspector
stills and a silent animatic player with play/pause and seek. After the existing
800 ms autosave succeeds, a further 500 ms debounce requests the acknowledged
draft version. Pending/conflicting/failed saves never schedule previews. The
client uses `subscribeProjectEvents` for completion and polls every three seconds
to recover missed SSE events and show job failures. Saved hashes are matched
before displaying pixels, including during the debounce window. Headless callers
should POST previews after their own save/freeze; no revision or Submit changes
AI flow was changed.

The JSON timeline holds scenes in storyboard order for their narration interval.
**The shared SceneSpec has no `duration_s` field**: its duration is
`narration.end - narration.start`, also used by the workspace duration editor.
The timeline exposes this as `duration_s`. No shared contract change was made.
Voiceover, audio, overlays/composition and MP4 output remain Task 4.6. Current
revision/queue APIs still require synthetic fixtures; this feature preserves
that existing gate, including its prohibition on recorded-data-labelled fixture
revisions. The stamp and chart units cover recorded-data labels independently.

## Verification

Run from the repository root (set `UV_CACHE_DIR=/tmp/menumotion-previews-uv` if the
normal uv cache is read-only; `UV_OFFLINE=1` prevents dependency downloads):

```sh
env -u PYTHONPATH uv run --locked --all-packages pytest -q
env -u PYTHONPATH uv run --locked --all-packages ruff check .
env -u PYTHONPATH uv run --locked --all-packages ruff format --check .
env -u PYTHONPATH uv run --locked --all-packages mypy
pnpm test
pnpm lint
pnpm typecheck
pnpm --filter @menumotion/studio build:workspace
```

Final offline run: **643 Python tests passed, 153 skipped** (opt-in integration
and unavailable optional runtimes); JavaScript tests, formatting, static types
and the production workspace build pass. The browser script skips cleanly
without its configured project.

The preview tests cover scene-hash selection, canonical bindings, evidence-input
resolution, deterministic footer pixels/labels/all PNG filters, timeline order
and timing, HTTP ownership and validation, stale-image exclusion, dedupe, revision
fencing and exact event payloads. Browser unit tests cover interval boundaries
and excluding old hashes while preserving unchanged stills. Starlette TestClient
hangs during event-loop startup inside this restricted sandbox; the offline HTTP
suite passes when run outside that restriction.

For the lead, apply migration 019, build the workspace and current services/render
images, start the local stack and CPU agent, then run:

```sh
MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_previews_integration.py
MENUMOTION_WORKSPACE_PROJECT=<disposable-review-project-uuid> make previews-browser-check
```

The integration test has reference and Matplotlib cases. The latter reads the
actual staging `speed_vs_fuel.csv`, builds its canonical arrays with a synthetic
model-output label compatible with the fixture gate, binds them to scenes and
renders through the real worker. Both cases check stamped bytes, events, queued
request dedupe, completed reuse, one-scene parameter invalidation and freeze
reuse. They skip without `MENUMOTION_INTEGRATION=1`; Docker/PostgreSQL/S3 and real
rendering are unavailable in the coding sandbox.

The browser script skips without its project/stack/Playwright/browser. Use two
renderable scenes with bound results and a title card, reference card or scatter
fit for its parameter-edit check. It verifies arriving images, reuse, one-scene
invalidation, playback timing and no model/planner requests, then restores its
edit only if no other writer changed that draft. Reports/screenshots are under
`.cache/studio/previews*`. The lead must visually confirm footer legibility and
real CSV charts, and verify live SSE delivery, migration replay and worker fencing.
