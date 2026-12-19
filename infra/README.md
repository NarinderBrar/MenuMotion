# Local development stack

Requirements: Docker Engine with Compose v2, plus the tools in the root README. Run commands from the repository root.

```sh
make stack-up
```

This builds the service image and a PostgreSQL image that starts directly as its unprivileged user, starts PostgreSQL and SeaweedFS, applies SQL migrations, creates the local reviewer profile and private bucket, starts the pipeline heartbeat and job-sweep loop, then starts the API. Compose waits for dependencies and reports health. The first build needs network access and can take several minutes.

| Service      | Host address            | Purpose                                                    |
| ------------ | ----------------------- | ---------------------------------------------------------- |
| Studio + API | `http://127.0.0.1:8000` | Profile page, profile/project APIs, `/docs`, health checks |
| PostgreSQL   | `127.0.0.1:5432`        | Database `menumotion`, user `menumotion`                   |
| SeaweedFS S3 | `http://127.0.0.1:9000` | Private bucket `menumotion-private`                        |
| Pipeline     | No published port       | Heartbeat and expired-job sweep                            |

Published ports bind to IPv4 loopback. The Studio bootstrap profile page shares
the API origin; no Studio port is published separately. API requests accept only
the explicit local hosts/ports and local API/Studio origins. Mutations require
`X-MenuMotion-Local-Request: 1`; foreign and duplicate browser headers are refused
before route/database work. See [the access boundary](../docs/subsystems/Local_Access_Boundary.md)
for the exact rules. The API leases jobs to the local HTTP worker, and the
pipeline sweeps expired work. The fixed synthetic probe and safe-ingest handlers execute. Synthetic ZIP/file uploads are now
available; offline parsing is available and automatic intake remains Task 2.7. See [the job system](../docs/subsystems/Local_Job_System.md).

Credentials in `compose.yaml` and `seaweedfs-s3.json` are public development defaults, solely for this local stack. Database password: `local-development-only`; S3 access key: `menumotion-local`; S3 secret: `local-development-only`. No anonymous S3 identity is configured. The internal SeaweedFS admin/filer ports are not published. The MinIO Python SDK speaks S3 to SeaweedFS; it does not require a MinIO server.

## Operations and verification

```sh
make stack-logs
make integration
make jobs-smoke
make db-migrate
make stack-down
```

Named volumes preserve the database and object store when services stop. Migrations run transactionally under a PostgreSQL advisory lock. Checksums reject edits to an applied migration; add a new numbered SQL file instead. Bootstrap can be repeated without overwriting the reviewer name or recreating a bucket.

`make integration` checks API readiness, actual loopback port bindings, migration
replay/upgrade while preserving the reviewer name, owner foreign-key constraints,
real profile persistence and foreign-write rejection, private object roundtrips
and anonymous-read denial. Core-model checks add transition guards, frozen
snapshots, cross-project reference rejection, artifact provenance, retryable
object cleanup and metadata cascades using synthetic projects. Queue checks add
transaction rollback, duplicate delivery, scoped tokens/URLs, lease expiry, retries,
deadlines, revision fencing, cancellation and result validation. It uses the documented local ports, cleans its own
temporary schema/object, and restores the reviewer setting. Run
`make studio-browser-check` separately for the real UI and hostile-page checks.

`make db-reset` **deletes this Compose project's database and object volumes**, then rebuilds a fresh stack. Use it only when you intend to discard this project's local data. It does not stop or remove containers belonging to other Compose projects.

The additive core-model migration preserves existing data. See
[Core_Data_Model.md](../docs/Core_Data_Model.md) for project routes, deletion
retries and the open D3 retention decision. These schema foundations do not
execute production adapters or publish releases. The synthetic worker protocol
is documented separately in [Local_Job_System.md](../docs/subsystems/Local_Job_System.md).

The [upload screen](../docs/subsystems/Local_Uploads.md) uses signed staging PUTs and
independent checksum/size verification. API scratch space is bounded at 512 MiB
to support its 250 MiB per-file cap; other core services retain their existing
scratch limits. Run `make upload-browser-check` for interruption/retry/reload
verification. This does not unpack archives or scan/parse files.

The separate [safe ingest image and worker](../docs/Safe_Ingest.md) use `runsc`,
no network/GPU/credentials, read-only inputs and bounded tmpfs output. Build its
public antivirus definitions explicitly with `make ingest-build`, then run
`make ingest-check` and `make ingest-smoke`. The API has no Docker socket; the
trusted host agent performs transfers and container orchestration.

The [CPU parser image](../docs/subsystems/Local_Parsing.md) has a separate locked dependency
and public-model environment. Run `make parser-build` to build/export its runtime
fingerprint, then `make stack-up` to copy that descriptor into the API image.
`make parser-unit-check`, `make parser-check` and `make parser-smoke` verify CSV
policy, the real offline PDF/audio models, anchored search and scoped cache reuse.
Models are downloaded only at explicit build; no provider credentials are used.

## CPU tools and gVisor

```sh
make cpu-build
sudo bash scripts/install-gvisor.sh
make cpu-smoke
```

The optional CPU target contains locked Manim, Matplotlib and Playwright dependencies, plus ffmpeg and Chromium from fixed Debian and Debian-security snapshots. It is separate from the default stack to keep API startup lightweight. Its smoke command creates a chart, a short Manim clip and a browser screenshot in temporary storage.

The installer follows the [official gVisor installation instructions](https://gvisor.dev/docs/user_guide/install/). It requires a Linux administrator, adds the official signed apt repository, installs `runsc`, merges its runtime registration into Docker's configuration, and reloads Docker. It is never run by setup or stack startup. Review the script before running it on another machine.

The CPU smoke service requires `runtime: runsc` and has no fallback. It runs without networking, credentials, GPU access or host file mounts, with a read-only root, temporary scratch space and CPU/memory/process limits. Chromium's internal sandbox is disabled inside this outer sandbox. This is a render-toolchain check. The separate safe-ingest image now supplies offline archive/content checks and malware scanning; semantic parsing and real manuscript acceptance remain pending.

See [Compose startup ordering](https://docs.docker.com/compose/how-tos/startup-order/) for the health and bootstrap completion gates used here.

## Verification on this workstation

On 2026-11-09, the core stack reached healthy status, nine API tests and four integration checks passed, database/object persistence survived a full shutdown/restart, and `make db-reset` recreated healthy services. The CPU image built and its trusted built-in smoke passed under the standard Docker runtime. After the user installed gVisor, the registered `runsc` runtime was confirmed and `make cpu-smoke` passed under gVisor with the configured isolation and resource limits. The CI workflow includes the core integration checks and a separate CPU/gVisor job, but has not been run remotely for this change.

Migration `009_intake.sql` adds local intake sessions, immutable intakes and
durable planning handoffs. See [Local_Intake.md](../docs/subsystems/Local_Intake.md) for the
partial Task 2.7 status and `make intake-check` / `make intake-browser-check`.

Migration `010_dashboard_events.sql` adds ordered per-project activity and
transactional state/job/upload event triggers. See
[Local_Dashboard.md](../docs/subsystems/Local_Dashboard.md) for streaming, polling and resume
checks. Existing migration files remain immutable once applied.

Migration `011_llm_gateway.sql` adds simulated gateway reservations, call audit,
cache and request lifecycle records. See
[Local_LLM_Gateway.md](../docs/subsystems/Local_LLM_Gateway.md); no provider is configured.

Migration `012_evidence_packs.sql` stores immutable local evidence previews and
stable item membership. See [Local_Evidence_Pack.md](../docs/subsystems/Local_Evidence_Pack.md)
for the partial acceptance status and offline gVisor media prototype.
