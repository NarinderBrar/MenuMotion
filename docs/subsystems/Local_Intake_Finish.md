# Intake finish: Task 2.7.1 and 2.7.5

Migration `025_intake_finish.sql` adds review-only role suggestions and replaces
the placeholder planning handoff with durable `queued`, `running`, `succeeded`
and `not_started` states. Apply migrations and rebuild the API before testing.
No shared spec contracts, planner code, lab code or existing migrations changed.

The API lifespan starts a two-second dispatcher. It discovers persisted work,
including work committed by parser completion, rather than depending on a browser
request or an in-memory callback. Missing storage leaves requests saved for the
next poll. Restarting the API resumes queued/running handoffs.

## Roles and author decisions

An unresolved role invokes the existing gateway at `Stage.ROLES`, with a closed
Pydantic schema containing a role and a short reason. The API uses only the
non-network fixture adapter, explicitly identified in the reason; it makes no
actual model inference. Context includes the source/profile/hash identities and
at most 4,000 characters of source text. Tool use remains disabled. The gateway
records request keys, validated results and normal simulated spend.

Suggestions are saved separately from author corrections and displayed using
text DOM APIs. Accept copies the proposed role into the pending author correction;
reject enables a manual role choice. Both require Save corrections. A suggestion
alone never clears a blocker. Rejection without choosing a role remains blocking.
The backend requires a decision when saving a role that has a suggestion, checks
accepted roles against that suggestion, and retains the existing type checks.
Saving a suggestion increments the intake revision, so an old browser must reload
before saving. Unavailable suggestions allow manual role selection.

## Real-upload assumptions (owner decision, 2026-11-12)

For real projects, deterministic rules fill clear gaps and list each decision in
the report's `assumptions` array with its field path, source path, value and reason.
The only PDF becomes the manuscript when no manuscript is already assigned;
multiple PDFs require a unique filename or first-page match to the instructions'
paper title. Narration/script/transcript text files become `supporting_text`.
CSV filename tokens classify recorded measurements or model output; mixed or
unknown tokens still require input, and the explicit all-model-output instruction
keeps priority. Numeric count columns with missing-unit diagnostics receive
`count`; unit conflicts always require input. Applied metadata has `assumed`
provenance, and author corrections always win. Only remaining blocking issues
affect readiness. No model calls are used.

Real reports use `intake-local-v2`; synthetic fixtures retain their v1 report
shape and confirmed-metadata behavior. Frozen intake hashes cover the stored
document, including its report version. Existing frozen documents are neither
re-evaluated nor rewritten, so their hashes remain valid.

## Freeze and planning

The existing project lock still serializes final corrections, parser completion,
immutable intake creation and the unique handoff. Concurrent final saves produce
one freeze/handoff; the stale writer gets a conflict. A session advisory lock per
project prevents simultaneous API/host dispatch across gateway I/O. It holds no
project row lock during inference. Stable gateway request keys avoid repeated
provider dispatch on replay. A stored initial plan is acknowledged after a crash
between plan persistence and handoff acknowledgment.

The default API dispatcher automatically starts the existing extractive evidence
flow through its fixture gateway. There is currently **no API-safe combined
planner route**. It therefore records `not_started` and an explicit explanation,
while keeping intake frozen and project status `planning`. Evidence/planner
errors likewise produce a visible explanation. The intake screen polls queued
and running handoffs; the dashboard shows their persisted messages.

To enable automatic combined planning, the **owner** runs this host watcher before
uploading. It performs real model calls, so agents never start it (see AGENTS.md):

```bash
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.dispatch_intake \
  --watch
```

The provider is selected only through the `"use"` line in
`infra/llm/routing.json`. It applies to paper reading, data triage, evidence,
instruction drafts, figure analysis, planning, lab/page generation, revisions and
animation regeneration. Change that line to an existing preset and restart the
watcher to load it; the startup log lists the effective route for every stage.
The dispatcher rejects `--provider`, `--evidence` and `--model` overrides.
Model/effort settings live in the selected preset, and stage entries hold limits.
There is no HTTP provider-selection control. The watcher consumes queued work
and the explicit no-route fallback, with no per-project author action. Failed
requests stay visible and require inspection; retry a specific project using
`--project UUID`. Gateway recovery may be needed for an
expired active request before retry. A successful handoff never executes again.
Crashes can replay orchestration; gateway idempotency and initial-plan checks
fence repeated provider calls and duplicate plan persistence. This is not a
claim of transactional exactly-once delivery to an external provider.

## T0 and variants

The owner's existing `evals/evidence/local-inference/T0-intake.json` confirmations
are bundled as an API package resource. Units and figure labels apply only to
synthetic sources whose **path and SHA-256 both match** that record. Author
corrections take precedence; parser reports remain unchanged; confirmation
provenance is explicit. These are prior owner decisions, not inferred answers or
author acceptance of a new model suggestion. Changed T3 files cannot inherit
these confirmations. Missing instructions in T13 remain blocking.

`make intake-check` now requires T0 readiness without corrections and T3/T13
blockers using the existing real parser audit and exact ZIP/source hashes. This
checks readiness, **not the full scorer's intake_accuracy metric**. Neither
100% scorer accuracy nor live automatic planning is claimed by offline tests.
The lead must run the scorer against the observed intake and confirm the full
Task 2.7 done-when. Scientific interpretation and general role-model quality
remain outside the deterministic fixture route.

## Verification

```bash
env -u PYTHONPATH uv run --locked --all-packages pytest
uv run --locked --all-packages ruff check .
uv run --locked --all-packages ruff format --check .
uv run --locked --all-packages mypy
pnpm test
pnpm lint
pnpm typecheck
make intake-check
make intake-smoke
```

Local results in this lane:

- Python: **723 passed, 163 skipped**; integration tests skip without
  `MENUMOTION_INTEGRATION=1`. The suite needed execution outside the socket-restricted
  sandbox because Starlette TestClient's event loop hung inside it.
- JavaScript: **67 Node tests and 32 page tests passed** outside the restricted
  sandbox. The first sandbox run failed a lab-science subprocess test; it passed
  without code changes outside that restriction.
- Ruff check, Ruff format check, mypy, pnpm lint and pnpm typecheck passed.
- `make intake-check` stopped at Docker runtime discovery. `make intake-smoke`
  stopped at the first loopback socket. No live stack/model acceptance was run.

Lead live checks: apply 025, run opt-in integration tests (including concurrent
last saves and concurrent dispatch), run both intake scripts and the T0 scorer,
then inspect a renamed PDF/text role suggestion in the browser: accept/reject,
reload, stale-save conflict, and unchanged blocker until a decision is saved.
Verify the API-only no-route message and the opted-in host watcher's automatic
T0 evidence → unapproved plan flow, including API restart and duplicate saves.
T3 and T13 must remain in `needs_input`. No paid calls, secrets, dependencies or
network providers were added to the HTTP runtime.

## Early paper reading (2026-11-16)

The host dispatcher reads the manuscript as soon as parsing finishes, while the intake
still needs the author's answers. The AI labels every
sentence; the brief (problem, method, findings, limitations) is chosen from those labels,
and fixed wording is only a fallback when the AI labelled nothing for a part (shown as a
warning). The Check page shows the result in the collapsible **Manuscript** section.

- Readings live in `paper_readings` (one row per project) and are redone only when the
  manuscript files change or `BRIEF_RULES` changes.
- Page requests carry no intake hash, so after **Storyboard** the evidence step is
  answered from the gateway cache; only changed pages are read again.
- A missing problem, method or limitation is a warning; planning needs at least one
  verified finding.
- Evidence packs built by older brief rules are never reused. To unblock a project that
  stopped with "The evidence needs review", restart the dispatcher with the new code and
  retry it once with `--project <UUID>`.
