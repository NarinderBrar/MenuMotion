# AI voice (Kokoro text-to-speech)

Owner decision 2026-11-12: an uploaded narration *script* can become a spoken voiceover.
The author listens, chooses whether to use it, and a video narrated this way shows an
"AI voice" note.

## How it works

- **Intake → Narration for your storyboard**: choose an AI voice, an uploaded WAV,
  or a silent video. With AI narration selected, planning queues the voice once the
  storyboard script is saved. Keep `make workers` running to process the CPU job.
- **Workspace → Storyboard narration**: change the voice and make/update narration.
  The player and approval share this choice. Click a thumbnail to read its explanation
  and play that shot with its voiceover; Play storyboard plays the remaining timeline.
- Approval sends `narration_mode` and `voiceover_artifact_id`. Requested AI narration
  must finish and match the current scene IDs, text and timing before rendering.
  After editing narration or timing, save and update the AI narration before approval.
- `POST /v1/projects/{id}/ai-voice {"voice": "af_heart"}` enqueues an `ai_voice` CPU job
  with each scene's narration text and planned start/end from the saved draft.
  Matching queued/completed jobs are reused; terminal failures can be retried.
- The worker runs `menumotion-tts:local` (Kokoro-82M ONNX, Apache-2.0; kokoro-onnx, MIT) in
  the gVisor sandbox with no network and a read-only root. One WAV (mono, 16-bit, 24 kHz)
  covers the whole timeline: each scene's speech starts at the scene's start; speech that
  would overrun is sped up to at most 1.3x, otherwise a warning names the scene.
- `complete-voice` checks the WAV shape and length and that every segment matches its
  scene's narration and stays inside it, stores a private `audio/wav` artifact (producer
  `kokoro-v1`, provenance "AI voice ... not a human recording") and its segments in
  `composition_recordings` (`transcript_status = 'ai_voice'`).
- Composition voices a scripted scene from the segment that starts at the scene's start,
  for the scene's planned time, adds an `ai_voice` info issue, and draws "AI voice" in the
  top-right corner of the picture (the evidence strip below stays pixel-checked). Since
  2026-11-15 the tag and strip appear on review (preview) renders only; final-quality
  renders are clean and the review page carries the note.

## Voice-driven timing (2026-11-15, rich video plan A)

New storyboard-review jobs use `"layout": "natural"` with
`"timing_policy": "planned-holds-v1"`. Each line carries text and a relative planned
hold. Kokoro speaks at normal speed; the scene keeps its planned hold or extends to
fit speech plus a 0.8 s pause, whichever is longer,
rounded up to a whole 1/15 s frame, at least 4 s and at most 60 s, laid end to end; the
whole video may not exceed 480 s. Silent scenes keep their planned hold. The rule lives in
`menumotion_api/voice_timeline.py`; the sandbox mirrors it and the API re-derives the layout
from the reported speech lengths and accepts only an exact match.

Historical jobs without the policy marker retain speech-plus-pause timing. New jobs
have distinct cache identities, so an old shortened recording cannot satisfy a new
planned-hold request. Rebuild both the API (`make stack-up`) and voice image
(`make tts-build`) after changing this policy; agents do not synthesize real narration.

The storyboard's Video duration panel compares the selected total, current scene
intervals, concatenated composition duration, and available measured narration end.
Rendering is blocked outside ±5% (minimum 2 s) or when a scene would cut speech.
Clip transitions are included in scene time; recording gaps removed between clips
are not added to final-video length. A measured overrun remains visible rather than
being hidden by speed changes or deleted content.

When the voice finishes, `complete-voice` moves the draft's narration start/end onto the
voiced timeline as a new draft version (event `draft.saved`, reason `voice_timing`) if the
draft still has the same scenes and words. An open storyboard with no unsaved edits
reloads itself. "Matches the draft" now means the same scenes, words and timing. In final
review (draft frozen) the old fit-to-slot behaviour remains.

Measured on the microbots narration: 9 scenes, 175 s, every scene speech + ~0.83 s; the
old layout sped s5 to 1.3x and still cut it, and left up to 8.8 s of silence.

## Setup

Model files (about 350 MB) live outside the repo; download once:

```
D=$MENUMOTION_DATA/models/kokoro
curl -L -o $D/kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl -L -o $D/voices-v1.0.bin  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
make tts-build            # KOKORO_MODELS=<folder> to override
```

On the current Data4 mount, use
`make tts-build KOKORO_MODELS=$MENUMOTION_DATA/models/kokoro`.
This stages existing model files; rebuilding does not synthesize speech.

Speed on this laptop's CPU: about 2.7x real time (180 s of narration in about a minute).

## Notes

- phonemizer loads libespeak-ng from a copy in `/tmp`; the sandbox mounts `/tmp` noexec,
  so the image patches it to load the installed library.
- Voices offered: Heart, Bella, Michael, Adam (US), Emma, George (UK).
