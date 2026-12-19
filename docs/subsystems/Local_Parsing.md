# Local parsing and profiling

Task 2.6 processes accepted synthetic input snapshots using a separate offline
CPU parser image. D3 remains undecided, and the real-paper corpus/comparison in
Tasks 1.6/1.7 remains open. Synthetic verification does not establish extraction
quality across arbitrary research papers.

## Build and run

```sh
make parser-build
make stack-up
make parser-unit-check
make parser-check
make parser-smoke
```

The parser has its own `infra/parsing/pyproject.toml` and `uv.lock`; heavy model
libraries are excluded from the normal API environment. The runtime pins Docling
2.149.0, DuckDB 2.0.0, faster-whisper 1.2.1 and compatible PyAV 16.0.1, with CPU
PyTorch/torchvision wheels. No GPU/provider setup or paid API is used.

Model weights download anonymously only during the explicit image build. The
Whisper repository revision is pinned in `models.lock.json`; downloaded model
files are hashed. The exported `runtime.json` includes package/model metadata,
the complete dependency-lock hash and the exact parser algorithm hash. Its
fingerprint changes the cache namespace when code, libraries or weights change.
Warm builds may reuse this project's public package/model cache image; a fresh
clone can build without that cache. No source manuscripts enter the build.

Parsing runs through the existing gVisor runner with no network, GPU, credentials,
Docker socket or writable host bind. It uses two CPUs, 4 GiB memory, a read-only
root, bounded scratch/output tmpfs and an internal 240-second timeout. CPU-only
inference uses local artifacts with Hugging Face/Transformers offline mode and
remote Docling services/plugins disabled. Missing models or wrong runtime
fingerprints fail the job rather than downloading at runtime.

## Data processing

PDFs first receive bounded native-text/page-count preflight. A PDF with no text
layer produces `no_extractable_text`, preserving its page count and blocking
confirmation. OCR is disabled; no replacement text is invented for scanned pages.
Text-bearing PDFs run through Docling and retain page/bounding-box provenance.
The report also keeps a page-level native text layer so table-like text is not
lost when structured table extraction is disabled. Native-layer offsets count
characters. Table structure, OCR and broad paper-quality benchmarks remain
outside this initial configuration.

DuckDB profiles accepted CSV bytes with explicit headers, strict rows, bounded
memory and no extension auto-install/load. Source values load as strings before
numeric diagnostics, so nulls and original sample values remain inspectable.
SQL identifiers are quoted and filenames/limits are bound as values. External
access is disabled after loading the known local file.

Reports include row counts, column types, null counts, finite numeric ranges,
negative-value diagnostics, first-five sample rows and capped diagnostic row
lists. Rows are one-based data records. Embedded newlines are identified so a
logical data row is not mislabeled as its physical CSV line.

Units come from recognized column suffixes or explicit dataset/column-scoped
Markdown dictionary entries. Conflicting or unspecified units remain unresolved
and block confirmation. The parser does not infer physical units from numerical
values. Python sources remain stored-only and are never imported or executed.

Upper/lower numeric bounds are explicit policy inputs. The fixture tests use
`speed_um_per_s` bounds 0–100 to reproduce T4; this is an evaluation policy, not a
universal speed limit. With no bound, negative values are descriptive statistics,
not automatically invalid scientific data. Missing/nonfinite values and explicit
bound violations produce warnings without modifying rows or imputing values.

WAV transcription uses local faster-whisper tiny.en on CPU/int8, with word
start/end timestamps. Transcripts are marked `unreviewed`; timestamp generation
is not human approval, exact scientific wording or voice-consent verification.

## Jobs, cache and retrieval

`POST /v1/uploads/{id}/parse` accepts an owned, accepted snapshot and optional
`upper_bounds`/`lower_bounds`. It queues a `parse_sources` CPU job. Repeating the
same request within a revision reuses the job; a changed revision can enqueue
fresh work after fencing. As with ingest, an operator runs the local host agent
with a project/pool claim token. Automatic intake UI is later work.

Workers receive only scoped input/output URLs. Reports are limited to 8 MiB and
validated against the job's source IDs/hashes, runtime and policy. Stale attempts
cannot attach them. One transaction stores the private report artifact, immutable
source profiles and text chunks, then completes the job. Blocking input issues
move an ingesting project to `needs_input`; no planner is invoked.

Cache keys include file hash, logical path, exact runtime, algorithm version,
policy and dictionary hashes. Cache lookup is additionally project-scoped. A
matching source in a new snapshot can reuse its report; another project cannot.
A claimed cache hit must match a previously owned entry. Changed dictionary,
policy, source or runtime causes a miss. Cached reports are bounded in transfer
responses, and Markdown context remains available for uncached CSVs.

`008_parsing.sql` adds immutable `source_profiles` and anchored
`source_text_chunks`, including an English PostgreSQL full-text vector and GIN
index. All references remain project-scoped and cascade on project deletion.

| Route                                | Result                                                                       |
| ------------------------------------ | ---------------------------------------------------------------------------- |
| `POST /v1/uploads/{id}/parse`        | Durable parser job ID/status                                                 |
| `GET /v1/projects/{id}/profiles`     | Latest accepted profile for each source, with runtime and cache-hit metadata |
| `GET /v1/projects/{id}/search?q=...` | Owned text matches with source IDs, anchors and ranks                        |

Search covers the latest accepted profile per source across the project's input
snapshots. It does not imply a scientific role, selected storyboard revision or
approval; those belong to later intake/revision workflows. Original files and
accepted snapshots remain unchanged.

## Verification and limits

`make parser-unit-check` exercises real DuckDB diagnostics and unit provenance.
`make parser-check` runs real offline PDF/CSV/audio parsers under gVisor against
T0, T2, T3, T4 and T10. Expected variant reports are read only for comparison after
parsing; they are never inputs to the parser. `make parser-smoke` exercises owner
enqueueing, actual workers, anchored search and reuse across new snapshots,
then removes its own synthetic project.

Verified locally on 2026-11-10:

- `make check`: 14 JavaScript and 261 Python checks passed; 73 skipped (70 live
  integration cases and three optional DuckDB cases).
- `make parser-unit-check`: all 14 passed with real DuckDB.
- `make integration`: all 70 passed, including immutable profiles, cache isolation,
  cache reuse, anchored search and fresh enqueueing after revision fencing.
- `make parser-check`: T0 parsed; T2/T3/T4 matched their expected reports exactly;
  T10 produced 259 timestamped words. PDF anchors covered pages 1–12 in T0/T10.
- `make parser-smoke`: real PDF/CSV worker, page-anchored PostgreSQL search and
  cache hits for all three sources in a new snapshot; its project was removed.

Evidence is recorded under `.cache/parsing/`. Maximum-size throughput, non-English
papers, OCR, structured tables and real-paper quality have not been established.
The normal unit suite skips the optional DuckDB tests unless its transient
runtime is requested; `parser-unit-check` runs them explicitly. GitHub Actions
remains disabled at the user's request.

The implementation follows the primary references for
[Docling offline options](https://docling-project.github.io/docling/usage/advanced_options/),
[DuckDB CSV configuration](https://duckdb.org/docs/stable/data/csv/overview) and
[faster-whisper transcription](https://github.com/SYSTRAN/faster-whisper).

The subsequent [local intake flow](Local_Intake.md) can now chain ingest and
parsing and collect corrections without altering these immutable profiles.
Semantic triage and full T0 automatic acceptance remain pending.
