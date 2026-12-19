# Local Adapter SDK (Task 4.1)

The SDK in `menumotion_agent.adapters.sdk` defines `Adapter`, `TemplateDef`, `Chunk`,
`OutputFile`, `RenderResult`, `catalog_entries(adapters)` and
`cache_key(spec, chunk, adapter_version)`. It reuses the strict shared render,
artifact, issue, estimate and check contracts. Chunk ranges are zero-based with an
exclusive end. Catalogs list only renderable templates, with representative time
and description, closed parameter schema, data binding and allowed labels. The
planner's video catalog is generated from the registered Manim, Matplotlib and
Blender adapters. Lab capability entries remain separately maintained.

Cache identity uses the shared canonical hash over the complete RenderSpec,
including adapter name/exact version, template, params, inputs, results reference,
quality, resolution, alpha, seed, timing and chunk range. Parameter key order does
not matter. Input names remain significant. Transport job/attempt IDs are excluded.

`ReferenceAdapter` implements `reference_card@1` under the existing `compositor`
adapter name. It produces deterministic solid-colour PNGs with a frame-index blue
channel using only struct/zlib. Its exact version is the reference/SDK/harness source hash. Runtime library versions (Python, zlib) differ between the host that computes cache keys and the sandbox image, so they are recorded per render in `tool_versions` instead (a live run found the earlier zlib-in-version design rejected every spec).
It accepts illustration only in the catalog, up to 60 frames and 512×512, optional
alpha, and a single integer RGB `colour`. It rejects external inputs and results
bindings. `menumotion_api.render_jobs.reference_spec()` provides a small example.

`POST /v1/projects/{id}/render-chunks` accepts a Chunk, checks local ownership and
fixture status, and calls `enqueue_render`. A miss creates an idempotent
`render_chunk` job on pool `cpu`. A hit returns `cache_hit`, the stored artifact ID,
and result without enqueueing. Jobs in the same project/revision deduplicate while
queued; completed chunks also reuse across revisions. Failed jobs retain the
queue's existing retry/deadline behavior.

The agent obtains scoped transfer capabilities, writes the request and runs
`menumotion-render:local` through the existing gVisor runner. There is no runtime
fallback: non-root, no network/devices/credentials, read-only root/input bind,
2 CPUs, 512 MiB memory, 128 PIDs, CPU-time ulimit, 64 MiB scratch and 16 MiB output
tmpfs. The image has a 40-second deadline and the host enforces 45 seconds,
heartbeats, cancellation, container removal and attach-process-group termination.
Adapters receive local paths only. This is a reviewed-code registry, not an
arbitrary Python execution endpoint.

The harness captures at most 16,384 log characters plus their SHA-256 and tool
versions, rejects non-regular files/symlinks/path traversal, limits each output to
2 MiB and total output to 8 MiB, verifies declared sizes/hashes, then calls
`adapter.verify`. Failures carry safe `Check`s rather than exception text; `/fail-render` persists a known diagnostic as the queue error. The API
checks the manifest, frame set, PNG dimensions/alpha, hashes and verification
before storing private PNG artifacts. The live attempt is rechecked after storage
I/O. `016_render_jobs.sql` adds immutable project-scoped cache rows keyed by the
canonical hash, with project-scoped artifact references and deletion cascades.

## Verification

Run the normal offline checks with:

```sh
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/ruff check .
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/ruff format --check .
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/mypy
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_adapter_sdk.py tests/test_render_jobs_integration.py tests/test_worker_agent.py tests/test_job_queue_integration.py
```

For the lead's live test, build the current services sources and the render image,
start the local stack (PostgreSQL/S3), and apply additive migrations:

```sh
make stack-up
make db-migrate
docker build --target services -f infra/docker/services.Dockerfile -t menumotion-services:local .
docker build -f infra/docker/render.Dockerfile -t menumotion-render:local .
MENUMOTION_INTEGRATION=1 env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_render_jobs_integration.py
```

Run as a non-root host user with Docker permission and the `runsc` runtime installed.
The integration test uses isolated DB/object fixtures, exercises the owner API and
actual agent handler with gVisor, checks stored PNG bytes and one cache hit with
no second job, and cleans up through the existing fixture. It skips unless
`MENUMOTION_INTEGRATION=1`. The stack is unreachable from the coding sandbox, so live
execution must be verified by the lead.

Real Matplotlib/Manim adapters are Tasks 4.3/4.4. Data-binding transfers, scientific
value verification, GPU adapters, composition, production templates, planner
catalog switching, provider deployment and arbitrary-input rendering are not part
of this sample. No dependencies or lockfiles were changed.
