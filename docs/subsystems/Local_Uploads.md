# Local uploads

Task 2.4 is implemented and verified locally on 2026-11-10. Open
[the upload screen](http://127.0.0.1:8000/upload) after `make stack-up`.
Only synthetic fixture projects are enabled while D3 remains undecided. This
work does not settle confidentiality or retention policy or enable real papers.

## What works

The screen accepts a ZIP or multiple individual files, shows per-file progress,
and offers pause/retry. Audience, target duration (60/120/180 seconds in the UI)
and the optional lab preference are saved with each upload. Preferences describe
future planning; uploading does not run a planner, parser, renderer or provider.
The existing reviewer profile remains at `/`.

Files are sent serially. A paused/interrupted transfer restarts that file from the
beginning using a fresh signed URL and the same upload record. Chunked/multipart
resume is not implemented. SHA-256 is computed in the browser before requesting a
transfer URL; the server independently hashes the received bytes at completion.

The tab's `sessionStorage` retains project/upload keys, filenames, hashes and
preferences, never file contents or signed URLs. After reload, reselect the same
files to resume. Verified files are recognized without another PUT. Choosing
“Start another project” resets the tab's upload session; it does not delete the
previous project. The full dashboard/deletion interface is later work.

## API and idempotency

After a single file or ZIP is verified, the Studio opens **Check your inputs**
and starts deterministic ingestion and parsing. The timeline shows safety checks,
ingestion, preferences and AI reading. Once ingestion finishes, **Research video preferences** asks for the
audience, duration, technical detail, narration and sections. Host AI work waits
until the author presses **Read files and draft instructions**. With multiple
uploads, choose **Ingest files** for the upload to use; related files should be
packaged in one ZIP.

The upload's existing preferences JSON stores `awaiting_video_preferences` and
`research_video`. Submitting preferences to the existing intake POST clears the
pause atomically, saves duration/narration as intake corrections, and permits
host AI reading. Repeated identical submissions are safe. The instruction
drafter receives the choices alongside the paper brief, and includes them in
its cache identity. Instruction fields stay empty until the user clicks the
corresponding Smart Prompt button. Each button inserts only its own AI draft,
labels it “Drafted by AI”, and preserves the selected duration. Existing
uploads without the pause flag retain their previous behavior.

After paper reading completes, **Manuscript** contains
the detailed extracted text, grouped by file and expandable page. Text loads
only when the accordion is first opened, from the owned intake snapshot at
`GET /v1/projects/{id}/intake/manuscript`; it does not request another AI reading.
Blank pages are retained with a no-extractable-text message. Equations and table
formatting may differ from the source PDF.

| Route                            | Behavior                                                                                                                                 |
| -------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /v1/synthetic-projects`    | Create a server-marked fixture project from a title; requires `Idempotency-Key`                                                          |
| `POST /v1/projects/{id}/uploads` | Declare filename, prefixed SHA-256, byte count and preferences; requires `Idempotency-Key`; returns an upload record and private PUT URL |
| `GET /v1/projects/{id}/uploads`  | List upload metadata for the owned fixture                                                                                               |
| `POST /v1/uploads/{id}/complete` | Independently verify stored size/hash and attach a private original artifact                                                             |
| `POST /v1/uploads/{id}/cancel`   | Mark an unverified upload failed; verified uploads cannot be cancelled                                                                   |

Creation and upload keys are scoped to the owner/project. Keys contain 8–128
letters, digits, hyphens or underscores. Duplicate/missing header values are refused.
Reusing a key for different metadata/preferences returns 409. Concurrent retries
serialize under database locks and reuse the original project/upload ID.
Completion is idempotent, including concurrent calls and a lost success response.
A completed ticket returns no new PUT URL. A cancelled ticket needs a new key.
All requests inherit the local Host/Origin boundary and mutation marker.

`006_uploads.sql` is additive and has been applied without resetting volumes.
Earlier migrations remain unchanged. The migration adds request metadata,
preferences, transfer holds and same-project artifact references. Applied SQL
must remain immutable.

## Private storage and validation

Presigned PUT URLs last 15 seconds and point to the exact staging key
`projects/{project}/uploads/{upload}/payload`. The browser's local transfer timeout
is ten seconds. Signing credentials stay in the API; neither files nor credentials
are sent to external services. The private local S3 server's default CORS response
allows the browser's PUT preflight, while signed requests still authorize exact
keys. CORS does not grant anonymous object access. Only the upload page's CSP
allows connections to `http://127.0.0.1:9000`; the profile CSP stays unchanged.

Completion checks the declared size, streams bounded chunks into temporary
storage while hashing, and verifies the final byte count and SHA-256. It then
copies those exact checked bytes to a separate project content-addressed object
and attaches an `original`, `private`, `upload-v1` artifact. MIME stays
`application/octet-stream` until safe content inspection exists. Identical bytes
within a project reuse an original artifact. A conflicting provenance is refused.

An old PUT capability can overwrite staging until it expires; it cannot change
an already verified original. Storage errors roll back metadata. A successful
object write with a lost acknowledgement can leave an orphan inside the project
prefix; retry recovers, and explicit project deletion cleans the prefix. Staging
objects are retained until project deletion; no retention expiry is selected.

Pending uploads block project deletion. A 30-second transfer hold also blocks
deletion after cancellation/completion, covering the fixed local browser's URL
validity and timeout with margin. General long-running/remote transfers require
stronger teardown/reconciliation before this mechanism is extended.

Current limits are 200 upload records per project, 250 MiB per file and 50 MiB per
CSV. The API has a bounded 512 MiB temporary filesystem so one maximum-sized file
can be verified without buffering it all in Python memory. Concurrent large
verifications may exhaust scratch space and require retry; aggregate storage
quotas and maximum-size throughput have not been established. Browser hashing
currently buffers one selected file in memory.

Accepted filename extensions: ZIP, PDF, MD, TXT, CSV, PNG, JPG/JPEG, WAV and PY.
Plain filenames reject paths and control/format characters. These checks are not
content validation: ZIPs are not unpacked, Python is not executed, PDFs are not
parsed and malware is not scanned. The separate [safe-ingest handler](../Safe_Ingest.md) now provides those checks
after explicit enqueueing; upload completion itself still stores unparsed bytes. No input
snapshot or ingest job is created by upload completion.

## Verification

```sh
make check
make integration
make upload-browser-check
make studio-browser-check
```

- `make check`: 14 JavaScript and 228 Python checks passed; 60 live tests skipped.
- `make integration`: all 60 passed, including 11 new synthetic upload cases in
  isolated schemas/object prefixes.
- New cases cover interrupted/partial transfers, concurrent creation/completion,
  key conflicts, wrong hashes/sizes, lost storage acknowledgement, old-URL staging
  overwrite, exact signed keys, browser preflight, ownership and private reads.
- Chrome 157 passed interruption/retry, preference persistence, filename-as-text,
  reload/reselection without duplicate records or PUTs, and a 390-pixel layout
  check. Its own synthetic project was removed after the transfer hold.

Local browser evidence is `.cache/studio/upload-browser.json` and
`.cache/studio/upload-mobile.png`. The existing TestClient deprecation warning
remains. GitHub Actions stays disabled at the user's request; results are local.
