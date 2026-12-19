# Detailed Mode Redesign Plan

Status: implemented and rebuilt; local verification passed. Owner Chrome
validation is pending.

Detailed mode will plan and generate custom shots without requiring catalog
templates or separate planning sketches. Renderer selection must reflect what
custom code can produce, style changes must regenerate the intended scene, and
storyboard thumbnails and playback must show the same saved visual candidate.
Basic mode retains its template workflow.

## Confirmed causes

The reference project is `031bc1d0-6e3c-4432-ac55-0d0637a1b588`.

- The planner receives catalog-only capability rules before custom-code generation.
  It rejected Blender apparatus shots because matching templates were absent,
  assigned every scene Manim with `three_d_fit: 0`, and consequently prevented
  the renderer-variety safeguard from promoting any scenes.
- s01, s05, s06, and s09 failed static validation because label arguments use
  variables or indexed literal collections rather than directly quoted strings.
  s06 also uses `load` as a loop variable, which the blanket name ban rejects.
- Scene cards prefer planning sketches while the player prefers rendered output.
- Selecting a visual style creates a template-edit request. Regeneration can
  overwrite the written style instruction, and template-edit validation raises
  "A supported scene must retain an available template".
- The render blockers on s01, s05, and s06 are recreation-treatment mismatches:
  their available source-image shots do not satisfy the requested animation.

## 1. Remove template requirements from Detailed planning

- [x] Define a Detailed shot contract containing identity, narration, duration,
  evidence references, visual intent, objects, motion, camera, renderer, renderer
  reason, and 3D suitability.
- [x] Remove catalog template selection, template parameters, nearest-template
  alternatives, and planning sketches from Detailed model requests and validation.
- [x] Use one compact storyboard plan followed by custom-code generation; do not
  add a second per-scene planning representation or duplicate planning calls.
- [x] Separate Detailed planning, assembly, repair, and revision validation from
  the Basic template path. Internal render-adapter identifiers must not become
  model-facing catalog requirements.
- [x] Make genuinely unavailable source information explicit without treating a
  missing catalog template as an inability to generate an illustrative shot.

Primary areas: `planner/contracts.py`, `planner/prompt.py`, `planner/service.py`,
`planner/detailed_scenes.py`, `planner/assemble.py`, and `change_rules.py`.

Acceptance: a bottle-and-clamp shot can plan and reach custom Blender generation
without naming any catalog template. Basic projects continue to use templates.

## 2. Choose renderers from content

- [x] Judge spatial suitability from the shot's content and source-backed visual
  intent, rather than template availability or the source image being drawn in 2D.
- [x] Permit illustrative 3D of blocks, pulleys, bottles, and clamps while retaining
  source comparison conditions and reported quantities.
- [x] Make the director's renderer choice authoritative throughout assembly,
  custom-code generation, and regeneration; preserve its reason.
- [x] Retain the approximate target of 50% Manim, 25% Blender Workbench, and 25%
  Blender Cycles, with content-based exceptions and minimum variety where suitable.
- [x] Detect contradictory decisions such as rejecting supported apparatus solely
  because a template is absent; prevent silent fallback to all-Manim planning.
- [x] Verify renderer fields survive whichever Detailed planning route is active;
  a prompt must not request fields missing from its output schema.

Primary areas: `planner/renderers.py`, `planner/figure_analysis.py`,
`planner/generated_video.py`, and the director skill guidance.

Acceptance: suitable apparatus shots reach Blender code generation; flat charts
and timelines can remain 2D. The target mix must not force inappropriate 3D.

## 3. Fix static-validation mismatches

- [x] Add synthetic reproductions of the four failed animation patterns.
- [x] Support label strings that can be proven statically to come from fixed
  literals, constant collections, and bounded loops.
- [x] Validate every possible displayed label against locked facts and complete
  numeric tokens. Reject unknown or unsupported computed text.
- [x] Distinguish harmless local identifiers such as a loop variable named `load`
  from forbidden operations, imports, attribute access, and indirect calls.
- [x] Align generator guidance with the syntax the validator actually supports.
- [x] Include specific validation findings and the rejected source when repairing
  a failed scene, rather than regenerating it without its previous candidate.
- [x] Keep execution restrictions and tests against unsafe code intact.

Primary areas: `adapters/code_policy.py`, `planner/generated_video.py`, and
`tests/test_generated_video.py`.

Acceptance: supported literal-backed label patterns pass, unsupported labels and
numbers fail, benign local names pass, and forbidden operations remain rejected.

## 4. Keep the agreed preview and attempt settings

- [x] Retain one code-generation attempt per scene and manual scoped retries.
- [x] Retain sampled storyboard playback at approximately one frame per five
  seconds; this redesign does not require smooth full-motion storyboard previews.
- [x] Keep visual QA findings visible for author review without introducing
  automatic repair loops or extra approval steps.

## 5. Use the same visual candidate for thumbnails and playback

- [x] Stop requesting, generating, and displaying separate planning sketches in
  Detailed mode.
- [x] Derive each scene thumbnail from the same saved render candidate used by
  playback, matched to the current scene version and content hash.
- [x] Show the actual pending, failed, or unavailable state when no matching render
  exists, rather than substituting an unrelated sketch.
- [x] Ensure regeneration and candidate selection update thumbnails and playback
  together without displaying stale media.

Primary areas: `workspace/components/VideoTab.tsx`, `workspace/ScenePreview.tsx`,
`workspace/scene-previews.ts`, and the preview API.

Acceptance: a selected Detailed scene's thumbnail depicts the same candidate as
the player, including after regeneration and candidate changes.

## 6. Make visual treatment and quality advisory

- [x] Make `figure_recreation_required` and equivalent visual-treatment mismatches
  advisory when the scene has a valid renderable source-image shot or other asset.
- [x] Allow the author to render that available shot or regenerate it manually.
- [x] Keep readability, composition, and visual QA findings visible without making
  them render blockers.
- [x] Distinguish a valid shot the author may dislike from a scene with no valid
  renderable asset. Do not execute invalid generated code to bypass a failure.
- [x] Keep source-integrity, unsupported-number, invalid-code, and broken-input
  checks separate from visual preference and template-capability findings.
- [x] Report actionable scene statuses consistently in the storyboard and render
  response, including valid source-image fallbacks.

Primary areas: `production.py`, `figure_workflow.py`, `change_rules.py`, and scene
status components.

Acceptance: s01, s05, and s06 are not blocked merely because their valid available
shots differ from the requested animation treatment. Missing or invalid assets
still receive a specific actionable error.

## 7. Unify style changes and custom regeneration

- [x] Remove the template-style chooser from Detailed mode.
- [x] Route a requested look such as "3D animation with Blender" through scoped
  custom regeneration, allowing renderer selection to change before code generation.
- [x] Preserve the author's written style instruction when staging or submitting
  regeneration; the button must not replace it with a generic request.
- [x] Use one scoped regeneration action for Detailed style and animation changes,
  preserving scene identity, narration, timing, and evidence.
- [x] Remove the available-template requirement from the Detailed change path.
- [x] Keep Basic style edits working and provide compatibility for saved requests
  and existing generated scenes.

Primary areas: `workspace/ChangeRequests.tsx`, `workspace/scene-style.ts`,
`workspace/ChangeBatchesContext.tsx`, `change_requests.py`, `change_rules.py`, and
`planner/generated_video.py`.

Acceptance: requesting Blender for Scene 05 reaches scoped Blender generation,
preserves the request text, and never raises the available-template error.

## Implementation and verification

- [x] Implement the Detailed contract and planner separation first, followed by
  renderer selection, static validation, regeneration, advisory findings, and UI.
- [x] Add focused fake-provider regressions for template-free planning, renderer
  selection, the four code failures, style-request preservation, advisory treatment
  findings, and matching thumbnails and playback.
- [x] Preserve existing evidence, usable generated scene versions, and rendered
  artifacts. Support recovery of affected scenes without requiring a full rerun.
- [x] Version changed prompts and cache identities so incompatible old plans are
  not reused, while unrelated successful artifacts remain recoverable.
- [x] Run `env -u PYTHONPATH make verify` with fake providers only.
- [x] Check disk space and rebuild the changed services and render images according
  to `AGENTS.md`, including any source-fingerprint dependencies.
- [x] If shared contracts change, regenerate their Python and TypeScript bindings.
  The new fields are optional JSON contract fields; no SQL migration is required.
  Future migrations must update strict models, rebuild the API, run
  `make db-migrate`, and run `make integration` before handoff.
- [ ] Ask the owner to restart the host dispatcher after host Python changes and
  test the reference project in Chrome: regenerate affected shots, check renderer
  choice and preserved style requests, compare thumbnails with playback, and
  confirm valid source-image shots can render despite treatment advisories.

Agents must not call real models or start the dispatcher. The owner performs any
real generation and Chrome checks; agents may then inspect saved results.

## Local validation results

- `make verify`: 1,782 Python tests passed, 278 skipped; 233 Node tests and 32
  Vitest tests passed. Lint, formatting, Python and TypeScript types, generated
  contracts, and production bundles passed.
- `make integration`: 239 tests passed and one skipped, including real sandbox
  rendering, figure preservation, review, and export with controlled fixture planning.
- The separate planning recovery integration suite passed all five tests.
- The original rejected sources for s01, s05, s06, and s09 pass the revised static
  validation without changing their source text. No model calls were used for this check.
- The reference project's rebuilt API reports Detailed mode, zero planning sketches,
  advisory recreation findings for s01/s05/s06, and no figure-workflow blockers.
- Manim, Matplotlib, Blender, and composition image fingerprints match the working
  tree. Existing project evidence and scene artifacts were preserved.

Owner Chrome validation remains pending. Restart the host dispatcher, reload the
reference storyboard, discard any old rejected change batch, and submit a scoped
"3D animation with Blender" request for s05. Check the candidate and accept it,
then retry s09 if it remains ungenerated. Confirm that the selected render is used
for both thumbnails and playback and that treatment advisories do not block valid
shots. The automatic renderer mix is exercised when creating a new Detailed plan;
the existing storyboard is not automatically regenerated.
