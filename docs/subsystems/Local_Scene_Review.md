# Scene repair, presentation versions and detailed previews

Implemented 2026-11-19. Real model checks remain owner-run in Chrome.

## Repair rather than replace

Generated scenes get up to five code → render → QA rounds, stopping early when
QA passes. Repairs receive the best renderable candidate's complete code, its
sampled images and outstanding findings, alongside the locked narration, scene
title and source context. QA also receives the candidate code and narration;
supporting citations are context, not a requirement to print every source sentence.

Each attempt stores its source as a private artifact and retains its review images.
The selected candidate has the fewest unresolved QA findings; ties prefer the
newer attempt. Later failures cannot replace an earlier renderable candidate.
This selection limits regressions; it does not guarantee that model revisions
improve every aspect of a scene.

If five rounds do not pass QA, the selected renderable animation remains available
with `review_status=needs_review`, its selected attempt number and findings.
QA does not automatically replace it with a title card. Code that fails static
execution policy or cannot render is never presented as a playable animation. If
no attempt can render, the existing fallback and diagnostics remain available.
Scientific data/asset requirements still apply before reconstruction starts.

Code hashes, source artifacts, preview artifacts and per-attempt records remain
linked. The generated-call reservation covers fifteen calls: one style request,
up to four source inventories, and five code/review pairs. Optional contract fields
are omitted on historical documents, preserving their serialized hashes.

## Scene presentation choices

The Change requests panel has four choices:

- Textual version (Render Preview).
- Manim animation.
- Blender shaded.
- Blender realistic.

Generate a missing version with **Regenerate this scene**, then **Submit changes**.
Generation uses the same centrally configured host gateway as other stages. A
proposal is reviewed and accepted through the existing change-batch workflow.
An explicit textual choice takes precedence over the earlier figure treatment for
that scene; it is labelled textual rather than reconstructed.

Saved generated versions are immutable private JSON artifacts referenced by
`SceneSpec.versions`. **Keep selected version** switches the draft without model
calls. Its content/duration binding prevents a saved version from overriding
changed narration, titles, sources or timing duration. Text selection retains the
saved animation references, so switching back is reversible.

`POST /v1/projects/{project}/scenes/{scene}/presentation` uses the existing draft
revision/version preconditions and ownership checks. No database migration is needed.
The four modes are generated on demand rather than all at once.

## Detailed storyboard playback

Manim's QA render already creates a complete video before extracting samples. The
sandbox now preserves that MP4 alongside the four QA frames. It is a full-timeline
640×360, 15 FPS preview of the actual generated geometry and animation, rather than
the rough 5 FPS motion sketch. Final rendering retains its existing higher-resolution
settings. Review video is bounded to 16 MiB and transferred through the isolated
sandbox manifest, never through model-generated I/O.

The **Detailed animation** player uses the saved MP4, synchronizes local scene time
with the storyboard timeline, and supports narration, seeking and playback speed.
When narration is not ready, visual previews can play silently; stale narration
is not played. The proposal review also exposes its video before acceptance.
The rough Storyboard Sketch and static Render Preview remain separate views.

Blender versions currently expose rendered review frames in the storyboard; full
Blender motion uses the production render path. They are explicitly described as
preview frames rather than playable video. Generation checks link each candidate's
stored code for inspection.

Private review endpoints support byte ranges for seeking and verify project
ownership, producer, size and checksum. A preview is offered only when its code,
style, renderer, facts and duration fingerprint matches the selected scene.
Historical scenes have no full-video artifact and require regeneration to create one.

## Verification and owner acceptance

- `make verify`: fake-provider repairs, regression retention, source/frame feedback,
  early success, schema compatibility, frontend/type/lint checks.
- `make scene-review-integration`: isolated version switching, stale edits,
  ownership/range checks, preview binding, and fixed-source Manim sandbox renders.
  No model calls.
- Rebuild services and `manim blender compose` images after these contract/render
  changes. Check disk space first, following AGENTS.md.

Owner Chrome run:

1. Restart the owner dispatcher with `--watch`, without provider/model flags.
   Its routes come from `infra/llm/routing.json`.
2. In the robot-balance project, select Scene 01 and choose Manim animation.
   Regenerate and submit the request.
3. Review the actual proposal video and QA findings. Check that repairs retain
   existing working objects and that the history stops on success or at five rounds.
4. Accept a renderable candidate and play Detailed animation. Check seeking,
   pause/resume and silent playback while narration prepares.
5. Keep the textual version, then keep the saved Manim version. Check that this
   switching does not enqueue model requests and does not lose either choice.
6. Generate Blender shaded or realistic on demand and review its labelled preview
   frames. Confirm the chosen version is used by production rendering.
