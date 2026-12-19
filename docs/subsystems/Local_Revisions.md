# Local revisions and concurrent draft saves

Task 3.4 is implemented locally for synthetic review projects. It adds autosave
history, immutable project/scene ancestry, stale-write responses with diffs, and
compare/restore APIs. Task 3.2 remains partial and Task 3.3 remains deferred. These
endpoints do not create an initial plan, approve science, start rendering or
change a published release. The storyboard editing UI belongs to Task 3.5.

## Draft preconditions and patches

`GET /v1/projects/{id}/draft` returns `base_revision`, `current_revision`, `version`,
`document`, `dirty` and `stale`. Before the first autosave, version zero is a
computed view of the existing frozen revision; this GET writes no rows.

Each mutation requires the local request header and an `Idempotency-Key` of
8–128 letters, digits, underscores or hyphens. Saves also require both the frozen
base revision and the latest draft version:

```http
PATCH /v1/projects/PROJECT_UUID/draft
X-MenuMotion-Local-Request: 1
Idempotency-Key: unique-autosave-key
Content-Type: application/json

{
  "base_revision": 1,
  "expected_version": 0,
  "patch": {"page": {"title": "Updated presentation title"}}
}
```

Object fields merge recursively. Arrays replace the whole array, and `null`
replaces a value rather than deleting a field. Only `storyboard`, `lab` and
`page` can be patched. Project identity, ancestry, evidence and the research
brief are protected. The full resulting `ProjectSpec` must validate, including
its evidence references. Nested scene/storyboard/lab/chapter/page and project
hashes are regenerated. JSON is bounded to 256 KiB and 32 nesting levels;
canonicalization rejects nonfinite numbers and unsafe numeric values.
Synthetic review projects must retain `synthetic_fixture` page status and
cannot relabel generated evidence, scenes or lab chapters as recorded data.

Every changed autosave appends an immutable `project_draft_versions` row. An
unchanged patch does not advance the version. Autosave does not advance the
frozen revision or invalidate its workers. Mutations lock the owned project
before reading the head, checking preconditions or inserting history, so two
writers with the same version cannot both succeed.

A stale request receives `409` with `detail.code: stale_draft`, the current draft
and a diff from its recorded expected version. For virtual version zero the
server reconstructs that base's projected draft. Invented/unavailable versions
are explicitly reported as unavailable, with a null diff. Diff paths escape
`~` and `/`, distinguish booleans from numbers and distinguish absent from null.
Derived hash changes are omitted; output retains at most 200 changes with the
total count and a truncation flag. The client must reload/reconcile explicitly;
the server never applies a stale patch over current work.

Idempotent retries return the original successful result, even after later
saves. They cannot rewind the current draft. Reusing a key for different work
returns `409`. The write and its immutable receipt commit atomically.

## Freeze, compare and restore

- `POST /v1/projects/{id}/revisions` freezes the draft using `base_revision` and
  `expected_version`. A changed draft creates the next revision (`201`), linked
  to the current frozen head. An unchanged draft returns that head (`200`) and
  adds no frozen revision.
- `GET /v1/projects/{id}/revisions` lists metadata, with `limit` (1–100) and
  `offset`. `GET /v1/projects/{id}/revisions/{number}` reads an owned, verified
  immutable snapshot.
- `GET /v1/projects/{id}/revision-comparisons?from_revision=1&to_revision=2`
  returns a bounded field diff between those owned snapshots.
- `POST /v1/projects/{id}/revisions/{number}/restore` takes the same preconditions.
  It copies the selected historical content into a **new** revision, with the
  current head as parent and `restored_from_revision` recorded. Existing rows
  remain untouched. A dirty draft causes `409` unless the request explicitly
  includes `discard_draft: true`; stale version/head preconditions still fail.

Freeze and restore reset the draft to a clean view of their new head and advance
its version. Changed or reintroduced scenes append their own version and scene
parent link; unchanged scenes reuse their existing content history. The existing
project revision trigger advances the worker fence. A result targeting an older
revision fails the existing attempt checks. Project state stays in storyboard
review, and no approval is created or inherited by this API.

Migration `014_revision_drafts.sql` adds draft history and request receipts,
project restore provenance and scene parent links. All foreign keys are scoped
to the project. Existing immutable revision guards remain in force, and draft
history/receipts also reject updates. Synthetic data is removed with its project;
no production retention decision is selected. D3 remains undecided.

Writes require an existing valid frozen plan and `storyboard_review` status.
The HTTP API cannot seed the first revision or advance an unplanned project to
review. A trusted future planner must perform its own acceptance checks before
creating that first snapshot. This preserves the open Task 3.2/3.3 gates.

## Local verification

```sh
make stack-up
make check
make integration
make revisions-smoke
```

Verified locally on 2026-11-10: **353 Python and 14 JavaScript tests passed**
(125 skips: 122 live integration cases and three optional DuckDB cases), and
all **122 integration tests passed** separately. Fourteen pure revision cases
cover patch restrictions, source binding, nested hashes, JSON bounds and diff
semantics. Eleven new database/API cases cover a real simultaneous-save race,
lost acknowledgements, idempotency conflicts, stale history diffs, immutable
ancestry, explicit dirty-draft restore, no-op freezes, worker fencing, ownership,
workflow gates, preserved synthetic classification and the local Host/Origin boundary.

The real HTTP smoke passed autosave, retry, `409` stale-save diff, freeze,
compare and restore-as-revision-3, then removed its project. It uses a trusted
synthetic contract fixture to seed review state solely for the concurrency
exercise. It does not establish planner or scientific acceptance. Its result
is saved at `.cache/revisions/live-http.json`. No model/provider calls or paid
services were used. CI remains disabled at the user's request.
