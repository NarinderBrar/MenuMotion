# Local dashboard and resumable activity

Task 2.8 provides project cards, resume links, a persisted project event stream,
and a polling fallback. Everything runs against the existing local stack. D3
remains undecided; use synthetic inputs. Task 2.7 remains partial and the planner
is not implemented.

Open <http://127.0.0.1:8000/projects>. The reviewer profile and upload page
link to the dashboard. Cards show stage, upload counts, latest job status and
attempts. Frozen intake cards explicitly say planner implementation is pending.

## Resume and live updates

- Cards refresh every five seconds, including creation and deletion. Pages contain
  up to 20 cards. Select **View activity** to follow one project; one stream avoids
  exhausting the browser's HTTP connection limit with a stream for every card.
- **Resume upload** restores the owned project and upload metadata from the API,
  even after browser storage is cleared. Reselect a pending file to retry the
  same upload with its original checksum, size and preferences. Verified files
  offer **Check inputs** without retransferring their bytes. A retry cannot change
  the declared file; a cancelled upload requires a new request.
- **Resume intake** returns to its exception screen. Frozen intakes offer **View
  intake**, which shows the durable planning handoff rather than claiming that
  storyboard generation has started. Other unimplemented stages expose activity.
- The selected project's native `EventSource` receives persisted events. On an
  interrupted connection it reconnects with `Last-Event-ID`. After repeated errors
  or six seconds without connection, the UI polls the same log every three
  seconds. **Retry live updates** resumes streaming from the current cursor.
- Activity keeps the most recent 50 entries visible. Older persisted entries can
  be retrieved with the paginated API. Reopening/reloading a project replays its
  log; duplicate IDs are ignored. IDs remain strings and comparisons use `BigInt`
  to preserve PostgreSQL integer precision.

## API

- `GET /v1/dashboard?limit=20&offset=0`: owned cards with stage, upload counts,
  latest job, intake status and a supported resume URL; maximum page size 50.
- `GET /v1/projects/{id}/events?after=0`: up to 100 persisted records with
  `next_cursor` and `has_more`. Drain pages until `has_more` is false. Empty pages
  retain the supplied cursor, so events written afterwards are still retrieved.
- `GET /v1/projects/{id}/events/stream?after=0`: native FastAPI SSE. Data frames
  use `event: activity`, an integer-string `id`, and JSON containing that same ID,
  event type, safe payload and timestamp. A single `Last-Event-ID` header takes
  precedence over the initial URL cursor on reconnect. Keepalive comments and a
  two-second reconnection interval are sent without changing the cursor.
- `POST /v1/uploads/{id}/retry`: refresh the original owned upload ticket.
  Server-held retry metadata is reused; no idempotency key, credentials or object
  key is exposed by the dashboard.

Malformed, negative, duplicate-header or overflowing event cursors are refused;
IDs ahead of the project's watermark return 409. Non-owned or unavailable
projects return 404. Every stream batch rechecks ownership. A project becoming
unavailable during streaming sends an ID-less `unavailable` control frame and
closes. If database access fails, an ID-less `retry` control frame allows fallback
without advancing past an unseen event. Data is `no-store` under the existing
loopback Host/Origin boundary. The dashboard uses same-origin CSP; the S3
exception remains limited to the upload page.

## Durable ordering and boundaries

Migration `010_dashboard_events.sql` adds a per-project counter and unique event
sequence. Existing events are numbered in their historical insertion order.
Future event inserts advance the counter while holding the project's row lock
in the same transaction as the event and state mutation. Rollback rolls back both.
A competing writer cannot publish a later cursor while an earlier project write
is uncommitted. The old global identity column remains internal: sequence
allocation alone would not establish commit order across transactions.

Triggers record project creation/stage changes, upload creation/status changes
and job enqueue/lease/retry/completion/cancellation in PostgreSQL. Existing intake
events use the same sequence. Lease heartbeats and refreshed signed URLs do not
create activity rows. Events contain statuses and identities, not worker tokens,
job specifications, file contents or signed URLs. Event updates are immutable.

Streams read bounded batches, then release the database connection before
waiting or yielding. A slow or disconnected browser does not hold a project lock
or idle database transaction. Deletion intent makes activity unavailable; final
project deletion removes its event history with the existing cascade. This does
not select a retention policy or preserve deleted project data. Cross-project
ordering, percentage-based render progress, previews and downloads from future
production adapters are outside this slice.

## Local verification

```sh
make stack-up
make check
make integration
make dashboard-browser-check
make upload-browser-check
```

The new integration cases use isolated PostgreSQL schemas and synthetic object
prefixes. They cover rollback and competing writers, more than one replay page,
owner/deletion boundaries, safe event payloads, upload ticket identity and actual
HTTP SSE disconnect/reconnect with `Last-Event-ID` taking precedence over the URL
cursor. Polling returns the same records as streaming.

The Chromium smoke injects EOF into the initial SSE response after two actual
persisted records, then passes reconnection to the real API. It checks the
browser's native `Last-Event-ID`, replay without missing/duplicate activity,
stage cards, escaped titles, polling with `EventSource` unavailable, mobile
layout and upload resume after clearing browser storage. It removes only its
synthetic projects. Evidence is under `.cache/dashboard/`. This is a Linux
Chromium check; it makes no new Safari claim. GitHub Actions remains disabled at
the user's request.

Verified locally on 2026-11-10: `make check` passed 14 JavaScript and 284 Python
tests (84 skips: 81 live integration cases and three optional DuckDB cases).
All 81 integration tests passed separately. Chrome 157 on Linux passed the
reconnect, polling and resume smoke and the existing upload regression. CDP's
wire trace confirmed `Last-Event-ID: 2` and frames 1–5 across the two connections,
with frames 3–5 arriving only on reconnect. Playwright's route-level request view
does not expose that browser-added header, so the smoke asserts the wire trace.
Both smokes removed their synthetic fixtures. This completes Task 2.8's local
done-when; it does not complete the outstanding Task 2.7 acceptance gate.
