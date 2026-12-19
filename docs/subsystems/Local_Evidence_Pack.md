# Local evidence provenance preview

Task 3.2's **local synthetic T0 automated gate is complete**. Three fresh local
inference runs each recovered 25/25 reference claims (100%) with 100% source
quote matching. All 105 calls have successful gateway records and confirmed
usage. The owner confirmed T0's units and figure labels through the normal
intake correction path; its 20 sources are frozen without blockers.

The substantive `ResearchBrief` uses complete, verbatim source quotations for
purpose, method, findings and limitations. A semantic bundle can be
`planning_ready: true` only with a ready frozen intake, supported findings and
limitations, and no blocking issues. This permits drafting; **every bundle has
`approved: false`**. Author review follows planning. Extractive HTTP previews
remain blocked from planning, and missing core brief fields remain errors.
Neither source matching nor the owner's metadata confirmation is scientific
approval. Real-paper calibration and relevance/precision review of extra quotes
remain pending. Task 2.7's broader automatic-triage gate is still partial.

No model download, external provider setup, key use or paid request was needed.
D3 and D8 remain open/provisional. See the [accepted result](../evals/evidence/local-inference/results/20261110-accepted.json)
and the [unapproved brief](../evals/evidence/local-inference/results/20261110-brief.json).

## Quotes and evidence identities

The proposal schema names an exact source ID, page, quote, statement, kind and
optional evidence label. Context is passed through the Task 3.1 gateway's
versioned prompt and explicitly untrusted JSON block, with tools disabled. The
local extractive provider consumes only that bounded context. It does not read
the answer key or infer scientific conclusions, labels or problem/method roles.

Quote checks require the bound source/profile identity and the cited PDF page.
Normalization is **NFC plus whitespace only**: numbers, negation, case, Greek
symbols, superscripts and punctuation remain significant. Native PDF chunks join
only at contiguous original character offsets on the same page. Independent
Docling items are not joined into invented adjacent text. Missing/native-textless
pages, foreign sources and changed quotes are unresolved.

For this conservative local slice, a claim/caption statement must be the quoted
text. A paraphrase requires scientific review; an equation must appear verbatim
inside its quote. Figures must also identify an image in the same frozen intake
with the accepted evidence label. Synthetic inputs cannot be promoted to
recorded measurements. Missing labels remain unresolved rather than guessed.

Dataset evidence uses the accepted artifact hash, actual parsed columns, row
count and frozen unit corrections. Numeric units must be resolved; categorical
text columns use `1` as a schema convention, not an inferred physical unit.
Unresolved datasets do not enter the pack. No raw CSV is sent to a provider.

Only verified/eligible entries populate the shared `EvidencePack` contract.
Rejected candidates remain explicit issues and cannot enter brief findings.
`ResearchBrief` fields reference accepted candidate evidence; missing problem or
method fields contain an explicit unresolved message. Semantic previews carry an author-review warning; missing core fields are
blocking errors. Extractive previews retain a blocking scientific-review issue.
Both shared documents are sealed with their existing canonical content hashes.

Stable item keys derive from source identity/hash, normalized anchor, content,
kind and label; candidate order does not alter the item key. PostgreSQL IDs are
deterministically derived per project. Repeated previews reuse matching stored
items, while a provenance collision is refused rather than overwritten.

## Bounded input and persistence

The extractive HTTP preview context selects at most eight manuscript sources and 16 pages, with a total
12,000 UTF-8 text bytes and at most 750 bytes per excerpt. Omitted pages are
counted, but only 32 descriptors are retained so omission metadata cannot make
an oversized prompt. Quotation verification uses the full stored page text,
not just the excerpt sent to the local provider.

Migration `012_evidence_packs.sql` adds immutable bundle records and project-scoped
membership links, and makes existing evidence item updates immutable. Bundles
bind the frozen intake hash, exact source/profile IDs, project revision, gateway
request and output hashes. Build and read paths check ownership. Final persistence
rechecks the frozen intake/revision under the project lock. Database rows remain
private and are removed with the project; no retention policy is selected.

- `POST /v1/projects/{id}/evidence-packs` accepts only `{"intake_id":"..."}` with
  the local request header and `Idempotency-Key`. Obtain the frozen intake ID from
  `GET /v1/projects/{id}/intake` → `planning_request.intake_id`. The endpoint cannot
  accept arbitrary proposals, prompts or bypass unresolved intake.
- `GET /v1/projects/{id}/evidence-packs/{pack_id}` returns the owned immutable
  preview, shared pack/brief, quote checks and omissions. Reading is no-store.

Successful memoization uses the existing gateway fingerprint. A repeated build
with another request key still returns the same bundle if its content is
unchanged. The project is not advanced into storyboard review, and no planner
is started.

## Private media jobs and offline preparation

```sh
make evidence-media-build
make evidence-media-check
```

The helper derives an image from the already-built local parser image; it does
not download another model. It runs under the existing gVisor runner: no network,
GPU, credentials or writable host output mount; two CPUs, 4 GiB RAM, PID/tmpfs
bounds and internal/host timeouts. Source files are SHA-256 addressed regular
files of at most 32 MiB. Only PNG/JPEG figures and selected PDF pages are read.

A request selects one to four figures/pages and optional normalized crop boxes.
Figures are bounded to 16 million pixels and 8192 pixels per axis before load;
Pillow decompression warnings fail closed. Poppler validates a requested page
within the 100-page PDF cap and rasterizes only that page with a 1280-pixel edge
bound. Crops refer to encoded image coordinates (PDF raster coordinates for page
images); output is RGB PNG with source hash, crop/pixel box, dimensions and output
hash recorded. Each prepared image is at most 8 MiB. Output metadata is rebuilt
rather than copied from the source. Blobs are deduplicated by hash.

`media_plan()` selects bounded figure/equation-page references. The private job
API also accepts explicit selections from the same frozen intake:

- `POST /v1/projects/{id}/evidence-media` takes `intake_id` and one to four
  `selections`: `source_id`, `kind` (`figure` or `page`), optional normalized `box`,
  and a required `page` for PDF selections. The server binds hashes, profiles,
  source artifacts and its helper algorithm hash. Repeating the same selection
  returns the same job. The CPU host agent executes `prepare_evidence_media`.
- `GET /v1/projects/{id}/evidence-media/{job_id}` returns owned transformation
  provenance. Appending `/{ordinal}` returns a private PNG with `no-store`.

Scoped transfers expire after 15 seconds and remain outside the offline helper.
The helper request contains only hashes, kind, page and crop boxes; host API/
object transfers also ignore ambient proxy settings. The API independently verifies the
bounded output envelope, image hashes/sizes, PNG CRCs and bounded inflated RGB
scanlines, dimensions/crop coordinates, source hashes and helper algorithm.
Metadata chunks and trailing image bytes are rejected. Stale, cancelled or
revision-mismatched attempts cannot persist a run.

Migration `013_evidence_media.sql` records immutable runs and per-selection
source/profile/output links. Content deduplication can reuse an identical private
original blob; it does not rewrite that original's kind/producer or add self or
cyclic parent links. Each transformation remains recorded separately. Derived
blobs and reports stay private and are deleted with their project.

This proves bounded preparation and private model integration. It does not
establish visual interpretation or image quality across arbitrary manuscripts.

## Installed local model previews

Run this on the host with the existing local development stack:

```sh
uv run --locked --all-packages python -m scripts.build_local_evidence \
  --project PROJECT_UUID --intake FROZEN_INTAKE_UUID --model qwen3:4b-instruct
```

To attach prepared images, use an **already-installed vision model** and add
`--media-job JOB_UUID` (at most four images total, eight MiB encoded). The runtime
is fixed to `http://127.0.0.1:11434`; proxies, redirects, remote/cloud aliases and
model pulls are disabled. Installed GGUF metadata and the pinned model digest
are checked before generation. Ollama's bind address is not changed, and the
API container does not receive access to the host model server.

The extractor enumerates exact page substrings, including paragraphs that retain
qualifications. The tool-free model selects IDs and problem/method/finding/
limitation roles. Code assigns source identity, page and quotation text. Foreign
span IDs fail before successful caching or evidence persistence. The selection
uses complete span classification in batches bounded to 4,600 UTF-8 prompt/schema
bytes, with an 8,192-token text context (16,384 with images). Every supplied ID
must appear exactly once. There is no old per-page selection cap. The pack is
bounded to 2,048 candidates; exceeding the total fails rather than truncating.
Incomplete fragments are excluded with explicit warnings; bibliography headings
are excluded, while scientific prose mentioning references remains eligible. The brief uses verified
source statements, with unresolved questions and scientific review retained.

Each source batch goes through the existing gateway: explicit model/prompt/schema,
reserve-before-dispatch, strict output validation, confirmed token/cache usage,
revision fencing and project-scoped memoization. The `ollama_loopback` provider
identifies actual inference. Its financial rates/reservations are zero; ledger
`is_simulated` describes virtual financial accounting, not fixed model responses.
The audit reports `local_inference_observed` and keeps external provider calls
disabled. Pack provenance includes all page request IDs and the model digest.
Repeating the command reuses the same accepted responses and immutable bundle.

Images are loaded only from owned media runs for that exact intake, rehashed and
bounded before use. Page images accompany their source/page; selected figure
images can accompany manuscript pages. Image contents cannot create new accepted
quotations: source-text verification still applies. Source-ready semantic briefs
can proceed to draft planning; no model output counts as scientific approval.

## Historical extractive-preview verification (superseded by accepted run below)

```sh
make stack-up
make check
make integration
make evidence-check
make evidence-smoke
```

`evidence-smoke` uses real HTTP and gVisor ingest/parsing to create a clean tiny
synthetic intake, verifies page quotes and a dataset preview, checks replay and
private reads, and removes its project. The isolated integration cases use
explicit synthetic parser reports to test persistence/identity boundaries.

`evidence-check` runs the pure preview three times over actual hash-matched T0
parser reports, without creating a frozen intake or bypassing the product gate.
It consults the withheld key **only after generation**, for the expected claim
count. The three outputs match; each checks 12 candidate quotes and admits two
fully specified datasets, but **zero scientific claims**. The selected candidate
quote match ratio is 100%; accepted-claim quote accuracy is undefined, and claim
recall is **0/25 = 0%**. A planted unmatched quote is flagged on every run.

At that stage the 90% claim-recall / 95% quote-accuracy done-when was **not met**.
Candidate quote matching is a provenance diagnostic, not that acceptance score.
T0 intake was also unresolved. Semantic extraction, labels, a substantive
ResearchBrief and media/provider integration remained required.

The media check ran twice with identical output hashes for a 32×16 crop and a
990×1280 PDF page, and rejected an invalid box, unsafe hash/path and unavailable
page. Evidence is under `.cache/evidence/`. No new browser/Safari claim or remote
CI acceptance is made; GitHub Actions remains disabled at the user's request.

Verified locally on 2026-11-10: 14 new unit checks and five isolated persistence
integration cases passed. The full checks passed 14 JavaScript and 306 Python
tests (107 skips: 104 live integration cases and three optional DuckDB cases);
all 104 integration tests passed separately. The real HTTP/gVisor smoke checked
frozen-intake gating, parsed page quotation, immutable dataset evidence, replay,
shared contract hashes and fixture cleanup. The final media run also proved an
embedded source EXIF marker was absent from prepared output. These checks verify
the local foundation, not the outstanding scientific acceptance gate.

## Historical failed local-model run (2026-11-10)

The persisted media HTTP smoke passed real ingest/parsing, gVisor preparation,
owned image reads, hashes, job replay and project cleanup. An explicit second
smoke used the already-installed `qwen3.5:latest` vision model with a prepared page
image: one selected source quotation verified, actual local usage was audited,
financial spend/holds stayed zero, and the semantic bundle replayed unchanged.
Its synthetic project was removed. This is a path check, not scientific acceptance.

```sh
uv run --locked --all-packages python -m scripts.check_local_evidence \
  --local-model qwen3.5:latest --include-page-image
uv run --locked --all-packages python -m scripts.evaluate_local_evidence --runs 3
```

That earlier complete T0 run used installed `qwen3:4b-instruct`, digest
`0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`, temperature zero
and seed 42. All 231 selected quotations matched their source pages, but only
**13/25 reference claims matched exactly (52% recall)**. There were 218 additional
source-verified quotations requiring scientific review. Source quotation matching
does not establish scientific relevance or precision. The generated brief had 43
source-backed finding entries and 47 limitation entries, without scientific approval.

Three runs were requested; remaining repeats were stopped after this failed full
run. The three-run 90%/95% done-when was **unmet** at that stage. The key was read only after
generation, using the existing scorer's exact quote/page rule; no scorer threshold
was relaxed. T0 intake was unresolved and was not frozen or bypassed for this
offline diagnostic. Results are committed in
[20261110.json](../evals/evidence/local-inference/results/20261110.json).

The updated full checks passed **14 JavaScript and 339 Python tests** (114 skips:
111 live integration cases and three optional DuckDB cases). All **111 integration
tests** passed separately. They include private immutable media persistence,
deduplication against originals without reparenting, foreign ownership/intake,
cancel/revision fences, actual-vs-fixture audit mode, confirmed zero-cost usage,
stable semantic bundle replay and refusal to cache foreign selected span IDs.
Task 3.2.2 is implemented locally; the scientifically accepted brief (3.2.6), T0
intake decisions and scientific acceptance gate remain open. Task 3.3 stays deferred.

## Accepted synthetic T0 run (2026-11-10)

```sh
# Requires the existing local stack, gVisor/parser runtime and installed model.
# Default cleans up; --keep-project retains the unapproved fixture for review.
make evidence-t0-check
```

The owner-confirmed metadata is hash-bound in
[`T0-intake.json`](../evals/evidence/local-inference/T0-intake.json). Parser v2
limits dictionary unit extraction to the column's own definition sentence;
subsequent speed-noise units cannot overwrite temperature's `°C`. Dimensionless
units are owner corrections, not parser guesses. Actual gVisor T0/T2/T3/T4 checks
passed; genuinely unspecified T3 units still block intake.

Each of the three fresh runs made 35 distinct audited calls, with identical model
source inputs and no gateway result reuse. Seed 42, temperature 0 and the installed
model digest are recorded. Observed inference times were 425.6, 401.3 and 400.9
seconds on this local machine; no hardware-general performance claim is made.
The withheld key was read only after generation. Exact recall and quote-match
thresholds were unchanged. Invented quotes, foreign sources and unavailable
pages all failed admission.

After brief review, source-only postprocessing excluded 16 incomplete fragments
and selected complete quotations for brief fields. `evidence.replay.reground`
checks ownership, frozen intake/profile identities, every original wire-input
hash and confirmed successful local calls before reusing classifications. It
fails if source/prompt/schema changes. This produced 399 claims, 8 caption-linked
figures and 7 datasets per pack, with the same 25/25 recall and 100% matching.
It made **zero new inference calls**, and is recorded separately from the three
fresh generations. Figures 9–10 remain illustration assets without invented
manuscript caption anchors. Sixteen fragment warnings plus author-review pending
remain visible; the brief stays unapproved.

The synthetic review project is retained locally as
`b91e8ac0-1bd2-441c-a164-fbb1e3087c69`. Its pack IDs, immutable hashes and original
call IDs are in the accepted result record. No project approval, render or
publication state was created. `make check` passed 14 JavaScript/362 Python checks
(125 skips); all 122 integration tests passed. CI remains disabled.
