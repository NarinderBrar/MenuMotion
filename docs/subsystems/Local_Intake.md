# Local intake and exceptions

Task 2.7 is **partial**. Local validation, corrections and a frozen planning
handoff work with synthetic inputs. Semantic LLM triage and actual planner
execution remain pending. T0 does **not** yet meet automatic acceptance at 100%.
D3 remains undecided; use synthetic data only. No provider is configured or called.

## Use

1. Build the local ingest/parser images as described in [Safe_Ingest.md](../Safe_Ingest.md)
   and [Local_Parsing.md](Local_Parsing.md), then run `make stack-up`.
2. Open <http://127.0.0.1:8000/upload>. Put related files in **one ZIP**;
   separate uploads do not form a combined intake. Include a manuscript PDF and
   one Markdown/text instructions file with `## Video` and `## Lab` sections
   (`## Video instructions` / `## Lab instructions` also work).
3. After checksum verification, choose **Check inputs**. The API queues safe
   ingest; accepted ingest automatically queues parsing. Parser completion
   automatically evaluates the active intake. Existing local host workers must
   service both project-scoped `ingest` and `cpu` sessions (see the worker command
   in [Local_Job_System.md](Local_Job_System.md)); the API does not start a host
   Docker process itself.
4. The intake screen shows issue links, role and evidence choices, CSV samples,
   numeric units/ranges/nulls, metadata, Video/Lab instructions and any transcript.
   Saving corrections reevaluates blockers. Text needing a new file, such as a
   scanned PDF without extractable text, currently requires a corrected upload in
   a new project. An existing accepted text file can instead be assigned the
   instructions role. Replacing the active upload in the same project is pending.
5. Once there are no blocking issues, the API atomically saves an immutable
   intake, creates one durable planning request and moves the project to
   `planning`. The screen explicitly reports that storyboard generation is still
   pending. There is no extra acceptance button for an already clean intake.

Audience and Lab preferences come from the verified upload. An explicit
`Target video: 125 s` declaration in Video instructions overrides the upload's
length within the supported 60–480 second range. Both instruction sections are
required. Arbitrary prose cannot bypass validation, gates or the stored-code
policy. This is a bounded local rule set, not semantic comprehension of prose.

## Rules and limitations

- Accepted CSVs, images, audio and stored Python have structural roles. The exact
  basenames `manuscript.pdf`/`paper.pdf`, `instructions.md`/`.txt` and
  `references.md`/`.txt` have local role rules. Other PDF/text roles require input.
- A declaration such as “supplied synthetic/model-output CSVs” explicitly labels
  datasets as model output. Ambiguous provenance, including figure labels, stays
  blocking. The current fixture-only boundary refuses `recorded_data` labels for
  synthetic sources. It does not establish any real-data provenance.
- Parser confirmation blockers remain blocking unless a compatible correction
  addresses their exact field. Numeric unit corrections name the source column;
  use `1` for dimensionless. A blank unit cannot clear a blocker. Warnings such as
  negative values stay visible and do not automatically imply invalid physics.
- WAV transcripts require nonempty text and explicit review. Editing the
  transcript does not rewrite or realign the original automatic word timestamps.
  The original transcript, timestamps and source profile remain intact.
- Instructions are source data. No uploaded Python, instruction text or embedded
  HTML executes. Browser text uses DOM text/value APIs under the existing strict
  same-origin CSP; only the upload page can contact loopback S3.
- The global D3 decision, real-paper calibration, OCR, semantic role triage,
  replacement-upload workflow and planner implementation remain open.

## API and persistence

- `POST /v1/projects/{id}/intake` with `{"upload_id":"..."}` starts one intake
  from an owned verified upload. Repeating it returns the existing session,
  including after freezing. A different upload or project revision returns 409.
- `GET /v1/projects/{id}/intake` reads status, report, saved corrections, relevant
  jobs and any planning handoff. Reading does not mutate or freeze the intake.
- `PATCH /v1/projects/{id}/intake` accepts the current integer `revision` and a
  complete `corrections` object. `sources` maps source IDs to optional `role`,
  `evidence_label`, `units`, `transcript` and `transcript_reviewed` fields; optional
  `video`/`lab` override instruction sections. Unknown fields, foreign sources,
  incompatible roles or unknown numeric columns are rejected. Stale saves return
  409; the browser preserves the typed text until the author reloads.

Migration `009_intake.sql` adds editable `intake_sessions`, immutable
`frozen_intakes`, and `planning_requests`. The frozen document binds the input
snapshot, project job revision, intake revision, source hashes and exact parser
profile IDs. Corrections preserve immutable parser evidence and their own user
provenance. It is private PostgreSQL data, deleted with the project; no automatic
retention policy is selected.

Writes lock the owned project first, serialize edits with worker completion and
check the project revision. Final freeze, state transition, event and handoff
commit in one transaction. Frozen intake edits are refused. Child-write guards
serialize against deletion intent; foreign keys keep snapshots and handoffs
within their project. Planning requests are explicitly `awaiting_implementation`,
not leased jobs that could falsely report a generated storyboard.

## Verification

```sh
make check
make integration
make intake-check
make intake-browser-check
```

`make intake-smoke` runs the same real-worker API flow without a browser.
`intake-check` audits T0/T3/T13 against actual parser reports and exact ZIP/source
hashes, without using the answer key to classify inputs. Matching existing parser
evidence is reused; missing reports are produced offline under gVisor. Evidence
is written under `.cache/intake/`; the live worker/browser fixture is removed.

Verified locally on 2026-11-10:

- 14 intake unit tests: required sections/files, unit corrections, ambiguous roles,
  evidence labels, transcript review, invalid corrections and injection prose.
- Six PostgreSQL integration cases: immutable handoff, unit correction without
  reparsing, missing instructions, stale edits, foreign sources/owners, deletion
  intent and a single scoped parse request.
- Real local ZIP → gVisor ingest → gVisor CPU parsing → missing-unit exception →
  corrected/frozen intake → durable planning handoff. Parser evidence stayed
  unchanged; repeated start and reload retained the same handoff.
- Chrome 157 headless on Linux: issue link focuses its field, a stale save keeps
  typed corrections, author HTML remains text, the page fits a 390px viewport,
  and the frozen form stays disabled after reload. No Safari claim.

The actual fixture audit leaves T0 blocked on eight missing-unit reports, one
unit conflict and ten figure evidence labels. T3 remains blocked on its `speed`
unit (plus other ambiguities). T13 was parsed offline without an instructions
file and remains blocked on that missing file and sections. This verifies
conservative stopping behavior; it does **not** establish the T0 automatic
acceptance done-when. Existing T0/T3 parser reports were reused only after
runtime, file inventory and every source hash matched; T13 was parsed afresh.

The full local suite passed 14 JavaScript and 275 Python tests (79 skips: 76 live
integration cases plus three optional DuckDB cases); all 76 integration tests
passed separately. GitHub Actions remains disabled at the user's request.
