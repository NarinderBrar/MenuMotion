# Detailed Blender Quality and Token Efficiency Plan

Status: Phases 1–7 implemented in code (seven batches); owner Chrome validation is
open. Batches 1–5 fixed Blender validation, author renderer intent, duration
preflight and recovery, measured voice/composition timing, and explicit fallback/QA
outcomes. Batch 6 added usage attribution, runtime-version diagnostics, a
policy-derived syntax guide, damaged-unit withholding, a capability preflight and one
evidence-token reduction. Batch 7 added reusable 3D assets adapted from 3DCodeFactory
(see [Reusable 3D assets](subsystems/Reusable_3D_Assets.md)). Still open: an
owner-run token comparison (Phase 5), the reviewed organic-mesh route (Phase 7 B),
and the owner's Chrome recovery and validation (Phases 7 E and 8).

Reference project: **Magnetic Control of Tubular Catalytic Microbots**,
`98617b10-5e23-422d-8998-b974a2096744`.

Audit baseline: 25 November 2026. The baseline describes the saved run inspected
in this conversation, rather than a live token counter.

## First implementation batch

- Corrected Blender property access, seeded random calls, explicit collection
  aliases, spline creation, literal-backed labels, and harmless local geometry
  names. Protected helpers and unsupported execution remain rejected.
- Added 23 generation-policy regression cases and extended the synthetic Blender
  render fixture to exercise the recovered patterns.
- Replayed the five original Blender sources through the revised static checker:
  s01, s02, s03, s04, and s08 pass without source changes. Static acceptance is not
  a render or visual-quality pass, and no saved scene was promoted automatically.
- Versioned the generator prompt as `generated-blender-v6-supported-syntax` and
  refreshed the services and Blender image. Working tree, API, and Blender image
  report the same adapter fingerprint.
- Unit verification passed: 1,810 Python tests, 234 Node tests, and 32 Vitest tests,
  with formatting, types, contracts, and bundles checked.
- All six synthetic Blender render cases passed across the verification runs:
  shaded and realistic still/final cases passed in the initial run; both preview
  cases passed after correcting a stale 15 fps test fixture to use current tier
  settings. Checks cover nonblank images and advancing animation frames. These
  renders use fixed synthetic code, not the paper's generated scene programs.
- Owner Chrome validation remains pending. Restart the host dispatcher to load
  the changed Python policy and prompt before a scoped scene-generation test.
- No model calls were made. Token savings and cinematic output quality have not
  been established by this batch.

## Second implementation batch — explicit renderer intent (26 November 2026)

- Added a normalized `requested_renderer` to the instruction report and compact
  planning context. Clear video-wide Blender/3D and Manim/2D requests are detected
  deterministically; negated, mixed, figure-local, and subject-only mentions do
  not impose a global renderer. Ambiguous wording remains director-owned.
- Detailed planning applies that treatment before the automatic mix, retaining
  verified-data chart and selected source-image routes. Cinematic/realistic 3D
  uses Cycles; an otherwise unqualified Blender video uses Workbench.
- Renderer, scene direction, and initial generation records stay aligned for
  short and long storyboards. Scoped cinematic 3D revisions also select Cycles.
  No additional model interpretation or generation attempt was added.
- Versioned the combined planner as `combined-plan-v26-author-treatment` and
  custom storyboard prompt as `custom-storyboard-v2-author-treatment`.
- Added fake-provider/deterministic regressions covering parsing, frozen-input
  scope, prompt clipping, protected routes, assembly, and generation metadata.
- This is a partial Phase 3 delivery. Duration conflict handling, capability
  preflight, explicit fallback status, and end-to-end preview acceptance remain
  pending. Existing drafts and the reference project's duration are unchanged.
- `make stack-up` rebuilt the services and restored a healthy local stack. The
  API reports both new prompt versions; working tree, API, and existing Blender
  image share adapter fingerprint `d91dd296e7644067be13aa50dc604632d9af3ebd629e29f9efe3dc8476823e89`.
- All five fake-provider planning-recovery integration cases passed after stack
  startup. Full `make verify` passed: 1,825 Python tests (282 skipped), 234 Node
  tests, 32 Vitest tests, lint/format, types, contracts, and production bundles.
  The restricted-sandbox run stalled in pytest and failed a Node runtime check;
  the complete rerun with local runtime access passed.
- No model calls or cinematic-quality/token-savings claims are made. Restart
  the host dispatcher before owner Chrome validation; the existing host process
  does not reload these Python changes automatically.

## Third implementation batch — duration preflight (26 November 2026)

- Saved structured duration now wins over prose without silently discarding a
  contradiction. Intake and planning detect clear total requests, including the
  reference's `160-second cinematic scientific video` wording. Scientific times,
  scene/shot timestamps, negated requests, and duration ranges are excluded from
  exact-total detection. Legacy intakes without a structured target can still
  derive one from a clear total request.
- A blocking conflict appears beside the Video prompt. The author can use the
  existing Edit preferences flow before storyboard creation, or revise and save
  the prompt to match the selected total. Neither choice rewrites the other input
  automatically, and a conflicting intake cannot freeze.
- Detailed planning checks contiguous scene duration within ±5% (minimum 2 s)
  and narration within 2.6 words/s before repair/style/code calls. Unusable timing
  stops with an actionable message; no automatic timing rewrite, speech speedup,
  content removal, or shortening loop was added. Basic plan timing advisories
  retain their existing behavior.
- Detailed generation and scoped regeneration also check the saved intake total
  and current narration intervals before model/artifact work. Historical drafts
  remain intact; the reference project's conflict is detected, not auto-resolved.
- Fake-provider tests cover conflict resolution, exact tolerance boundaries,
  narration fit, early call prevention, and unchanged scoped-recovery inputs.
  All 23 intake/planning-recovery integration cases passed, including refusal to
  freeze a conflict and successful freeze after the author saves matching prose.
- Measured voice length, transition/final-composition duration, and the editing
  workflow for resolving a historical frozen draft's target remain follow-up
  work. This batch does not establish final-video duration or visual quality.
- Verification passed: 1,853 Python tests (283 skipped), 234 Node tests, 32 Vitest
  tests, lint/format, types, contracts, and bundles. Python checks were rerun after
  fixing lint and database-JSON typing findings; all passed. All 23 integration
  cases also passed with the saved-target guard exercised against database rows.
- `make stack-up` rebuilt the API and UI; all stack services are healthy. The
  running API's deterministic check reports the 60/160-second conflict and 5%
  timing tolerance. Restart the host dispatcher before Chrome validation.
- No model calls were made; owner Chrome validation remains pending.

## Fourth implementation batch — frozen-draft recovery and measured timing

- Added owner-scoped Video duration controls on the storyboard. An explicit target
  and consistent video brief are recorded in immutable `video.duration_resolved`
  events. Frozen intake, original preferences, scene versions, narration, draft
  bytes, rejected sources, and usage history stay intact. Resolutions can select
  exact integer totals, including 160 s, within the supported 60–480 s range.
- Resolution requires current draft/revision and prior resolution identities.
  Competing choices, foreign owners, stale drafts, cancellation, and active render
  changes are rejected. A repeated identical save reuses its original receipt.
- Generation recovery, Render readiness, composition building, and final output
  retention use the effective target. Prompt and Preferences display the resolved
  choice while the underlying frozen inputs remain available as history.
- The panel distinguishes selected total, planned scene time, concatenated
  composition time, and measured narration end. Frame rounding and gaps removed
  between recording clips are accounted for; current transitions lie within clips.
  Missing narration remains unavailable. Speech that would be cut, an unmatched
  recording start, or a material duration difference blocks rendering. Verified
  matching speech supersedes word-rate estimates during scoped recovery.
- New natural voice jobs use `planned-holds-v1`: normal-speed speech preserves
  planned scene holds, extending only when speech plus its pause needs longer.
  The API and offline TTS harness derive the same layout. Historical unversioned
  jobs retain their original validation and new jobs have distinct cache keys.
  Voice retiming preserves the author's planned holds. Changing the target alone
  does not retime scenes. Actual overruns stay visible for author edits or an
  explicit change of total.
- Render snapshots/manifests retain the selected target, resolution identity, and
  composition time. Completed output is checked against the same timing tolerance
  before artifacts are retained. No database migration or model repair loop was added.
- Synthetic tests cover original/frozen history, owner isolation, stale/concurrent
  choices, render fencing, response replay, speech truncation, frame boundaries,
  recording gaps, natural voice overruns, planned holds, and legacy voice reports.
  Verification passed: 1,867 Python tests (288 skipped), 234 Node tests, 32 Vitest
  tests, lint/format, types, contracts, and production bundles. The motion fixture's
  missing-target mock and a test typing annotation were corrected; Python tests
  and type checks passed afterward. All 51 recovery/revision/planning integration
  checks and both synthetic composition checks passed. A subsequent 47-case
  duration/voice/intake run also passed after adding the versioned voice policy.
  These suites overlap; their counts are not a combined unique test count.
- `make stack-up` rebuilt the API/UI and all stack services are healthy. Rebuilt
  `menumotion-tts:local` using the existing models via
  `make tts-build KOKORO_MODELS=$MENUMOTION_DATA/models/kokoro`;
  the old default Data1 location was absent. No model files were downloaded and
  no narration was synthesized.
- Working tree and voice image share TTS script hash
  `cf22d187e7feded9e633b4a5d37483593edc3d78cce0279de2788478ab48d1a5`.
  The installed API preserves a 60 s planned hold for a synthetic 5 s speech
  measurement. Composition fingerprints match across working tree, API, and the
  existing compose image; no composition-runtime source changed.
- Restart the host dispatcher before testing. Owner Chrome acceptance remains
  pending; no agent selected the reference project's total or changed its draft.
- Final full `make verify` returned `ALL PASS` after runtime rollout.
- The reference project's total is still an author choice. No agent changed it,
  regenerated its scenes, or invoked a model. Owner Chrome validation is required
  before claiming that its narration and final video meet the chosen duration.

## Fifth implementation batch — explicit fallback and QA outcomes

- Added one derived scene outcome for requested treatment, generation adapter,
  selected visual/candidate, static validation, execution, and QA. Historical
  missing evidence stays unknown. A failed Detailed figure recreation no longer
  looks complete because an image or template is retained under it; preflight
  failures with zero code attempts also remain incomplete.
- Failed generation retains the available source/template or previous generated
  visual for recovery. New failed attempts invalidate any earlier alternative
  choice. Original assets, rejected code, generation records, versions, and draft
  history remain available; no saved project was regenerated or promoted.
- Scene cards, preview listings, playback, and Render readiness use the same
  selected outcome. Unaccepted fallbacks cannot expose old cached pictures or
  videos as requested output. Direct composition and render graph construction
  enforce the same gate. Basic fallback behavior is retained and labeled.
- Added an explicit Use available alternative / Use template alternative action.
  The optional `SceneSpec.alternative_choice` receipt binds the exact visual,
  direction, narration, sources, title, evidence label, overlays, and generation
  record. Changed content invalidates it. Selection checks the current draft,
  owner, actual adapter and owned inputs; it cannot approve invalid generated code
  or mismatched scientific facts. Only the generation-failure marker is cleared;
  unrelated scientific/integrity issues are retained.
- Existing presentation selection retains generation history. Figure proposals
  retain the original requested treatment and disclose an explicitly selected
  source-image alternative separately. Data charts and deliberately retained
  originals keep their evidence contracts. Detailed fallback no longer silently
  changes a recreation request into guided source imagery before author selection.
- Renderable candidates with QA findings remain `needs_review` and renderable.
  Missing QA is visible and advisory. Changed code cannot inherit its prior
  preview/QA identity; changed style or timing cannot inherit a previous QA pass.
  Static rejection, absent assets, and scientific integrity remain separate from
  advisory visual quality. No new judge call or automatic repair loop was added.
- Added compact guidance against labels stacked at one origin, with camera/frame
  margins and literal scientific units. Prompt versions are now
  `generated-manim-v6-label-layout` and `generated-blender-v7-label-layout`.
  This guidance is not a measured visual-quality improvement.
- Regenerated shared contracts. The receipt is omitted when unused, preserving
  existing scene hashes and historical documents. No database migration is needed;
  services and the compose image must be rebuilt for the extended scene contract.
- Full `make verify` passed: 1,885 Python tests (292 skipped), 236 Node tests,
  32 Vitest tests, lint/format, types, contracts, and production bundles. Focused
  checks also cover source edits with an unchanged code hash, changed QA context,
  preflight failures, receipt invalidation, and preservation of scientific issues.
- `make rebuild IMAGES=compose` rebuilt services and compose successfully; the
  stack is healthy. Both API and compose image recognize the new optional field,
  and composition fingerprints match. The installed API reports both new prompt
  versions. No new database migration was added.
- All 29 post-rebuild outcome/version/preview/revision/composition integration
  checks passed. These include real CPU compositions of fixed synthetic fixtures
  both with and without an author-selected alternative. They are not paper-scene
  quality evaluations and use no real providers.
- Restart the host dispatcher and existing CPU worker processes to load the new
  scene contract before owner Chrome testing. No real model calls were made, and
  the reference project's draft and selected assets were not changed by an agent.

## Sixth implementation batch — attribution, diagnostics and preflight (26 November 2026)

- **Usage attribution (Phase 6).** `GET /v1/projects/{id}/llm/usage` now also returns
  `attribution`: tokens by purpose (Blender/Manim generation, evidence, planning,
  visual QA, inventory, style… split by prompt version even when they share the
  `combined_plan` routing stage), the latest storyboard run (calls since the latest
  planning call), and each current scene's own tokens, code tokens and failed provider
  attempts. Links come only from the request IDs each scene's generation record
  already holds; requests shared by several scenes (style, shared inventory) are
  counted once as shared work, and calls no current scene references stay unlinked.
  Tokens per usable generated scene show as unavailable when there is none. No
  migration and no new stored data.
- Read-only replay against the reference project reproduces the baseline exactly:
  Blender generation 269,643 tokens in 6 attempts, all on scenes without a usable
  candidate, including the 42,274-token failed provider attempt (s04); evidence
  190,986 tokens in 13 batches; Manim 122,719, of which 61,733 went to the three
  Manim scenes without usable output. Two usable generated scenes (s06, s07); 15,625
  shared scene tokens; 297,438 project-level tokens (evidence, planning, brief).
- The Token usage panel shows the purpose table, the latest-run breakdown, the code
  generation summary and a per-scene table.
- **Runtime diagnostics (Phase 1).** `GET /v1/runtime/versions` reports the API's
  loaded prompt versions, Blender/Manim adapter fingerprints, composition fingerprint
  and voice timing policy. The usage response adds `prompt_drift`: purposes whose calls
  made after this API process started carry a different prompt version than the API
  has loaded — the sign of a host dispatcher running older code. The panel shows it
  as an alert. Planning is excluded because Basic and Detailed use different planner
  prompts.
- **Syntax guide (Phase 2).** The Blender prompt's lists of data collections,
  primitives, shader nodes, random calls, spline types and keyframe paths are now
  built from the checker's own sets, with one short working example. A test runs the
  example through `check_blender_code` and checks every listed name against the
  policy. Batch 5 had inserted its label sentences mid-sentence in the seeded-random
  rule; the rule is whole again. Prompt version `generated-blender-v8-policy-guide`.
  The example has passed static checks only; it has not been rendered in the sandbox.
- **Damaged units (Phase 2).** Cited statements containing control characters or
  U+FFFD (the reference's `80 mm \x01 s \ufffd1`) are withheld from the facts that
  labels may quote. Nothing guesses the intended unit or value; narration wording stays
  available. The generator is told how many statements were withheld. Scenes generated
  before this change still match their stored facts (`facts_match` accepts both sets),
  so s06/s07 keep their previews.
- **Capability preflight (Phase 3).** Before Blender code generation, the scene's
  direction and author request are scanned for effects the checker cannot accept:
  continuous mesh deformation, fluid/particle/physics simulation, animated
  colour/transparency, and modifier cutaways. Matches go to the generator as
  `capability_limits` with a supported approximation, and the scene gets an `info`
  issue (`renderer_capability_limit`) that never blocks Render. Scenes without a
  match send unchanged context.
- **Evidence tokens (Phase 5).** Each evidence batch used to send its span schema three
  times: as OUTPUT_SCHEMA_JSON, as the CLI `--json-schema`, and again as
  `selection_schema` inside the context. The context copy is gone; the local Ollama
  route rebuilds the identical schema from the page's span IDs. The schema costs about
  56 bytes per span (≈1.4k tokens for a 100-span batch by the bytes/4 rule). This is an
  estimate, not a measured saving. Versions are now `evidence-published-v3-single-schema`
  and `evidence-local-semantic-v4-single-schema`. Because the payload changed, a paper read
  before this change is read once more when its storyboard is next created.
- Tests: `tests/test_usage_attribution.py` (purposes, shared/unlinked counting,
  baseline shape, unavailable per-scene cost, drift, runtime report), and new cases in
  `test_generated_video.py` (guide/policy alignment, damaged facts and history
  compatibility, capability preflight) and the evidence span tests. All fake-provider;
  no model calls were made.
- Verification: full `make verify` returned `ALL PASS` (1,902 Python tests, 292
  skipped; 236 Node; 32 Vitest; lint, types, contracts, bundles). `make integration`:
  244 passed, 1 failed. The failure was a batch-4 regression in
  `test_figure_lifecycle_integration.py`: its two silent 2 s scenes met the intake's
  default 120 s target, so the render duration gate refused approval. The fixture now
  drops that default because the test covers figure choices, not duration. The test
  passes.
- `make stack-up` rebuilt the API/UI; all services are healthy. The running API serves
  `/v1/runtime/versions` with `generated-blender-v8-policy-guide`, and its usage
  response reproduces the baseline attribution with no prompt drift. No adapter or
  composition source changed, so no sandbox image rebuild was needed.
- Not done in this batch: Phase 7 (3DCodeFactory asset path) has not started. Phase 5's
  owner-run token comparison and Phase 8's Chrome recovery are still open.

## Seventh implementation batch — reusable 3D assets (26 November 2026)

- **Contracts.** New strict models: `AssetSpec`, `GeometryRequirement`,
  `GeometryReport`, `GeometryMeasurement`, `AssetRecord`, `AssetInstance`,
  `AssetBuildSpec` and `Atom`, with generated TypeScript bindings.
  `CodeScene.assets` and `StoryboardSpec.assets` are optional and left out when empty,
  so existing scene and document hashes are unchanged. No migration is needed.
- **Builder sandbox.** A new `blender_asset` adapter (template `asset_build@1`) runs
  in `menumotion-blender:local`. It runs checked `build_asset(bpy)` code or converts atom
  coordinates, keeps only the declared part meshes and exports a GLB. It then resets
  Blender and re-imports that GLB, so all measurements describe the file itself:
  parts, materials, length, outer/inner diameter, wall thickness, and the bore checked
  by ray casts. It also renders four camera-only inspection views. The report is
  bound to the GLB's SHA-256. There is no judge call; the four views stay within the
  existing review-frame budget.
- **Checker.** `check_blender_source` is now the shared core. `check_asset_code` uses
  it for builders: no camera requirement, no on-screen text. Scene code may call
  `asset("id")` only with a literal ID of an asset attached to that scene, and `asset`
  cannot be rebound.
- **Trusted loading.** Generated scenes still cannot read files. A scene's
  `spec.inputs` must equal its declared asset GLBs exactly. The sandbox rejects
  undeclared, missing, symlinked, oversized or digest-mismatched files, and the
  harness re-checks digests and declared parts before importing each GLB into a
  hidden library. `asset(id)` returns an empty root whose children share that
  library's meshes. Production render tickets accept only private, project-owned
  `asset-build-v1` GLBs.
- **Host orchestration** (`planner/assets.py`). An object named in two or more Blender
  scene directions gets one specification call (`asset-spec-v1`) and one builder call
  (`asset-build-v1`), both through the gateway. `ground()` keeps a value as sourced
  only if its number appears in cited evidence belonging to those scenes; otherwise
  it becomes illustrative and the gap is recorded in `missing`. Identity is the spec
  plus the builder version, so camera, narration or code edits never rebuild the
  mesh, and scoped regeneration reuses the record and the cached calls. A failed
  spec, code check, build, measurement or triangle limit (1,000,000) is recorded with
  its reason and retained source. Its scenes then generate exactly as before.
  `routing.json` `reusable_assets` (default on) is not part of cache identity.
- **Molecular route (C).** `planner/structures.py` converts PDB/XYZ coordinates
  (Å → nm) and only the bonds PDB `CONECT` records state. No model call is involved.
  No intake route supplies structure files yet.
- **Attribution and UI.** Usage attribution gains `asset_spec`/`asset_build` purposes
  and an `assets` table: tokens counted once per asset, build attempts, scientific
  status and the scenes reusing it. Asset request IDs are never copied into scene
  records. The storyboard production area shows a "Reusable 3D assets" panel with
  status, sourced or illustrative values, every measurement, the four inspection
  views and the scenes using each asset. The Token usage panel lists the asset rows.
- **Tests.** `tests/test_reusable_assets.py` has 16 fake-provider cases: subjects,
  grounding, identity, checker rules, input equality, build-once reuse across two
  scenes, scoped regeneration without a rebuild, failure recording, the triangle
  limit, the routing switch, XYZ, and attribution counting shared work once.
  `tests/test_reusable_assets_integration.py` has 4 gVisor sandbox cases: a hollow tube
  built and measured, then reused by two shots with different cameras with the
  staged file unchanged; a solid tube failing its bore check (inner diameter and wall
  `insufficient_evidence`); a tampered GLB refused; and water converted from PDB.
- **Verification.** `make verify`: `ALL PASS` (1,917 Python tests, 296 skipped; 236
  Node; 32 Vitest; lint, types, contracts, bundles). `make rebuild IMAGES="blender"`
  rebuilt services and the Blender image. The working tree, services image and
  Blender image share fingerprints `blender-asset…87f8a006752b` and
  `blender-code…b04f3b131e39`. All 10 Blender sandbox integration cases passed: 4
  asset cases and 6 existing generated-Blender cases.
- `make integration`: 241 passed and 4 failed on the first run. The 4 failures were
  Manim sandbox cases rejected by a stale `menumotion-manim:local`: the new optional
  `CodeScene.assets` field changes the schema in the Manim code adapter's fingerprint.
  After `make rebuild IMAGES="manim matplotlib"`, the working tree and image share
  `manim-code…9c94030f7a30`, the composition fingerprint is unchanged (`…743b4c9271a8`),
  and the Manim and matplotlib suites passed (57 cases). The stack is healthy.
  **Any adapter-schema change needs Blender, Manim and matplotlib images rebuilt.**
- **Scope declared, not built.** Organic/reviewed-mesh import (B) has no upload or
  provenance route. Deformation, rigs, shape keys and cutaway asset variants are
  unsupported; instances animate the root transform only. There is no artifact
  garbage collection, so referenced assets are never deleted while in use. No model
  calls were made. Asset quality on real papers and any token saving from reuse are
  untested until the owner's Chrome run (E).

## Follow-up fixes after the owner's first runs (26 November 2026)

- **Failed early reading had no way out.** A failed reading was never retried before
  Storyboard, so Smart Prompt kept saying "not ready yet". The Check page now shows the
  failure with a **Retry reading** button (`POST …/intake/paper-reading/retry`). It works
  only before the storyboard, for the owner, at most three times. Each retry uses a
  fresh gateway request key; without it the gateway returned the stored failure without
  asking the provider. Batches that already succeeded are reused from the response cache.
- **The narration-pace preflight discarded whole plans.** One scene at 19 words in 7 s
  (2.71 words/s against 2.6) threw away a finished plan, and because the plan response
  is cached, every retry failed the same way. `timing.rebalance` now gives a slightly
  fast scene the time it needs: first from the total's tolerance, then from scenes with
  spare time (each keeps at least 2 s and its own speech time). Words are never changed
  and speech is never sped up. Only an overrun that can't be covered still stops, and
  its message now names a fix that works before a storyboard exists (a longer duration,
  or less narration). This replaces batch 3's "no automatic timing rewrite" for this
  narrow case.
- **Owner run on project `0ee68734…`: 5 of 8 scenes failed static checks** (one attempt
  each). Three were checker gaps:
  - s1 used `math.acos`, so inverse trigonometry is now allowed (Blender `asin`/`acos`/
    `atan`/`atan2`; numpy `arcsin`/`arccos`/`arctan`/`arctan2` for Manim);
  - s4 had a local list named `cycles`, so render-setting words are now refused only as
    attributes (`scene.cycles` is still rejected);
  - s6b used `Rotate` and `DashedVMobject`, which are now allowed.

  Replaying the stored sources through the revised checkers, without executing them:
  s1, s4 and s6b pass. s5 and s7 still fail the locked-text rule (invented headings and
  axis numbers), which is a genuine violation and needs regeneration. The same run built
  no reusable asset: subjects were matched on whole object descriptions, and the planner
  describes the microtube differently in every scene. They are now matched on the
  description's head noun, ignoring overlays, media and plain primitives. On that plan
  this finds one subject, `microtube`, shared by five Blender scenes. Blender, Manim and
  matplotlib images were rebuilt with matching fingerprints (`blender-code…9b2c376c7eef`,
  `manim-code…c6cc2c288769`); 14 sandbox cases pass.
- **Scene regeneration was refused before any model call.** The batch stayed at
  "Preparing the requested changes" forever. Cause: `check_saved_timing` also checked
  the *measured* voice composition (65.27 s against 60 s ±3 s). Regenerating an
  animation cannot change that, and Render already enforces it (`require_duration`, the
  Video duration panel). Regeneration now checks only the prompt/total conflict and
  planned timing. The stuck batch's stored preparation hash no longer matched the
  updated code either, so a pending batch with no proposals now adopts the current
  configuration instead of failing. The optional asset step is non-fatal: a gateway
  error there leaves scenes generating without assets. A no-model reproduction in the
  API container confirms regeneration now reaches the model call for s1 and s5.
- **s5 kept failing after regeneration.** The model returned identical code, rejected
  for two reasons. (1) A false positive: `axis_config={"color": FG, ...}` was refused
  because a named colour is not a Python literal. Axis configs may now be plain dicts
  of string keys with literal or named-constant values. Automatic numbers are still
  refused wherever `include_numbers`/`numbers_to_include` appear (6 regression cases).
  (2) A genuine violation: the tick label "25 wt %". s5's cited statements contain the
  damaged unit text, so 15, 5.5 and 275 are withheld from labels; the scene must be
  regenerated without axis numbers. Blender, Manim and matplotlib images were rebuilt
  (`manim-code…e3d326cc85ac`).
- **s5's next regeneration fixed the axis but was still refused**, on two more false
  positives. Labels read from `zip([1, 15, 25], ["1", "fifteen percent", "25 wt %"])`
  were unprovable, and "1-25 wt %" in the facts was tokenised as 1 and -25, so "25"
  looked unsourced. Literal `zip` columns now resolve (each argument must be exactly one
  literal list), and a dash between digits is read as a range in both policies; a real
  negative number must still match. The stored s5 source now passes unchanged. Images
  rebuilt (`blender-code…3afc095922a6`, `manim-code…a056a2437adc`); 10 sandbox cases
  pass. 30 GB of dangling images and build cache were pruned (89 GB free).
- **Realistic Blender scenes failed at Render.** s1 and s4 (`render_style:
  realistic`, Cycles) failed every 32-frame preview chunk as "CPU render failed";
  the three Workbench scenes passed. Two causes. (1) The sandbox's `--ulimit cpu`
  equalled the wall-clock limit, but RLIMIT_CPU counts both cores, so a two-thread
  Blender run was killed with an empty error after about 90 s of wall time. It is now
  the wall-clock limit × `SANDBOX_CPUS` (2); the runner's wall-clock limit still bounds
  every job. (2) Cycles at 640×360 costs about 3–4 s per frame, so a 32-frame chunk
  took about 130 s with three workers, against Blender's 140 s limit. Realistic
  preview chunks are now 8 frames (`REALISTIC_PREVIEW_FRAMES`); final stays 1 frame
  and Workbench is unchanged. The owner's failed chunks were replayed in the sandbox:
  all three fail under the old limit and pass under the new one. Images rebuilt
  (`blender-code…bb2b3420d`); 10 Blender sandbox cases pass.
- **Retry could not recover a scene after a renderer rebuild.** A run's plan is
  immutable (`production_snapshots`), so Retry re-queued jobs stamped with the old
  adapter version, which the rebuilt sandbox refuses ("Adapter rejected the render
  specification"). Retry now detects the version change and tells the owner to discard
  the render and click Render again. Covered in the figure lifecycle integration test.
- **A failed change batch now explains itself.** When preparation fails, the batch's
  live progress becomes "Could not prepare these changes: <reason>…". Conflict messages
  are shown as written; anything else is generic. The dispatcher still does not retry
  a failed batch automatically.
- Tests: an evidence integration test reproduces the owner's traceback with a fake
  provider, then checks retry, re-read and the cap. Three timing tests cover the exact
  failure, donor scenes and impossible plans. `make verify` passes; 46 planning, intake
  and duration integration cases pass.

## Outcome

Produce the cinematic, detailed Blender 3D animation requested in the author's
instructions, with a consistent duration and visible generation failures. Reduce
tokens spent on rejected code and repeated context while preserving scientific
evidence, visual quality, and execution isolation.

The implementation should honor explicit cinematic 3D direction. Automatic mixed
renderer selection remains appropriate when the author has not requested a
specific treatment. Charts and source-image shots retain their evidence contracts;
their use must be explained within the requested visual treatment.

This follows [Detailed Mode Redesign Plan](Detailed_Mode_Redesign_Plan.md).
That plan's completed work is not evidence that the present Blender failures are
fixed. This proposal changes automatic renderer mixing and fallback behavior where
they conflict with the author's explicit direction. It retains the existing
one-attempt policy and advisory visual QA policy.

## 3DCodeFactory source reference and adoption map

Local source checkout supplied by the owner:
`$MENUMOTION_DATA/3DCodeFactory`.
Inspected revision: `a4e50136f4b971c00cac5fb7fbe1d481fe0d1f07`;
the checkout was clean when inspected on 25 November 2026.

The available implementation contains workflow orchestration, prompt templates,
example task/rubric packages, and report validation. Geometry inspection is
specified in prompts and executed through an agent/runtime adapter. It does not
supply a ready-made microbot builder or a standalone deterministic Blender mesh
measurement library. Any required trusted measurement routines must therefore be
implemented or adapted inside MenuMotion's sandbox.

### Concrete adoption map

| Local source | Useful mechanism | MenuMotion adaptation | Related phase |
| --- | --- | --- | --- |
| `assets/prompts/P08-A.txt` and `workflow.py:Workflow.sample` | Editable Blender construction and retained artifact/trajectory receipts | Add a bounded reusable asset builder behind MenuMotion's dispatcher, gateway, and artifact store. Build shared geometry separately from shot animation. | 7 |
| `assets/prompts/P09.txt` | Reference-aligned, overall, local-detail, and task-specific inspection views; camera-only inspection of an immutable artifact | Add a bounded inspection capture path separate from the saved production camera. Start with views that expose tube openings and wall geometry. Preserve the original artifact and candidate hash. | 4 |
| `assets/prompts/P10.txt` | Visual criteria with named evidence, explicit missing-view states, and separate material/lighting evaluation | Extend existing QA with a compact paper-grounded rubric. Distinguish a missing component from a component that the sampled views cannot reveal. | 4 |
| `assets/prompts/P11.txt` | Measure live scene state rather than trusting code comments or names; test actual motion | Implement trusted checks for supported object counts, bounds, material assignments, and animation changes. Check only source-supported requirements; do not let a model invent dimensions or interpretive physics. | 3 and 4 |
| `src/code3dfactory/validation.py` | Verify rubric IDs, finite scores, applicable dimensions, and evidence presence | Reuse the contract-validation approach in strict MenuMotion models. A report with missing evidence remains incomplete. Keep visual QA advisory and scientific integrity checks distinct. | 4 and 6 |
| `src/code3dfactory/storage.py` | Input fingerprints, output hashes, and recovery of retained completed responses without provider replay | Compare with the existing gateway/cache before adding code. Cover any demonstrated recovery gap with a focused regression; avoid a second workflow or ledger. | 5 and 6 |
| `assets/fewshots/*/case.json` | Examples of requirements paired with measurable scoring anchors | Use their structure to write synthetic microbot fixtures and source-grounded scene criteria. The architecture/printing examples do not supply scientific facts about microbots. | 1 and 4 |

The referenced files are available in the pinned
[upstream checkout](https://github.com/3DCodeFactory/3DCodeFactory/tree/a4e50136f4b971c00cac5fb7fbe1d481fe0d1f07).
Record provenance and attribution for any copied or adapted source. These entries
are an implementation map, not completed integrations.

### Integration boundaries and token controls

- [x] Fit inspection and rubric reporting into existing render jobs, scene
  versions, QA, and token tracking. Keep the current provider routing and bounded
  code-generation policy.
- [x] Start with deterministic inspection and compact criteria. The initial QA
  experiment should reuse or reallocate the existing four-frame review budget;
  measure coverage before adding more views, image tokens, or judge calls.
- [x] Keep any additional diagnostic capture scoped to the affected candidate.
  Inspection cameras must not overwrite the production camera, lighting, assets,
  animation, or selected candidate.
- [x] Test occluded geometry, a missing wall/opening, incorrect bounds, unmoving
  geometry, missing evidence, and an unchanged original artifact with synthetic
  fixtures and fake providers before an owner Chrome experiment.
- [ ] Compare usable output, geometry coverage, visual findings, render time, and
  total input/output tokens against the baseline. Do not adopt extra agent turns,
  repeated rollouts, reference-image synthesis, or training-data admission scoring
  merely because they are defaults in the upstream research workflow.

First useful experiment: one existing Blender microbot scene, inspected with a
small source-grounded rubric and bounded views. This follows the renderer-intent
and duration fixes; it does not replace them. Real model evaluation remains an
owner-run Chrome check under [AGENTS.md](../AGENTS.md).

## 1. Measured baseline and confirmed problems

### Visual output

- Preferences selected Detailed production, with a 60-second duration.
- Written video instructions requested a 160-second cinematic scientific video,
  realistic materials, detailed 3D geometry, cutaways, and evolving mechanisms.
- Nine scenes were saved: five requested Blender and four requested Manim.
- All five Blender scenes failed static validation before rendering. Their records
  include rejected `bpy.context.object`, `camera.type` or `camera_data.type`, seeded
  random calls, collection creation, label construction, and protected-name binding.
- Three failed Blender scenes retained Manim fallback visuals; two had no
  renderable visual. Successful Blender output from this run: zero scenes.
- Two Manim scenes also failed static validation. The other two generated scenes
  rendered but received QA findings about overlapping text and corrupted units.
- Saved scene narration intervals totalled 94.8 seconds. This differs from both
  the selected duration and the duration in the written instructions. It does not
  establish the length of an approved final video.

The Blender checker applies builtin name bans to attribute names as well as
identifiers. This rejects ordinary Blender attributes named `object` and `type`.
Other reported failures require separate investigation; removing these false
positives does not establish that every rejected program is valid.

### Token use

| Work | Provider attempts | Input and output tokens | Share |
| --- | ---: | ---: | ---: |
| Blender code generation | 6 | 269,643 | 37.4% |
| Paper evidence extraction | 13 | 190,986 | 26.5% |
| Manim code generation | 4 | 122,719 | 17.0% |
| Instructions, planning, topics, QA, inventory, figure analysis, and style | 8 | 137,327 | 19.1% |
| Total | 31 | 720,675 | 100% |

Input was 660,613 tokens and output was 60,062. The input total already includes
179,712 cached input tokens. Noncached input was 480,901 tokens. These categories
describe provider-reported usage, not subscription billing or a monetary charge.

One provider attempt failed with `invalid_output`, consuming 42,274 tokens. That
attempt is included in the Blender total. The run had one gateway retry, not a
large automatic scene-repair loop. Code generation itself was limited to one
candidate per scene.

The six-page paper was processed in 13 extraction batches. These were small
extraction requests, not 13 established full-paper rereads. Repeated rules,
schemas, session context, and per-scene generation contribute input overhead.
Exact savings from changing those inputs remain to be measured.

Baseline sources: project intake, draft, and usage APIs; stored rejected source
artifacts; `planner/renderers.py`, `planner/generated_video.py`,
`adapters/blender_code_policy.py`, and `evidence/local.py`.

## 2. Implementation order

| Phase | Work | Exit condition |
| --- | --- | --- |
| 1 | Reproduce failures and verify runtime versions | Offline fixtures reproduce the saved failures; loaded runtimes are identifiable. |
| 2 | Align validators and generation guidance | Supported Blender syntax passes without loosening execution restrictions. |
| 3 | Preserve author intent and resolve duration | Treatment and duration survive every planning and generation boundary. |
| 4 | Make fallbacks and visual quality explicit | Failed cinematic scenes cannot appear as successful cinematic output. |
| 5 | Reduce repeated token overhead | Measured reductions preserve extraction quality and useful output. |
| 6 | Improve usage attribution | Tokens can be traced to a run, purpose, scene, and outcome. |
| 7 | Integrate 3DCodeFactory mesh and asset construction | One validated mechanical asset is reused across shots, with separate geometry evidence and build-token attribution. |
| 8 | Recover the project and validate in Chrome | Owner verifies one affected scene first, then the remaining scoped work. |

Do not regenerate the entire project to diagnose these problems. Fixes and offline
checks precede owner-run model calls.

## 3. Phase 1: Reproduce failures and verify runtime versions

- [x] Preserve the existing draft, rejected code, evidence pack, call records,
  previews, and QA findings as the comparison baseline.
- [x] Build redacted or synthetic regression fixtures from each distinct failure:
  Blender attribute access, seeded randomness, collection creation, label values,
  protected-name binding, Manim labels, overlapping text, and corrupted units.
  (Overlapping text has prompt guidance and sampled-frame QA only; no static check
  can detect it.)
- [x] Replay stored generated source through static checks without executing it or
  requesting replacement code. Separate false positives from genuine violations.
- [x] Check whether the host dispatcher, API, and render images are using the same
  relevant policy and prompt versions. Runtime drift is a risk to check, not an
  established explanation for this run.
- [x] Make prompt, policy, and adapter versions identifiable in diagnostics so
  restarting an old host process cannot silently invalidate a comparison.

Acceptance: each observed failure has a reproducible local case and an identified
cause. Existing historical results remain unchanged.

## 4. Phase 2: Align validators and generation guidance

### Blender attribute and call validation

- [x] Separate forbidden builtin identifiers and calls from Blender attribute
  access. Permit specifically supported access such as `bpy.context.object` and
  camera projection properties without allowing builtin `object()` or `type()`.
- [x] Continue rejecting introspection, dunder access, dynamic attribute access,
  imports, file/network operations, and changes to harness-owned render settings.
- [x] Resolve the seeded-random mismatch: either support narrowly checked calls
  on the injected seeded module or require deterministic alternatives. Do not
  allow arbitrary methods merely because their final attribute name matches.
- [x] Support explicit safe collection creation and statically known aliases
  where needed. Unknown receivers and indirect calls remain rejected.
- [x] Diagnose protected-name rebinding precisely. Allow harmless local names only
  when they cannot replace injected modules, drawing functions, or protected APIs.

### Scientific labels and generator guidance

- [x] Reuse proven static literal resolution for constants, fixed collections, and
  bounded loops where practical across Manim and Blender.
- [x] Validate every possible displayed string and complete numeric token against
  supported facts. Unknown computed labels remain rejected.
- [x] Correct verified unit encoding before locking scientific labels. Never
  guess a missing unit, exponent, or measurement from damaged PDF text.
  (Damaged statements are withheld from labels; no automatic correction.)
- [x] Generate a compact syntax guide and working examples from the supported
  contract. Align the guide, `allowed_calls`, checker, and render harness.
- [x] Version changed prompts and relevant cache identities. Keep useful old
  evidence and unaffected assets reusable.

Primary areas: `services/agent/src/menumotion_agent/adapters/blender_code_policy.py`,
`code_policy.py`, `services/api/src/menumotion_api/planner/generated_video.py`, and
the generated Blender and video tests.

Acceptance: supported primitive creation, object retrieval, camera setup, seeded
placement, material creation, transform animation, and literal-backed labels pass
local checks and synthetic sandbox renders. Unsafe equivalents still fail. A
remaining rejection reports its exact unsupported construct.

Keep one code candidate per scene. A scoped manual retry receives the previous
source and actionable findings; this phase does not add automatic repair loops.

## 5. Phase 3: Preserve author intent and resolve duration

### Visual treatment

- [ ] Carry one normalized visual direction from saved preferences and author
  instructions through planning, assembly, generation, revisions, and previews.
  Reuse existing contract fields where possible; extend contracts only as needed.
- [x] Honor explicit cinematic, realistic Blender direction before applying the
  default mixed-renderer policy. Use Cycles for requested realistic lighting and
  materials; use Workbench when a clean technical treatment is intended.
- [ ] Preserve scientifically necessary data charts and explicitly selected
  original figures. Explain their role within the cinematic composition rather
  than silently substituting a different treatment.
- [ ] Keep source-backed geometry distinct from illustrative geometry. A 2D source
  diagram does not by itself prove a 3D shape, depth, trajectory, or mechanism.
- [x] Identify capability gaps in requested deformation, bubble behavior, cutaways,
  materials, and camera motion before spending tokens on an unsupported scene.
  Add narrowly scoped supported operations and examples where feasible; otherwise
  expose the limitation and retain the author's intended treatment for recovery.
- [ ] Preserve direction during scoped regeneration. Do not add a second scene
  plan or another model interpretation merely to pass the same intent downstream.

Primary areas: `planner/renderers.py`, `prompt.py`, `custom_plan.py`,
`contracts.py`, `service.py`, `generated_video.py`, and the preference/intake models.

Acceptance: an explicit cinematic Blender request cannot be replaced by a default
renderer quota. Basic projects and automatic mixed Detailed projects retain their
existing behavior. This does not promise that every cinematic effect is currently
supported by the bounded generator.

### Duration

- [x] Use one explicit structured duration as the execution target. Detect clear
  conflicting duration requests in author instructions before model work begins;
  do not mistake scientific measurements or per-scene timestamps for a total.
- [x] Show the conflict beside the relevant input. Let the author select the total
  and save consistent instructions; do not silently choose 60 or 160 seconds for
  this project.
- [x] Validate total scene duration and narration fit before Detailed code generation.
  Make a material unresolved conflict actionable rather than merely advisory.
- [x] Define and test the permitted timing tolerance. Account for transitions,
  voice timing, and final composition, and show any later overrun explicitly.
- [x] Do not repair timing by silently dropping scientific content, excessively
  speeding narration, or launching an unbounded model-shortening loop.

Primary areas: intake correction logic, `planner/instructions.py`, `rules.py`,
`assemble.py`, `video_duration.py`, `voice_timeline.py`, `ai_voice.py`, `compose.py`,
narration timing, and the Prompt/storyboard pages.

Acceptance: selected duration, normalized planning target, scene timeline, and
final composition agree within the defined tolerance. The present 60/160/94.8-second
conflict has an explicit author resolution before regeneration.

## 6. Phase 4: Make fallback and QA outcomes explicit

- [x] Separate the requested treatment, generated adapter, selected visual asset,
  static-validation result, and QA result in scene state.
- [x] Retain existing usable source-image or template assets, but identify them as
  fallbacks. A failed Blender recreation must not count as completed Blender output
  because a Manim or source-image asset remains underneath.
- [x] For an explicit cinematic request, keep the scene visibly pending or failed
  until a matching candidate is available or the author deliberately selects an
  available alternative. Do not replace existing selected assets destructively.
- [x] Apply the same status and selected candidate to scene cards, thumbnails,
  playback, regeneration, and Render readiness.
- [x] Keep visual QA findings advisory and visible, consistent with the existing
  owner decision. A renderable candidate marked `needs_review` is not a QA pass.
  Invalid code, missing assets, and unsupported scientific claims remain distinct
  execution or integrity failures.
- [x] Add deterministic guidance or layout checks for known text overlap patterns.
  Preserve sampled-frame QA because static checks alone cannot establish quality.

Primary areas: `planner/generated_video.py`, `production.py`, `figure_workflow.py`,
scene status components, `scene-previews.ts`, and `ScenePreview.tsx`.

Acceptance: the author can tell which scenes meet the request, which use an
alternative, which need visual review, and which cannot render. Cards and playback
show the same selected candidate. No extra approval flow is required for normal
successful scenes.

## 7. Phase 5: Reduce repeated token overhead

Prioritize successful useful output before lowering token counts. A cheaper failed
run does not satisfy the quality requirement.

- [x] Run deterministic capability, duration, evidence, and contract checks before
  scene-generation calls. Do not call a model to detect issues already known locally.
- [ ] Measure extraction context and schema overhead. Compare the existing small
  batches with larger bounded batches or page-level groups on fixed fake-provider
  fixtures. Preserve source-span coverage, citations, numeric claims, and limits.
- [ ] Reuse compatible early paper reading and evidence results when their actual
  scientific inputs are unchanged. Cache identities must include source/parser,
  prompt/schema, model configuration, selected media, and other relevant inputs.
  Preference edits must not reuse incompatible results.
- [ ] Keep scene generation context scoped to its direction, narration, relevant
  facts, figure inventory, and supported syntax. Reuse the existing compact style
  context rather than reintroducing the whole paper or full instruction document.
- [ ] Review repeated skill/session overhead. Supply compact applicable guidance
  and a small working example; retain access to needed references. Do not disable
  useful guidance or lower model quality without an owner-run comparison.
- [x] Preserve valid stable prefixes where supported. Track provider prompt-cache
  reads separately from application response-cache hits.
- [ ] Regenerate only changed or rejected scenes. Reuse unaffected evidence,
  inventory, style, narration, and successful scene versions when compatible.
- [x] Retain bounded provider retries and distinguish them from manual scene
  regeneration. Do not raise attempt counts to conceal deterministic failures.

Primary areas: `evidence/local.py`, `evidence/loopback.py`, `llm/skills.py`,
`llm/gateway.py`, `planner/generated_video.py`, and dispatcher reuse logic.

Acceptance: a fixed benchmark reports fewer repeated inputs and lower tokens per
usable scene while retaining evidence coverage and the requested treatment. A
30% reduction is an initial evaluation target, not a measured saving or a hard
spending cap. Compare equivalent work; recovering only a subset of scenes is not
evidence of a 30% full-workflow saving.

## 8. Phase 6: Improve usage attribution

- [x] Keep project lifetime totals and add a run-scoped breakdown so historical
  attempts cannot be mistaken for the cost of the latest video.
- [x] Associate calls with logical purpose, scene where applicable, prompt version,
  provider/model, attempt, and resulting candidate. Preserve shared calls without
  counting their tokens once for every scene that references them.
- [x] Separate evidence extraction, planning, Blender generation, Manim generation,
  visual QA, and revisions even when they share the `combined_plan` routing stage.
- [x] Distinguish provider failure from successful model output later rejected by
  static validation or QA. A gateway success is not a useful visual result.
- [x] Show tokens spent on rejected candidates, successful generation counts, and
  tokens per usable generated scene. Show an unavailable value when no such scene
  exists rather than dividing by zero or reporting zero cost.
- [x] Retain exact cached/noncached/output categories, running attempts, unknown
  usage, and synthetic-call separation. Unknown counts remain unknown.
- [x] Use bounded metadata rather than storing full prompts or private content
  just for accounting. Keep historical records readable when new attribution is
  unavailable; do not fabricate old run or scene links.

Primary areas: `llm/api.py`, gateway/request metadata, generation records, and
`workspace/components/TokenUsage.tsx`. Any database migration must update strict
models and follow the repository's migration verification requirements.

Acceptance: the interface can explain this baseline's 269,643 tokens for rejected
Blender generation, its 42,274-token failed provider attempt, and its 13 evidence
batches without double counting either calls or cache reads.

## 9. Phase 7: Integrate 3DCodeFactory mesh and asset construction

Status: implemented except increment B and the owner check E (seventh batch). The
earlier reference map identifies useful upstream components;
this phase adds an operational mesh-construction path to MenuMotion. It requires new
asset contracts and renderer support, not just longer generation prompts.

### Asset selection by scientific subject

| Subject | Preferred geometry source | Role of the adapted 3DCodeFactory builder |
| --- | --- | --- |
| Machines, instruments, and microbots | Supplied CAD or source-supported dimensions and construction details | Build procedural parts and assemblies when suitable source assets are unavailable; inspect dimensions, component relationships, and required openings. |
| Mosquitoes and other organisms | Reviewed anatomical meshes, scans, segmentation, or sufficiently detailed references | Assemble or refine illustrative geometry and presentation. Do not infer species-specific internal anatomy from a single image. |
| Schematic DNA | Explicitly defined schematic conventions | Build a procedural helix with declared illustrative dimensions and representation. |
| Specific DNA, proteins, and molecular structures | Paper-linked coordinate/structure files with provenance | Use trusted converters to create geometry from coordinates. The LLM may direct representation and presentation; it must not invent atomic positions, connectivity, or an experimental conformation. |

A complex appearance alone does not establish scientific fidelity. An asset must
record whether it is source-derived, computed, or illustrative, together with its
actual source and any known missing information. If required source data are
unavailable, retain that limitation rather than presenting guessed geometry as a
reconstruction.

### Construction and reuse workflow

1. Resolve the scientific subject, source references, required components, units,
   intended animation, and reuse across shots into a compact asset specification.
2. Prefer a compatible existing asset or source-data conversion. Invoke procedural
   construction only where it is needed and supported.
3. Build the candidate in a dedicated bounded sandbox stage. Store the original
   code, model-call IDs, source hashes, and native output as private artifacts.
4. Inspect geometry and capture bounded review views without modifying the
   submitted candidate. Record actual measurements and incomplete evidence.
5. Package a versioned asset with named parts, materials, dimensions, coordinate
   conventions, and supported animation controls.
6. Reference the same immutable asset from multiple scene instances. Each shot
   supplies its own transforms, camera, lighting, and supported animation.
7. Rebuild the asset only when its scientific specification or construction changes.
   A camera-only or narration-only scene edit must not rebuild its mesh.

For the reference paper, the first asset is a hollow tubular microbot with the
source-supported proportions and wall/layer representation. Build it once and
reuse it in two shots before extending the mechanism or adding other asset types.

### Upstream integration and execution boundary

- [x] Add an asset-builder adapter behind MenuMotion's existing host dispatcher and
  gateway. Adapt `P08-A` construction guidance and the `workflow.sample` artifact
  receipt, together with `P09`/`P10`/`P11` inspection and reporting concepts.
- [x] Pin the inspected upstream revision and preserve attribution for adapted
  code or prompts. Keep the local checkout as a development reference, not an
  absolute runtime dependency on the owner's mounted drive.
- [x] Keep all model calls within the existing provider routing and accounting.
  The API and render workers perform deterministic jobs; they do not launch
  `code3d run`, a new autonomous agent loop, or an independent provider client.
- [x] Keep model-backed construction host-owned, and execution/inspection offline
  in bounded workers. Introduce only the supported geometry capabilities that the
  asset builder needs, with explicit tests. Do not disable the scene-code checker
  or import the upstream network-enabled runtime wholesale.
- [x] Preserve one generated candidate per asset-build request initially, with
  explicit scoped recovery. Do not enable the upstream multi-rollout defaults or
  create separate image-generation, auditing, and judging calls by default.
- [x] Keep existing Basic scenes and Detailed scenes without reusable assets
  working through their current paths. Asset construction is a capability used
  when needed, not an additional model call for every scene.

### Contracts, storage, and Blender consumption

- [x] Define strict versioned contracts for the asset specification, build receipt,
  immutable asset reference, geometry report, and scene instance. Include source
  references, scientific status, units, scale/origin conventions, named parts,
  material slots, and supported motion parameters.
- [x] Add a content identity based on the relevant source hashes, scientific
  specification, builder/converter and policy versions, and geometry/material
  settings. Exclude shot camera and narration from geometry identity. Keep reuse
  within the permitted project/owner or explicitly shared asset scope.
- [x] Add deterministic artifact transfer and lifecycle handling through the
  existing job queue and private artifact store. Retain failed candidates and
  protect referenced assets from deletion while an active scene version uses them.
- [x] Start with one bounded interchange format, proposed as GLB, for geometry and
  materials. Preserve native build output for diagnosis. More formats, rigs,
  shape keys, and deformation require their own supported contracts and tests.
- [x] Add a trusted asset-loading path to Blender adapters and their runtime
  fingerprints. The current generated Blender adapter rejects all input files;
  arbitrary file access from generated code must remain prohibited. The harness
  should expose only validated, staged assets and named parts to scene code.
- [x] Preflight imported assets for declared size/complexity, finite bounds,
  compatible units, supported resources, and external references. Use explicit
  converters for later CAD, anatomical, and molecular input formats.
- [ ] Preserve relative scales and instances across cuts. Declare whether a
  cutaway is a separate asset variant or a supported animation state; do not imply
  that the initial static mesh path already supports arbitrary deformation.

Proposed implementation areas: shared spec models and generated TypeScript
bindings; host-side asset orchestration and gateway metadata; API/job/artifact
contracts; trusted Blender asset loading and inspection; scene versions and
storyboard status. New modules and database fields should follow the established
repository structure, with migrations only where persistent metadata requires them.

### Geometry evidence and token attribution

- [x] Derive a small rubric from source-backed requirements: relevant dimensions,
  openings, part counts, material assignments, supported motion, and scientific
  status. Keep visual attractiveness separate from geometric correctness.
- [x] Implement deterministic measurements inside the trusted inspection harness.
  Upstream `P11` describes agent-authored measurement scripts; the local checkout
  does not supply the required reusable mesh-measurement implementation.
- [x] Keep reports bound to the exact asset hash. Missing or occluded evidence must
  remain incomplete. Cosmetic QA findings stay advisory; corrupt assets and
  unsupported scientific claims follow the existing integrity rules.
- [x] Record asset specification/build/inspection tokens separately from per-shot
  scene generation. Attribute each shared build once, even when many scenes use it.
- [x] Report asset reuse, build attempts, rejected-candidate cost, imported versus
  generated assets, and tokens per usable asset alongside run and project totals.
  Deterministic imports/conversions must not be reported as LLM usage.
- [ ] Measure construction cost, scene-generation cost, render time, and usable
  output together. Reuse is a savings hypothesis until an equivalent multi-scene
  comparison demonstrates it; no numerical savings are promised by this phase.

### Incremental delivery and acceptance

- [x] **A — Reusable mechanical asset:** build a synthetic hollow tube and reuse
  one asset in two Blender shots with different cameras. Verify dimensions,
  openings, material slots, unchanged asset hash, and independent scene motion.
- [ ] **B — Reviewed organic mesh:** import a small synthetic or reviewed anatomical
  fixture. Verify scale, provenance, named parts, and repeatable presentation.
  Organic mesh synthesis is a separate evaluated capability, not assumed from
  success on the mechanical fixture.
- [x] **C — Coordinate-derived molecule:** convert a small known coordinate fixture
  deterministically. Verify identity, coordinates/units, representation, and any
  source-specified connectivity without model-generated atoms or bonds.
- [x] **D — Failure and recovery:** cover malformed or oversized inputs, unavailable
  source data, geometry mismatches, stale versions, changed assets, cancelled
  builds, owner isolation, and scoped retry without replaying completed work.
- [ ] **E — Owner Chrome comparison:** after fake-provider checks and rebuilding,
  test one microbot asset reused across two shots, inspect its geometry evidence,
  and compare new-run token use with separately generated equivalent shots.

Acceptance: the mechanical path produces and reuses one validated asset across
multiple shots; organic and molecular routes declare their actual supported scope;
scene playback uses the referenced versions; and the usage report counts shared
construction once. Existing project recovery may proceed without waiting for every
future asset type. Agents perform no real model calls during implementation.

## 10. Phase 8: Recover and validate the reference project

- [ ] Preserve the current draft and baseline usage. Do not reset counters, delete
  failed call history, overwrite rejected source, or rerun ingestion unnecessarily.
- [ ] Resolve the intended total duration and retain the author's cinematic brief.
- [ ] Replay existing code against the corrected policies. Reuse genuinely valid
  candidates where the normal scene-version workflow supports it; never mark a
  static pass as a render or QA pass.
- [ ] After offline verification and rebuilding, have the owner test one affected
  Blender scene in Chrome before regenerating the remaining failed scenes.
- [ ] Verify tubular geometry, materials, camera treatment, scale, mechanism
  progression, and source fidelity on that scene. This is a recovery test, not a
  new mandatory approval step in the normal product flow.
- [ ] Use scoped recovery for remaining scenes and manual correction for QA
  findings. Update narration and timing only as required by the resolved duration.
- [ ] Compare thumbnail and playback, review the final composition, and inspect
  run-scoped token use after the owner's test.

The recent antivirus-image recovery and intake-history/button fixes are separate
work already performed. Keep regressions for recovered jobs and visible action
feedback; do not reopen those fixes as a reason to regenerate this paper.

## 11. Verification and rollout

1. Implement focused fixtures and tests for each phase using fake providers only.
   No agent may invoke a real model, a live spike, or `scripts.dispatch_intake`.
2. Run `env -u PYTHONPATH make verify`. Run the relevant existing integration
   suites and focused synthetic Blender renders for changed contracts. Do not
   restart PostgreSQL or the stack while integration tests are running.
3. Check `df -h /` before builds. Under 30 GB free, use only the permitted dangling
   image and builder-cache pruning described in [AGENTS.md](../AGENTS.md).
4. Rebuild services before dependent sandbox images with the prescribed make
   targets. Adapter changes require the affected Blender/Manim image rebuild;
   composition or timing fingerprint changes require compose rebuilding too.
   Verify affected source fingerprints before owner testing.
5. If contracts change, regenerate bindings. If a migration is needed, rebuild
   the API, run `make db-migrate`, and then `make integration` before handoff.
6. Ask the owner to restart the host dispatcher when host Python or routing has
   changed, and to perform model-backed checks in Studio through Chrome. Agents
   may inspect the resulting database records, logs, and artifacts afterward.

### Owner Chrome acceptance checklist

- [ ] In the reference storyboard, expand Video duration, choose the intended
  total, retain the cinematic brief while making its duration wording agree, and
  save. Verify scene/draft history remains present. If the existing timeline
  differs, edit scene durations explicitly rather than regenerating the project.
- [ ] Update the AI voice after timing edits if needed. Confirm planned holds
  remain, measured speech is not cut, and any actual overrun blocks Render with
  the target and measured composition time shown. Review the final rendered
  duration against the selected total; do not infer this from planned time alone.
- [ ] Open the reference project's Preferences and Prompt pages. Confirm the
  selected duration and written duration agree, and cinematic Blender direction
  remains intact.
- [ ] Regenerate one failed Blender scene. Confirm actual generated Blender output,
  rather than an unlabeled alternative, appears in its card and playback.
- [ ] Before recovery, confirm a failed Detailed recreation is labeled as missing
  the requested animation and cannot show fallback pixels as completed output.
  If deliberately choosing an available alternative, verify its label, selected
  media, and generation history agree across the card, player, and Render checks.
- [ ] Confirm visual QA findings remain visible and advisory for usable generated
  scenes; a QA warning must not become a static failure or a claimed QA pass.
- [ ] Review the remaining recovered scenes, text readability, unit typography,
  scientific labels, and narration alignment.
- [ ] Confirm remaining unsupported effects are described accurately and any
  deliberately selected alternatives are visible.
- [ ] When using the asset path, inspect one microbot asset shared across two
  shots. Confirm stable geometry, version identity, independent animation, and
  evidence reports linked to the selected asset.
- [ ] Open Token usage. Compare lifetime and new-run counts, rejected-candidate
  cost, cached input, shared asset-build cost, and tokens per usable scene.
- [ ] Render and review the final video. Confirm the resolved duration, visual
  treatment, selected candidates, and recorded workflow totals agree.

Completion requires both automated checks and the owner's Chrome validation.
No claim of cinematic quality or token savings is complete from unit tests alone.
