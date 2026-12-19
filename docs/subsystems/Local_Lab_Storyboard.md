# Local lab storyboard (Task 3.9)

The Lab tab now supports direct chapter review and editing. `LabStoryboard.tsx`
contains the chapter rail and inspector; `lab-storyboard.ts` contains the pure
edit rules, and `lab-storyboard.css` supplies plain CSS. `main.tsx` only replaces
its old lab list/inspector with these components and passes edits to the existing
`DraftEditor`. The existing thumbnail component remains mounted in the Lab rail,
and the existing working iframe preview remains in the inspector.

## Editing behavior

- Add a chapter with a UUID-based identifier, select it, move it using buttons or
  Alt+Up/Down on its selection button, and delete it. Empty chapter arrays are
  permitted by `LabSpec`; adding after deleting all chapters works.
- Summary cards show title, evidence label, chart, controls and takeaway alongside
  the existing thumbnails. Unsupported cards show their reason and alternative.
- Edit title, viewer goal and takeaway, select an existing chart, choose visible
  controls with checkboxes, optionally override presets, and add/remove sources
  selected from existing evidence. Source anchors are copied from that evidence;
  free-text source anchors, chart IDs, control IDs and evidence labels are absent.
- Chart choices require dataset evidence with existing x/y columns. Control and
  preset choices require an existing lab parameter that names a column in the
  chapter's dataset. Presets must be finite and within that parameter's bounds.
  Switching a supported chart retains authored prose and compatible filters.
- Evidence labels derive from the chart dataset; an unsupported new chapter is
  an illustration. New chapters with available charts bind their dataset source.
- Bounds are applied atomically and require finite `min < default < max`. A change
  that excludes any existing chapter preset is rejected, without changing that
  preset. Adjust those presets first. Initial bounds that the shared contract
  permits at an endpoint remain readable; subsequent edits use the stricter rule.
- Add, edit and delete assumptions. Empty text and intermediate invalid numeric
  input stay local with an error rather than entering autosave. Bounds require
  their Apply button; valid prose, sources, controls and presets autosave normally.
- A chart-less request shows the planner's reason and `Nearest available
  alternative` text (with a fallback if older issues lack it). The one-click
  **Use data-explorer alternative** action selects the first existing buildable
  chart, copies its dataset source, removes unsupported controls/presets, derives
  its label, and replaces the goal/takeaway with explicit data-exploration text.
  It removes chapter/chart unsupported issues and preserves unrelated issues.
  No chart means no conversion button and no control choices.

All edits use the existing draft PATCH, version preconditions, serial autosave and
409 reconciliation. Shared contracts, backend, lab runtime, previews and approval
behavior are unchanged. There are no AI change requests or new dependencies.

## Verification

```sh
pnpm --filter @menumotion/studio test:lab-storyboard
pnpm --filter @menumotion/studio build:app
pnpm test
pnpm lint
pnpm typecheck
pnpm --filter @menumotion/studio test:workspace
pnpm --filter @menumotion/studio test:lab
pnpm --filter @menumotion/studio test:lab-thumbnails

env -u PYTHONPATH uv run --locked --all-packages pytest \
  tests/test_planner_rules.py tests/test_planner_assemble.py tests/test_revision_rules.py
uv run --locked --all-packages ruff check .
uv run --locked --all-packages ruff format --check .
uv run --locked --all-packages mypy
```

Verified in the lane sandbox: nine new Node cases pass, including bounds, unknown
or irrelevant controls/charts, reorder, add/delete/unique IDs, source binding,
labels, assumption validation, supported-chart changes and unsupported conversion.
The T12 case reads `evals/variants/janus-feedback/T12.json` and exercises its
unsupported-with-alternative/no-fake-controls expectation against a representative
assembled chapter. That file is an expectation manifest, not a saved LabSpec or a
planner output; this test does not claim a fresh model-generated T12 acceptance.

The workspace build, repository JS tests (including 32 page cases), lint,
typecheck, 14 workspace cases, 10 lab cases, five thumbnail cases, 92 pure Python
planner/assembly/revision cases, Ruff and mypy passed. UV required a writable
`UV_CACHE_DIR=/tmp/menumotion-lab-storyboard-uv` and `--offline` in this sandbox. The
full 808-case Python suite was attempted and stopped after hanging in the existing
`tests/test_api.py::test_health` TestClient fixture. A bounded rerun reproduced the
hang in `starlette.testclient.__enter__` / AnyIO's blocking portal before the test
body. It must be rerun outside this sandbox. No Python application code changed.

## Lead's live check

Use a disposable, non-stale data-explorer review project with two chapters and at
least one valid chart, after building the workspace and lab:

```sh
MENUMOTION_WORKSPACE_PROJECT=<uuid> make lab-storyboard-browser-check
```

`apps/studio/tests/lab_storyboard_browser.py` checks button and keyboard reorder,
text autosave/reload, add/delete, assumptions, invalid/valid bounds when params
exist, thumbnails, mobile overflow and browser errors. It stages a valid T12-style
unsupported chapter through the existing draft API, verifies that it has no
runtime control choices, and exercises one-click conversion. It asserts that no
model/planner mutations occurred. It restores the complete original lab in a
`finally` block, including after intermediate failures, using the latest
acknowledged version and checking that no other writer changed the draft. An
external write causes an explicit restoration failure rather than an overwrite.
Autosave history/version naturally advance; no revisions are frozen.

The script skips without the project, stack, Playwright or Chromium. Its no-project
skip and Python syntax were verified here; the live assertions need the lead's
stack. It writes `.cache/studio/lab-storyboard-browser.json` and a screenshot.
The lead should also inspect actual thumbnails/iframe previews and use two tabs
to confirm the existing 409 banner still locks edits until Load latest.

## Limits

The shipped data-explorer mode/template (`data_explorer`, `csv_explorer@1`) is the
buildable surface offered by this editor. Simulator catalog entries are stubs and
do not establish a reviewed model; other modes/templates receive no fabricated
chart/control choices. Mode and template are displayed read-only: no catalog
endpoint supplies verified equivalent switches for this draft, and this lane does
not infer that existing CSV rows constitute a simulator. Building new charts,
adding parameter names, invoking AI and implementing simulations remain outside
this task. Existing canonical-result availability is still checked by the
unchanged thumbnail and preview components.
