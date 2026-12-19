# Local core data model

Task 2.2 is partial as of 2026-11-09. Its schema, state constraints, artifact
storage and deletion mechanism are verified locally with synthetic data. The
user explicitly left D3 undecided, so retention policy and overall acceptance
remain open. No automatic expiry runs; this is not agreement to indefinite
retention. Real manuscripts remain deferred.

## Persistence and API

`infra/migrations/003_core_model.sql` extends the existing fixed local user and
owned projects with all twenty architecture §12 core tables, plus artifact
parent edges. It is additive and preserves existing reviewer/project records.
Applied migrations are checksum protected; changes require a new migration.

Composite foreign keys keep references within a project. Frozen input snapshots,
project revisions, scene revisions and candidates require new rows for changes.
SHA-256 fields require the `sha256:` prefix and 64 lowercase hexadecimal digits.
These structural checks do not validate scientific claims or recompute every
snapshot/spec hash. Costs use integer microdollars.

The API uses the fixed server-side owner from the local profile:

| Route                             | Behavior                                                               |
| --------------------------------- | ---------------------------------------------------------------------- |
| `POST /v1/projects`               | Create from a trimmed title of 1–200 characters; extra fields rejected |
| `GET /v1/projects`                | List owned projects, with limit 1–100 and nonnegative offset           |
| `GET /v1/projects/{id}`           | Read one owned project                                                 |
| `GET /v1/projects/{id}/artifacts` | List owned artifact metadata; no download URL                          |
| `DELETE /v1/projects/{id}`        | Retryable cleanup, returning 204 once absent                           |

All routes inherit the [local access boundary](subsystems/Local_Access_Boundary.md).
Mutations require `X-MenuMotion-Local-Request: 1`; API responses use `no-store`.
Creation does not yet implement an idempotency key. There is no HTTP state
transition, publication or artifact-upload shortcut. The Studio currently has
only its profile page; the project dashboard is later work.

## State constraints

PostgreSQL triggers enforce these project transitions, including direct SQL:

| Current state     | Next state                      |
| ----------------- | ------------------------------- |
| created           | ingesting                       |
| ingesting         | needs_input, planning           |
| needs_input       | ingesting                       |
| planning          | needs_input, storyboard_review  |
| storyboard_review | planning, generating            |
| generating        | storyboard_review, final_review |
| final_review      | storyboard_review               |
| Any state         | deleting                        |

Projects start in `created`. `deleting` cannot return to a working state; a
database delete requires recorded deletion intent. Project identity/owner are
immutable, and the synthetic-fixture flag cannot be removed once set.

Release state remains independent of draft/project state:

| Current state | Next state    |
| ------------- | ------------- |
| building      | ready, failed |
| ready         | live, failed  |
| live          | unpublished   |
| unpublished   | live          |

Releases start in `building`; their identity is immutable and manifests freeze
after building. Only one release per project may be current, and it must be live.
Live releases cannot be deleted; fixture releases cannot go live. These are
structural guards, not a publication authorization service. Approval validation and full revision mutation protocols remain later work.
The synthetic queue, leases and fencing are described in
[Local_Job_System.md](subsystems/Local_Job_System.md).

## Content-addressed artifacts

The trusted producer method computes SHA-256 from bytes and stores objects at
`projects/{project UUID}/objects/{64-character hash}` in the private local bucket.
Deduplication is per project: identical bytes in another project have a separate
object, so deleting one project cannot remove another project's data.

Metadata records MIME type, size, original/derived kind, private/public
classification, producer, tool versions and same-project parent artifacts.
Originals must be private. Reusing content with different provenance or
classification is refused rather than silently changing metadata. Artifact
identity/provenance fields are immutable; parent equality is checked on producer
retries. The producer holds the project lock while recording metadata and
writing the object. This is a trusted internal path, not untrusted file ingest.

Public classification is metadata only: the bucket remains private and anonymous
reads remain denied. No release upload or public serving is implemented here.

## Retryable deletion

1. Lock the owned project. Refuse with 409 while a live release, queued/leased
   job, pending upload or running generation remains.
2. Commit `deleting` before contacting object storage. Child inserts/updates take
   a project share lock and refuse writes once deleting, serializing them against
   this intent. The trusted artifact producer uses the project lock too.
3. Lock again and remove up to 1,000 objects under the exact project prefix,
   including objects left by a successful write with a lost acknowledgement or
   rolled-back metadata transaction.
4. Confirm the prefix is empty before deleting the project and cascading its
   metadata. Storage errors or remaining objects return 503 and leave durable
   deletion intent; repeat the same DELETE to continue. Repeating after success
   returns 204.

The mechanism covers current local database rows and project-prefixed S3 objects.
It does not establish expiry periods, backup erasure, regional storage or public
cache removal. The local synthetic worker now adds a transfer-expiry hold (see
[Local_Job_System.md](subsystems/Local_Job_System.md)). Future worker and presigned-transfer
implementations must stop external writers before cleanup; current active-record checks do not implement
process cancellation. Large projects need repeated calls at the cleanup budget;
there is no background deletion scheduler yet.

## Verification

`make check` passed 14 JavaScript and 190 Python tests, with 26 live tests skipped.
`make integration` passed all 26 against local PostgreSQL and SeaweedFS, including
19 new core-model cases. The new cases use temporary database schemas and unique
synthetic project prefixes, then remove only their own test data.

Coverage includes illegal transitions, immutable snapshots/manifests, fixture
release rejection, cross-project references, provenance/deduplication, private
objects, active-work deletion refusal, child-write locking, lost upload
acknowledgement, storage-failure retry, orphan cleanup, complete metadata cascades
and the 1,000-object cleanup budget. Sixteen unit cases cover API ownership,
validation, pagination, safe errors and foreign-origin rejection. The existing
Starlette TestClient deprecation warning remains.

The rebuilt running API also passed a synthetic create/read/artifact-list/delete/
repeated-delete check, recorded locally in `.cache/core-model/live-api.json`.
That synthetic project was removed. No real manuscript, provider call or public
release was used. These are local results; remote CI status is not asserted.
