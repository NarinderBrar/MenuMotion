# Local safe ingest

Task 2.5 adds an offline gVisor ingest handler for verified synthetic uploads.
D3 remains undecided; real manuscripts remain deferred. Uploaded Python follows
the plan's D6 default: stored as data, never executed. This implements that
default without recording a new user decision or scientific approval.

## Run locally

```sh
make stack-up
make ingest-build
make ingest-check
make ingest-smoke
```

`ingest-build` builds a separate image from a digest-pinned Python base and fixed
Debian package snapshots. It installs ClamAV, libmagic/file and Poppler pdfinfo.
Public antivirus definitions are downloaded and vendor-verified during this
explicit build. A UTC date build argument refreshes that layer on a subsequent
day. Ingest itself has no network and never updates definitions. Scanning refuses
an unknown database date or definitions older than seven days. The verified local
build used ClamAV 1.4.6 with daily database 28178, main 63 and bytecode 339.

The local Docker daemon must already have `runsc`. The runner refuses a missing
gVisor runtime or missing local image; it never falls back to the standard
runtime or pulls an image during execution. There is no Cloudflare, rented GPU,
AI-provider setup or paid API call.

## Queue and worker boundary

`POST /v1/uploads/{upload_id}/ingest` requires an owned, verified fixture upload.
It transactionally enqueues one `safe_ingest` job in the `ingest` pool and starts
an initial project's `ingesting` state. Repeating the request reuses that upload's
job. Start the host agent with an owner-issued project/ingest-pool session token
in `MENUMOTION_WORKER_TOKEN`; `python -m menumotion_agent.main --once` handles one job.
The agent requires local Docker access. The API container gets no Docker socket.

The worker downloads verified original bytes through an exact-key, short-lived
URL and rechecks their size/hash. Its job/attempt token stays outside the parser.
The parser receives a read-only input mount, a plain filename request, and bounded
temporary filesystems. It has no database, object-store or provider credentials.
Docker inspection checks runtime, network, non-root user, read-only root,
absence of GPU/device requests and credential environment names.

The sandbox uses two CPUs, 2 GiB memory, 128 processes, 64 MiB `/tmp` and a
1,088 MiB `/output` tmpfs. Its root is read-only, capabilities are dropped and
privilege escalation is disabled. There is no writable host output mount, GPU,
network, host socket or provider access. An internal 180-second timeout bounds
the container even if its host agent is killed.

The parser briefly keeps its output tmpfs alive for collection. The host copies
only a bounded report and flat SHA-256-named files, refuses symlinks and size
mismatches, then acknowledges collection and removes the container. Heartbeat
refusal, cancellation, timeout or failure also removes it. A host SIGKILL can
leave copied scratch files until operational cleanup; it cannot leave an
indefinitely running parser. Normal completion/failure cleans the worker's
scratch directory. General crash-scratch retention remains part of the open
operations/D3 work.

## Archive and content policy

ZIP handling uses central-directory preflight and chunked reads. Source names
remain metadata; extraction writes flat hash-named files rather than user paths.

| Check            | Current policy                                                                                                                    |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| Raw file/archive | At most 250 MiB                                                                                                                   |
| Expanded data    | At most 1 GiB, enforced while reading                                                                                             |
| Entries          | At most 200 files and 400 total directory/file entries                                                                            |
| Compression      | Stored/deflated only, expansion ratio at most 100 per entry                                                                       |
| Paths            | Reject traversal, absolute/drive/backslash paths, control characters, duplicates and file/directory collisions; normalize Unicode |
| Member types     | Reject links and special files                                                                                                    |
| Archives         | Reject encrypted entries, nested archives, invalid headers/CRC and mismatched expanded sizes                                      |
| CSV              | At most 50 MiB                                                                                                                    |
| PDF              | Content identification and bounded pdfinfo preflight; at most 100 pages                                                           |
| Code             | UTF-8 Python source is stored-only; no import, subprocess execution or model invocation                                           |

Libmagic checks content against the accepted filename type. UTF-8 text is checked
in chunks and rejects NULs; nested archive signatures are also rejected when
renamed. PDFs, PNG/JPEG and WAV must identify as the appropriate content type.
This is file intake validation, not scientific parsing or a guarantee that a
format has no parser vulnerabilities. The separate [offline parser](subsystems/Local_Parsing.md) now provides PDF extraction, CSV
profiling and speech transcription. Scientific roles and intake review remain
Task 2.7 onward.

ClamAV scans extracted accepted files inside gVisor with bounded scan size,
recursion, file count and runtime. Scanner errors and exceeded limits fail
closed. Raw ZIP bytes stay private; they are not interpreted by the API. A clean
scan records the engine/database version, rather than asserting universal
malware absence.

## Promotion and snapshots

The worker registers a bounded manifest and requests exact-key staging PUTs for
its declared hashes. It rehashes sandbox files before transfer. Internal API
routes check the current attempt, lease, deadline and project revision; the
server independently streams, sizes and hashes each staged output into temporary
storage before copying its checked bytes to a private content-addressed object.
The API never unpacks the uploaded archive or executes model source.

After all outputs verify, one transaction freezes an `input_snapshots` manifest,
creates same-project `source_items`, and marks the attempt/job successful. The
snapshot records input hash, source paths/hashes/sizes, validated MIME metadata,
artifact references, scan version and stored-only code policy. Code gets the
`stored_code` role; other sources stay `unclassified` for later intake work.
`007_safe_ingest.sql` adds registered manifests and one immutable snapshot per
upload. Failed or cancelled attempts cannot freeze partial input; object writes
left by rollback remain in the project prefix for deletion cleanup.

Policy rejection is terminal and puts an ingesting project in `needs_input`.
Operational tool/database failures follow bounded job retries. No snapshot is
created for rejected inputs. `GET /v1/uploads/{id}/snapshot` returns an owned
accepted snapshot or 404. Uploading itself does not automatically invoke ingest;
the endpoint/worker path is available, while automatic intake and dashboard
controls remain later tasks. No planning or rendering is started here.

## Evidence

- `make check`: 14 JavaScript and 250 Python tests passed; 65 live tests skipped.
- `make integration`: all 65 passed, including five synthetic ingest persistence,
  corruption, immutability, cancellation and rejection cases in isolated schemas.
- `make ingest-check`: T0 accepted; all six T1 archive attacks rejected for their
  expected reasons; T9 accepted with Python stored and no execution marker.
  The harmless EICAR canary is rejected by real ClamAV, and a synthetic 101-page
  PDF is rejected at the page cap.
- `make ingest-smoke`: real owner enqueue, scoped HTTP worker transfers, gVisor
  scan, frozen code source and traversal rejection without a snapshot. Its own
  fixture project/objects are removed after transfer holds expire.

Local reports are `.cache/ingest/fixture-results.json` and
`.cache/ingest/live-worker.json`. Per-case inspection records the executed image
ID, actual runtime, network, mounts and resource settings. Antivirus signature
refresh changes the image identity deliberately. Maximum-size throughput has
not been benchmarked. The existing TestClient deprecation warning remains.
GitHub Actions stays disabled; these are local results.
