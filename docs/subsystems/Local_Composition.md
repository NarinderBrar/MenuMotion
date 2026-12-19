# Local compositor (Task 4.6)

`menumotion_api.compose` is a callable composition coordinator and owner-scoped API.
`compose_video` runs on the existing CPU queue through scoped, checksummed input
transfers and the mandatory gVisor runner. It does not approve, freeze, publish,
generate speech, invoke a model, or change shared spec contracts. Existing queue
and revision APIs retain their synthetic-fixture-only gate.

## Request and fetch

1. Save the draft and retain its acknowledged `draft_version`.
2. POST `/v1/projects/{id}/composition-plates` with
   `{"draft_version":0,"quality":"preview"}` (`final` is also accepted).
   This resolves the existing canonical/evidence inputs and queues the adapter's
   complete two-second animation as normal render chunks. The response contains
   ordered `plates: {scene_id: [cache_key, ...]}` and render statuses. Wait for
   those jobs to finish. Unsupported visuals/bindings fail explicitly.
3. POST `/v1/projects/{id}/compositions` with that `draft_version` and `plates`.
   For voiceover, also supply `voiceover_artifact_id`, the project's private WAV
   artifact UUID, and initially `segments: [{start:0,end:10,text:"..."}, ...]`.
   Times are seconds in the original recording. The supplied transcript is bound
   immutably to the recording artifact by migration 021. On subsequent requests,
   omit segments or send exactly the same segments. Replacing the baseline needs
   a new recording artifact. If omitted initially, an existing audio source profile
   supplies its timestamped chunks, marked `transcript_unreviewed`. Scene starts
   must match segment starts; unaligned parser chunks require an explicitly
   aligned author transcript rather than guessed alignment.
4. GET `/v1/projects/{id}/compositions` to read job status, issues and the completed
   output artifact IDs. Requests deduplicate by the complete composition hash;
   stale draft versions return 409. Completed results survive revision fencing;
   pending results can be requested on the new revision fence.
5. Fetch `/v1/projects/{id}/compositions/{content_hash}/video.mp4`, `captions.vtt`
   and `composition.json`. These verify stored size/hash, require the owning
   project and return private bytes with `no-store`. There are no public object
   URLs. Writes require the existing `X-MenuMotion-Local-Request: 1` marker.

`enqueue_composition` is the transaction-composable step for Task 4.9; it accepts
an already resolved `Composition` and its project artifact bindings. The HTTP
coordinator additionally validates the current draft and ordered render cache
entries. Callers can supply longer complete preview/final sequences instead of
using the two-second plate helper. Still-tier or stale-scene plates, holes,
reordered chunks, mixed specs, alpha plates and foreign project inputs fail.
The ordered frame manifest preserves repeated PNGs even when the render cache
deduplicates their artifact hashes.

## Timing, audio and captions

Voiceover scenes take their duration and source-audio start from the immutable
recording segment matching `narration.start`. The transcript end overrides a
changed draft end. Durations round up to a 15 FPS frame boundary (less than one
frame of padding). Script narration without audio uses 150 words/minute, minimum
one second; empty scripts and `silent` use `narration.end - narration.start`.
The composed timeline is contiguous in storyboard order. Long scenes hold the
last adapter frame; short scenes trim the animation. No TTS exists in this path.

Audio segments are trimmed from the supplied recording, resampled to mono
48 kHz, padded to their scene duration and concatenated with silence for scenes
without audio. The complete track uses fixed one-pass dynamic ffmpeg
`loudnorm=I=-16:TP=-1.5:LRA=11:linear=false`, then AAC at 128 kbit/s. Silent-only
videos have no audio stream. A silent input remains silent; loudness normalization
cannot promise -16 LUFS for silence. A WAV shorter than its selected segments
fails. The fixture WAV is the checked-in synthetic Flite recording, never speech
synthesized at composition time.

Captions are **sidecar WebVTT**, one cue per scene with narration text and composed
start/end times. They are not burned into the MP4 or muxed into it. Markup is
escaped and whitespace normalized to prevent cue injection. The download client
must attach the VTT track. Edited draft captions can differ from the recording;
the warning makes that difference explicit, without silently rewriting text.

`GET /v1/projects/{id}/composition-narration?draft_version=N&voiceover_artifact_id=UUID`
checks the current draft against the bound transcript without rerendering plates.
A wording change returns an Issue with code `narration_recording_mismatch`,
severity `warning` and the scene narration field path. Composition requests and
reports carry the same warning. Recording-backed composition also reports the
`supplied_audio` information issue expected by T10. This is an explicit headless check; autosave and
the workspace UI are unchanged. Comparison ignores case, whitespace and common
sentence punctuation, while retaining signs and other meaningful symbols.

## Pixels and isolation

Output is H.264/YUV420 MP4, 640×394, 15 FPS, `+faststart`, deterministic codec
arguments, one encoding thread and stripped metadata. Both plate tiers normalize
to this CPU candidate size; full-resolution delivery is a later extension.
The first 360 rows contain the scaled plate and scene text/citation/flow/caption
overlays. Overlays use UTF-8 textfiles and `expansion=none`, never filter strings
from the author. The opaque 34-row footer is composited **last on every frame**.
Its text, font pixels and colours come directly from `preview_stamp.stamp` and the
validated scene `evidence_label` enum. The extra background row keeps output even
for YUV420. No caller-provided badge text or inferred plate label is used.

**Review renders only (owner decision 2026-11-15).** `Composition.badges` is true for
preview renders and false when every plate was rendered at final quality. A final
render has no footer and no "AI voice" tag: the picture fills the full frame and the
badge samples are empty. The evidence label and AI-voice note stay in the composition
report and on the review page.

The sandbox decodes the completed MP4's first/middle/last frame for every scene,
including both sides of scene boundaries. It compares both background pixels and
white glyph pixels against the expected bitmap with fixed H.264 tolerances.
It also checks decoded frame count, dimensions, duration and faststart atom order.
`composition.json` records these samples, exact commands, ffmpeg/ffprobe versions,
source hashes, narration timeline and recording provenance. Source fingerprints
reject mismatched services/composition image code and participate in cache identity.

The existing runner enforces runsc with no fallback, no network, non-root,
read-only root/input bind, no credentials/devices, 2 CPUs, 4 GiB RAM, 128 PIDs,
64 MiB temporary scratch, 256 MiB output tmpfs and cancellation/heartbeat fencing.
The sandbox and host deadline is 1,700 seconds and the queue deadline is 1,800
seconds. Live heartbeats renew the scoped attempt token within the job deadline;
the host worker finishes its job before renewing an expired claim session.
Inputs are limited to 2 GiB total, 64 MiB WAV, 2 MiB per verified plate, 5,400
frames, 30 scenes and 180 composed seconds. The MP4 is limited to 128 MiB; bounded
base64 transfer envelopes use the existing staging PUT. Encoding intermediate
clips share the output tmpfs. Excessive inputs, resource exhaustion, timeouts or
failed badge checks reject the attempt, and the queue handles bounded retries.
Throughput at the upper limits requires live calibration. Determinism is scoped
to the pinned runtime; byte identity across other ffmpeg versions is not claimed.

## Build and verify

The services/render base has no ffmpeg. Build **services first**, then render and
composition images so they share current sources. `compose.Dockerfile` installs
ffmpeg and DejaVu from the same pinned Debian/security snapshot as `menumotion-cpu`:

```sh
make app-build lab-build
docker build --target services -f infra/docker/services.Dockerfile -t menumotion-services:local .
docker build -f infra/docker/render.Dockerfile -t menumotion-render:local .
docker build -f infra/docker/compose.Dockerfile -t menumotion-compose:local .
make stack-up
make db-migrate
make compositor-t10-check
```

Rebuild Matplotlib/Manim images after the services base when composing those
adapters. The T10 test uses the reference adapter to exercise composition without
requiring either scientific runtime. Run as a non-root host user with Docker
permission and the registered runsc runtime. Migration 021 is additive; 022 is
reserved for the lead. Do not edit already applied migrations.

The live target runs `tests/test_composition_integration.py`: it seeds a disposable
synthetic draft and the exact reference WAV/provenance, queues six real preview
plate renders, runs the actual worker/sandbox, fetches the private MP4/VTT/report,
checks 125-second timing and all 18 badge samples, verifies dedupe and project
isolation, then edits wording and checks the warning and stale-draft refusal.
The shared fixture removes DB/object rows. Local review copies remain under
`.cache/composition/T10/` for the lead to watch and listen to. This fixture is
synthetic, not evidence of a consented human recording or scientific validity.

Offline commands:

```sh
env -u PYTHONPATH uv run --locked --all-packages pytest -q
env -u PYTHONPATH uv run --locked --all-packages ruff check .
env -u PYTHONPATH uv run --locked --all-packages ruff format --check .
env -u PYTHONPATH uv run --locked --all-packages mypy
pnpm test
pnpm lint
pnpm typecheck
```

`tests/test_composition.py` covers T10 source identity/provenance and timings,
wording edits, script/silent timing, VTT escaping, all four label bitmaps,
wrong/missing/corrupt badge detection, input/runtime bounds, frame-manifest
binding and MP4 completion validation. A real host ffmpeg smoke skips when the
binary is absent; command construction is tested without it. Integration skips
unless `MENUMOTION_INTEGRATION=1`. This coding sandbox has no ffmpeg or live stack:
**live T10, image builds, migration replay, encoded badge tolerance, audio quality
and resource limits remain for the lead to verify**. The restricted sandbox also
stalls existing TestClient startup; the full offline suite can run outside that
restriction. No production approval, publishing or workspace UI was added.

Final offline verification (2026-11-11): **671 Python tests passed, 155 skipped**
(opt-in integration and optional runtimes); Ruff checks/formatting, mypy, `pnpm test`,
`pnpm lint` and `pnpm typecheck` passed. The full Python suite ran outside the
sandbox's TestClient restriction. Live T10 was not run in this environment.
