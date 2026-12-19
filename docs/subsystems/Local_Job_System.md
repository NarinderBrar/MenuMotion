# Local job system

Tasks 2.5/2.6 now add the [safe-ingest](../Safe_Ingest.md) and
[offline parsing](Local_Parsing.md) handlers alongside the probe.
The Task 2.3 queue and worker protocol were implemented and verified locally with a
fixed synthetic probe. Scientific parsing, rendering adapters and publication
remain later tasks. D3 is undecided; this work does not authorize real manuscripts.

## Transactions, leases and retries

Additive migrations `004_job_queue.sql` and `005_worker_session_scope.sql` extend
the core tables. They have been applied to the local stack without resetting
volumes. Applied migrations must remain unchanged.

`Queue.enqueue(connection, ...)` uses the caller's PostgreSQL transaction, so a
requested project state change and its job either both commit or both roll back.
A project-scoped idempotency key returns the original job for the same spec,
pool, retry limit and timeout, and rejects conflicting reuse. Only fixture
projects can currently enqueue the fixed `synthetic_probe` kind. There is no
public arbitrary-command or workflow-state enqueue endpoint.

Leasing takes a project lock before its job lock and uses `FOR UPDATE SKIP LOCKED`
for ready work in the requested pool. This avoids lock-order inversion with
project deletion and serializes mutations within a project. A new attempt gets
its own UUID, token and staging key. Worker heartbeats renew a 30-second lease;
they cannot revive an expired lease or token. A live heartbeat also renews the
attempt token for up to five minutes, capped by the job deadline. This permits
long compositions while retaining the 30-second lease and revision fencing.
A fresh attempt is needed after its token expires.

The pipeline sweeps every five seconds. Expired leases retry with exponential
backoff (`min(60, 2**attempt_count)` seconds), up to the configured attempt limit
(default 3, allowed 1–5). Jobs have a deadline (default 300 seconds, allowed
1–3,600). Deadlines stop retries. A new project revision advances the persisted
revision fence; queued/leased work for an older revision is cancelled by the
sweep, and its heartbeats/completion are refused immediately.

Every worker mutation checks the token, current attempt ID, live lease, token
expiry, job deadline and target revision under locks. Result completion checks
again after external storage I/O using the wall clock. A stale, cancelled or
already completed attempt cannot attach an artifact or advance the job. A lost
success response can be resolved by reading the owner job list; repeated
completion is refused with 409 rather than creating another result.

## Worker API and file transfer

All routes inherit the loopback Host/Origin boundary and mutation marker
`X-MenuMotion-Local-Request: 1`. Both `/v1/` and `/internal/` responses use `no-store`.

| Route                                      | Permission and behavior                                                                                      |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------ |
| `POST /v1/worker-sessions`                 | Local owner supplies fixture `project_id` and pool; receives a five-minute claim token for that project/pool |
| `GET /v1/projects/{id}/jobs`               | Owner job summary, at most 100 newest rows; no tokens                                                        |
| `POST /v1/projects/{id}/jobs/{job}/cancel` | Owner cancellation; repeated/terminal cancellation is harmless                                               |
| `POST /internal/lease`                     | Claim bearer token; one job or JSON null, with a new attempt bearer token                                    |
| `POST /internal/jobs/{job}/heartbeat`      | Attempt token; renew the lease                                                                               |
| `POST /internal/jobs/{job}/transfers`      | Attempt token; exact-key presigned input GET and staging PUT URLs                                            |
| `POST /internal/jobs/{job}/complete`       | Attempt token and output SHA-256; validate and commit result                                                 |
| `POST /internal/jobs/{job}/fail`           | Attempt token; fail attempt and retry within bounds                                                          |

Only token digests are stored. A worker holds neither database nor S3 credentials.
The owner issues its project/pool claim capability; subsequent operations require
the separate job/attempt capability. Internal trusted Python callers can create
unscoped pool sessions for queue tests; the HTTP route always requires a project.
No remote worker access or provider setup is enabled.

Transfer URLs last 15 seconds and use the host-visible `127.0.0.1:9000` endpoint.
The agent refuses redirects and other transfer origins. Inputs must belong to
the same project. Each attempt writes only
`projects/{project}/attempts/{job}/{attempt}/output.json`; no worker can choose a
final artifact key. URLs are refreshed after adapter execution.

The API reads at most 65,537 bytes, accepts results no larger than 65,536 bytes,
checks SHA-256 and verifies the exact expected probe JSON. Only then does it copy
bytes to the project's content-addressed key and attach private artifact metadata,
including its input parent. Storage failure rolls back the job/metadata change;
orphaned objects stay inside the project prefix for cleanup. Presence of an
uploaded object alone never advances work.

Issuing transfer URLs records a 30-second deletion hold. Deletion refuses active
jobs and this hold, including after cancellation or success. This covers the
fixed local worker's 15-second URLs and five-second transfer timeout with margin.
General remote transfers, large uploads and arbitrary long-lived writers need
explicit teardown/reconciliation before extending this mechanism. No retention
period, automatic project expiry or backup policy has been selected.

## Fixed adapter and cancellation

`python -m menumotion_agent.main` leases and runs work; `--once` processes at most one
job. Its claim token comes from `MENUMOTION_WORKER_TOKEN`. This section describes the initial fixed Python synthetic probe, with text, a 0–20 second delay
and an optional synthetic input artifact. Input downloads are capped at 1 MiB;
the local adapter has a 30-second execution limit.

The adapter receives local scratch paths and a minimal environment without worker,
database or object-store credentials. It runs in its own process group. The agent
checks its lease approximately every second; cancellation, heartbeat refusal,
shutdown or a local deadline causes group termination, escalating to SIGKILL.
Completed artifacts remain reusable when cancellation arrives after success.
There is no dependent-job scheduler yet, so completion cannot silently enqueue
more work after cancellation.

This trusted probe subprocess is not the untrusted ingest sandbox. Task 2.5 adds
that boundary. A SIGKILL of the agent itself cannot execute its cleanup handler;
leases and fencing recover the queue, while the live smoke explicitly removes the
orphaned synthetic adapter. Production worker/container teardown must handle this
before running real adapters. Long render/chunk handlers and generic scientific
result validation are later adapter work.

## Local verification

```sh
make stack-up
make check
make integration
make jobs-smoke
```

On 2026-11-09:

- `make check`: 14 JavaScript and 204 Python checks passed; 49 live tests skipped.
- `make integration`: all 49 passed, including 23 new queue cases using isolated
  schemas and synthetic object prefixes.
- Fourteen worker/API unit cases verify credential stripping, a surviving child
  process group, heartbeat refusal, deadlines, protocol handling and safe errors.
- `make jobs-smoke` passed the running API/S3 download–run–upload–commit path,
  HTTP cancellation (1.038 seconds) and recovery after killing an actual worker.
  The kill test injects past lease expiry and advances backoff in its own fixture;
  it does not measure the normal 30-second lease plus sweep/backoff delay.

The smoke waits for its transfer hold, removes its own project/objects/session,
and records `.cache/jobs/live-worker.json`. It does not change the reviewer
setting. The existing Starlette TestClient deprecation warning remains.
GitHub Actions is disabled at the user's request; these are local results.

[Local intake](Local_Intake.md) can chain safe ingest and parsing in their
completion transactions. It records a separate durable planning request once
inputs are clear. The planner is pending; these requests are explicitly
`awaiting_implementation` and are not synthetic worker jobs.

[Dashboard activity](Local_Dashboard.md) now records job status changes in the
same transaction as queue mutations. Project-scoped SSE and polling share the
same persisted sequence; token/URL refreshes and heartbeats do not create events.

The [local gateway](Local_LLM_Gateway.md) uses a separate synchronous request
lifecycle and durable virtual budget reservations. It is not a worker job or a
planner implementation. Active requests block deletion; explicit recovery
conservatively settles expired reservations and fences late output.
