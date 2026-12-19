# Local Submit changes (Task 3.6)

Submit changes freezes direct edits and saved written requests together. The
implementation chooses **frozen draft + AI proposals + accepted child revision**.
It never mutates a frozen revision. If revision N is being reviewed, submission
creates N+1 with the direct edits, and accepting suggestions creates N+2 whose
parent is N+1. Rejecting every suggestion creates no child. Rejected items retain
the canonical bytes and content hashes from N+1, including any direct edits the
author submitted. Direct edits are committed by Submit; the per-change review
controls apply to AI suggestions. Approval and production remain separate.

## API and persistence

Migration `024_submit_changes.sql` adds project quotas, versioned pending request
lists and review batches. Existing applied migrations and shared spec contracts
are unchanged. The API requires an owned synthetic project in storyboard review
and uses the existing local request boundary and project lock.

- `GET /v1/projects/{id}/change-requests` reads saved requests and `requests_version`.
- `PUT .../change-requests` saves up to 24 requests (one per target, at most 4,000
  characters each). Supply `base_revision`, `expected_version`, `requests_version`
  and `requests: [{target: {surface: "video"|"lab"|"page", item: "..."}, text: "..."}]`.
  An empty list clears requests. Saves check both draft and request versions.
- `POST .../change-batches` takes the three version preconditions and an
  `Idempotency-Key`. It atomically freezes the draft, stores the requests and a
  bounded direct-edit diff, clears pending requests, and advances the worker fence.
  Replays return the same batch without freezing twice. Missing/deleted targets,
  stale drafts and another unresolved batch are refused before freezing.
- `GET .../change-batches` returns the latest 20 batches, including preparation
  state, item proposals and diffs. No inference occurs on any HTTP route.
  A `pending` batch can already be running: `preparation_hash` becomes non-null
  when the host starts preparation. The workspace distinguishes queued work from
  preparation that has started, instead of showing “Waiting” throughout
  generation, sandbox rendering and visual review. A preparation hash records
  that work started; it is not a host-liveness heartbeat.
- `POST .../change-batches/{batch_id}/decisions` takes the draft preconditions and
  `accepted: [0, 2, ...]`. Unselected proposals are rejected. An empty selection
  also discards a pending batch. Acceptance requires the exact frozen head and a
  clean draft. The complete selection is revalidated and committed atomically.
  Repeating the same decisions returns their receipt; differing decisions fail.

Video and lab targets use stable scene/chapter IDs. PageSection has no ID in the
shared contract, so page targets use their index in the frozen submitted revision.
Only one unresolved batch exists per project. Editing or restoring while a batch
is open never silently rebases it: discard it and submit again.

## Host-only preparation and scientific scope

The HTTP API's existing provider restrictions remain in force. A batch with
written requests remains pending until an explicit host command prepares it:

```sh
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.dispatch_intake --watch
```

The `"use"` line in `infra/llm/routing.json` selects the provider for this host
watcher and every stage, including `Stage.REVISION` and the `Stage.PLAN` calls
needed for animation regeneration. Restart the watcher after changing it. There
are no dispatcher provider/model/evidence overrides on the command line. Stage
entries in the file set attempt, token and deadline limits. Tools remain disabled
and responses require structured output.
Requests are processed sequentially, with no render job queue or batch-wide
lease. There is no automatic network provider in the API or agent. The workspace
polls for ready proposals and permits discarding pending work. Local/deployed
provider selection remains Task 3.8; this lane does not choose a new HTTP route.

Each call sees its target and request, cited evidence, a catalog for scenes or
chart/control metadata for chapters. Sibling prose, the whole project, chat
history and external sources are absent. A bounded lexical search supplements
this with up to eight frozen claims/figures/datasets (12 KB; at most 4,096 indexed
items). It searches the immutable full evidence bundle when a plan run exists;
trusted synthetic test scaffolding uses its embedded pack. The complete context
is capped at 48 KB. The prompt and schema fit the host gateway's 64 KB input bound.

Model output is a closed discriminated item edit. Identity, timings, labels,
source anchors, overlays, lab settings and evidence-pack contents are code-owned.
Sources are reconstructed from frozen evidence IDs. Citations must already exist
in the submitted revision's embedded pack; retrieved claims outside that subset
can supply context but cannot introduce a new citation in this workflow. Adding
new evidence to the revision requires a separate planning/evidence workflow.
Template changes clear obsolete results references; result attachment can use
its existing workflow. No model-written code executes.

The actual submitted document is projected into `PlanProposal` and passed through
`validate_plan`. Changed-item label/source/catalog/column/preset rules run again;
rule corrections are rejected rather than silently accepted. Dependent lab
settings must also validate. Numeric conflicts are recomputed with the existing
bounded frozen-row checker at preparation, and proposals citing conflicting
claims/datasets are refused. Unrelated existing item findings do not spread to
the target. An output that cannot validate independently becomes a failed item
proposal, while other requests can still be reviewed. Every sibling's canonical
bytes are checked after assembly. All accepted changes are validated together
again before the child revision is appended.

## Host provider routes for regeneration (2026-11-19)

The production dispatcher now exclusively loads the central routing file and
passes the same configured gateway to every stage. Legacy `--provider`,
`--evidence` and `--model` dispatcher arguments are rejected before work starts.
Paper reading and instruction drafts also use the central provider. Tests switch
only `"use"` and check the complete dispatch path for Codex, Claude and OpenCode.
Low-level compatibility gateways below remain for fixture/legacy utilities; they
are no longer selected by the dispatcher.

Both legacy `--provider claude-code` and `--provider opencode` revision gateways
include `Stage.REVISION` for text edits and `Stage.PLAN` for generated animation,
using the selected provider. Generated requests have a 300-second deadline and
the same zero-rate local accounting. Config-file routing remains unchanged.

Previously these gateways supplied only `Stage.REVISION`. A submitted
`action=regenerate` batch then failed before any model request with
“Regeneration needs a configured plan route on the owner dispatcher”. The batch
remained pending, and the watcher's in-memory failed-batch set suppressed further
attempts until restart. If its preparation hash is still null, keep that pending
batch and restart the owner-run dispatcher after updating the code; it can be
prepared without discarding or resubmitting it. Agents must not start the
dispatcher or model calls.

Fake-provider tests check that both provider gateways have matching revision and
generation routes with the required generation deadline and output budget.

## Quotas

`projects.revision_count_limit` defaults to 20 submitted batches, including
request-only, direct-only and subsequently rejected batches. It counts user
submission rounds; autosaves and historical freeze/restore APIs retain their
existing behavior. `projects.revision_spend_limit_microusd` defaults to 1,000,000
($1). The lead can configure these columns per project with trusted SQL; there is
no quota-raising HTTP endpoint. Zero count disables submissions; zero spend permits only zero-rate calls.

Before provider dispatch the server reserves a conservative upper bound for
all item calls, routes and retries. Reservations count permanently toward the
revision allowance, including failed/rejected work; this deliberately bounds
spend without depending on delayed cost reconciliation. The gateway separately
maintains its existing project/request budget ledger and actual usage. Preparation
configuration is pinned after reservation, and retries use the same gateway
idempotency keys. Claude Code currently has zero virtual rates under the existing
subscription policy, so it is bounded by count, context and deadline rather than
financial accounting. Quota failures have explicit count/spend messages. A batch
that cannot reserve spend can be discarded without losing its frozen edits.

## Workspace

`ChangeRequests.tsx`, `change-requests.ts` and `change-requests.css` own the new UI;
`main.tsx` adds one mount and import. The selected Video scene, Lab chapter or Page
section has a written-request field. Save written requests persists the list;
Submit first drains autosaves, saves written requests and freezes the batch.
The review shows submitted direct edits and per-target AI field diffs, full item
JSON and an accept checkbox (unchecked means reject). Failed proposals cannot be
accepted. Save as revision, Approve, previews and storyboard controls remain.
There are no new dependencies or Tailwind styles.

## Verification

```sh
env -u PYTHONPATH uv run --locked --all-packages pytest tests/test_change_requests.py \
  tests/test_change_requests_integration.py tests/test_revision_rules.py \
  tests/test_planner_rules.py tests/test_planner_prompt.py tests/test_planner_assemble.py
pnpm test
pnpm lint
pnpm typecheck
pnpm --filter @menumotion/studio test:workspace
pnpm --filter @menumotion/studio test:lab-storyboard
pnpm --filter @menumotion/studio build:app
uv run --locked --all-packages ruff check .
uv run --locked --all-packages ruff format --check .
uv run --locked --all-packages mypy
```

In the lane sandbox, set `UV_CACHE_DIR=/tmp/menumotion-uv-cache` because the default
uv cache is read-only. Focused verification: **114 passed, 3 skipped**. Fifteen
new unit cases cover all three targets, off-target output, extra fields and
labels, source and column validation, invalid presets, numeric conflicts,
provider failure, bounded retrieval, mixed decisions, rejection identity and
quota boundaries. Three new integration cases use a real gateway with a fake
provider and skip without `MENUMOTION_INTEGRATION=1`. New request-state JavaScript
checks, the 14 existing workspace tests, nine lab storyboard tests and workspace
build pass. Ruff, format, mypy, root JS lint and root typecheck pass.

The full Python run stalls in the existing `test_api.py::test_health` TestClient
startup under this sandbox; it does not reach the new tests. The root JavaScript
suite reports an existing lab-science child-CLI failure (science.test.ts); its
separate package test reproduces two CLI/worker failures. These files are
unchanged. Run both full suites on the host before merge.

The lead must apply migration 024, run `make integration`, check the workspace
request/diff controls in a browser, and run the explicit real-model smoke:

```sh
make submit-changes-smoke
```

The smoke ingests a disposable T0 project with confirmed synthetic intake,
constructs local evidence, plans through `--provider claude-code`, submits a
direct scene edit plus one real page request, checks rejected item byte identity
and accepted target isolation, and removes the project. It never opens the
withheld scoring key. Its report is `.cache/submit-changes/live.json`. It is
written for the host and has **not** been run in the lane sandbox. No Docker,
Postgres, external API or model calls were made here. Scientific plan acceptance
and the existing partial Task 3.3 label gate remain unchanged.
