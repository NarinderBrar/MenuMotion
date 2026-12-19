# Local lab chapter thumbnails (Tasks 4.7.8–4.7.9)

Each lab chapter gets a labelled PNG thumbnail drawn by the **real lab bundle**, the same
`apps/studio/dist/lab` build the workspace frames. Chapters without a chart get a
placeholder that links to the suggested alternative.

## How it works

- **Identity.** `chapter_identity` hashes everything the runtime uses to draw a chapter:
  the chapter (minus its stored hash), its chart, the lab mode/template/label/params/
  assumptions, the canonical result hash of the chart's dataset, the lab bundle digest
  and the thumbnail version. Editing one chapter changes only that chapter's hash; a new
  lab build changes all of them.
- **Request.** `POST /v1/projects/{id}/lab-previews` reads the saved draft and enqueues a
  `lab_thumbnail` job (CPU pool, fixture projects only, same gate as renders) only for
  chapters whose hash has no thumbnail. Unchanged chapters are reused; a failed job can
  be retried by requesting again. `GET` lists the current state per chapter
  (`rendered`, `pending`, `failed`, `missing`, `unsupported`, `unavailable`).
- **Sandbox.** `menumotion_agent.lab_thumbnail` runs in `menumotion-labshot:local` under the
  existing gVisor runner (`run_ingest`: no network, read-only root, cap-drop ALL, 1 GiB,
  128 pids, 60 s CPU, 50 s wall clock). Two loopback servers recreate the production
  boundary: a host page on 127.0.0.1:8000 and the lab bundle on 127.0.0.1:8001 with the
  reviewed lab headers (`menumotion_api.lab_origin.HEADERS`, `connect-src 'none'`). Headless
  Chromium sends the normal validated `menumotion.lab.load` message, waits for the chapter
  chart and a stable row count, screenshots the chart and places it under a caption with
  the chapter title, an evidence-label chip and the lab's own evidence banner text. All
  caption text is escaped spec text; the image is 640×400.
- **Inputs and checks.** Only the chart's canonical result NPZ is transferred (project
  owned, bound by hash). The sandbox checks the NPZ hash and `dataset_hash`, and refuses
  to run if its bundle digest differs from the API's (a stale image). The API checks the
  report identity (chapter, content hash, bundle digest, version) and the PNG size before
  storing an immutable `lab_chapter_previews` row (migration 020) and artifact
  (`producer = lab-thumbnail-v1`). Failures store only fixed messages.
- **Events.** Each stored thumbnail, and each new unsupported placeholder, emits
  `lab_chapter_preview_ready` `{chapter_id, content_hash, artifact_id|null, status}`
  (unsupported adds `reason` and `alternative`, parsed from the planner's
  "Nearest available alternative" issue).
- **Workspace.** `LabThumbnails.tsx` (Lab tab rail) requests thumbnails 0.8 s after each
  autosave, listens through `project-events.ts`, and applies an event only to the
  chapter's current hash, so a late event for an older edit is ignored. Clicking a
  thumbnail opens the working preview; an unsupported placeholder offers the first
  chapter that has a chart.

## Build and verify

```bash
make lab-build workspace-build
docker build -f infra/docker/services.Dockerfile --target services -t menumotion-services:local .
make labshot-build                         # after menumotion-services:local
MENUMOTION_WORKSPACE_PROJECT=<T0 uuid> make lab-thumbnails-check
```

The check uses the live database and object store with an in-process API, applies
migrations, renders all chapters, saves PNGs to `.cache/studio/lab-thumbnails/`, confirms
a second request queues nothing, edits one chapter's takeaway (autosave) and confirms only
that chapter re-renders, then restores the takeaway and confirms the original thumbnail
is reused.

**Verified locally (2026-11-11)** on T0 project `49f118dc…`: 6 chapters rendered in about
28 s total (about 4–5 s each, including Chromium start), a second request queued nothing,
editing `l1` queued exactly one job, restoring reused the stored thumbnail, and 14
`lab_chapter_preview_ready` events were recorded. Visual review: titles, label chips and
banners correct, charts show real canonical rows. Review found unrounded axis-end labels
in the lab runtime (`11.639490010961474`); axis ends now show four significant digits.

## Limits

- T0 has no unsupported chapter, so the placeholder path is covered by unit tests only.
- Pending state is read from the `jobs` table by content hash; a cancelled job shows as
  failed until the next request.
- One sandbox and one Chromium start per chapter. Batching all chapters into one job
  would be faster but would re-render unchanged chapters together.
- The image is 1.56 GB because of Debian Chromium; it reuses `menumotion-services:local`.
