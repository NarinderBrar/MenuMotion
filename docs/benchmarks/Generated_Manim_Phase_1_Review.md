# Phase 1 generated Manim review

Status, 2026-11-19: **open; no owner go/no-go recorded**.

The plan records run 2 as 11/11 rendered and run 3 as 5/5 rendered before
script-based model calls stopped. These are historical observations, not a completed
evaluation. The current checkout has no retained per-scene spike videos or metrics
in `artifacts/` or `.cache/`; `/tmp` also has no spike outputs. Do not reconstruct
missing token counts or timings from those aggregate observations.

## Dependencies for the owner test

The Phase 1 exit criterion specifies an owner test of Detailed **in Studio through
Chrome**. The working tree now contains the Manim contract/adapter, Basic/Detailed
preference, inventory/QA repair loop and storyboard controls. Load the rebuilt
images using your normal service startup procedure, and restart your host dispatcher
yourself. Agents have not started the app, workers or dispatcher.

Use Check Inputs on a new project to select Detailed, set the chosen
figure to Recreate & animate, finish planning, and render production at 640×360.
Save that video/revision before trying the scene's **Use template** override and
rendering its baseline; that retains the same narration, timing and citations.
For a Recreate request, the override uses the guided original image, as required
by the fallback decision; Basic + Recreate also uses generated code and is not a
template baseline. Check the figure's objects,
labels, panels and flows against the source image; watch for clipping, unreadable
text, invented numbers and missing content. Record the scene IDs, attempts, token
usage and render time, plus the owner's decision and notes. Repeat across all
development scenes, then five distinct held-out papers without tuning prompts.
The owner runs the dispatcher; agents never start it or call a model.

In the storyboard, inspect the **Generated / Fell back** badge, attempt history,
figure inventory and coverage. Try **Regenerate this scene**, submit the request,
and accept or reject the resulting scoped proposal. Save a regeneration request,
edit its wording and submit it again to confirm it keeps its regeneration action.
Check that cancelling prevents late results from appearing. Keep/Exclude figure
choices must still hold in Detailed mode.

Attempt records live in each saved scene's `generation.history`: elapsed seconds,
render seconds, outcome, issues and four private QA frame artifact hashes.
`generation.request_ids` joins the existing gateway usage records for tokens and
billing. Accepted source, code hash, locked facts, style and fallback live under
the scene's `visual.params`. Production videos use the existing private render /
composition artifact storage. QA preflight videos are temporary; the four QA frames
are retained. Save the production output for every reviewed scene/video.

The fixed-script sandbox check is `make generated-manim-check`; it exercises all
three resolutions without model calls. It does not replace this owner test.

## Offline accounting of retained spike results

`scripts/report_generated_manim.py` reads existing JSON and video paths only. It
does not import a provider, execute generated code, render, or call a model. It
supports the original spike `metrics.json` files; it does not yet export Studio job
records. Studio evidence must be read after the owner's run.

Use a manifest containing **every selected scene**, including missing/failed ones.
Extend the original spike set rather than selecting only successful results:

```json
[
  {
    "id": "development-scene-01",
    "paper_id": "stable-paper-id",
    "figure": "Fig 1",
    "cohort": "development",
    "metrics": "retained-run/development-scene-01/metrics.json",
    "baseline": "basic/development-scene-01.mp4"
  }
]
```

Paths in `metrics` and `baseline` are relative to the manifest. If `metrics` is
absent, the script uses `--root/ID/metrics.json`. The generated clip must be
`scene.mp4` beside that metrics file. Cohorts are `reference`, `development`, and
`held_out`. A paper cannot appear in two cohorts. Keep held-out selection frozen
before tuning; the report cannot independently verify tuning history or whether
the selection covers every domain.

Owner reviews are optional and must reflect an actual test, never an agent's
inference from a render succeeding:

```json
[
  {
    "id": "development-scene-01",
    "decision": "approved",
    "tested_in_studio": true,
    "notes": "Owner's comparison of accuracy, clarity and design."
  }
]
```

Generate the report without live calls:

```sh
env -u PYTHONPATH UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --all-packages \
  python -m scripts.report_generated_manim \
  --manifest path/to/frozen-set.json --root path/to/retained-run \
  --reviews path/to/owner-reviews.json --out .cache/generated-manim-review
```

The outputs are `report.md` and `report.json`. The JSON includes artifact paths,
per-scene measurements, errors, reviews and totals with missing measurements listed.
Treat `recorded_total` as a partial total whenever `missing_scenes` is nonempty.
No Docker rebuild is needed for this reporting-only change.

## Interpreting the rates

- Overall render success = scenes with recorded `rendered` status and a retained
  clip / all selected scenes, including unrun scenes. Report by cohort.
- Repair success = rendered scenes with more than one attempt / all scenes with
  more than one attempt. First-attempt successes do not demonstrate repair success.
  No repair cases means **unmeasured**, not 100%.
- Reference papers never contribute to development or held-out rates.
- Multiple scenes from one paper count as one paper for the five-paper held-out
  check.
- An approval is counted only with both clips present and an explicit approved
  Studio review. Artifact presence alone does not establish a comparison.

Even when the report has no pending evidence, only the owner can make the final
go/no-go decision. A successful render does not certify scientific accuracy,
figure coverage or visual quality.
