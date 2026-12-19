# Storyboard scene selection

## Sketches after narration timing changes (2026-11-19)

The workspace requests `/plan?draft_version=<saved version>` and refreshes that
request after each acknowledged save. The API rebinds normalized motion sketches
to the current scene hash when only narration start/end times have changed. It
compares all other scene fields, including narration text, source references and
visual parameters, before allowing reuse. Content changes keep the original
binding, so stale sketches cannot appear as previews of edited science. Schematic
production applies the same compatibility rule.

Previously, fitting narration changed scene hashes and hid otherwise compatible
sketches. If a rendered still also failed, the player displayed an endless
“Preparing this shot’s sketch” message. Failed, cancelled, timed-out, unsupported
and missing previews now show a non-loading status. A spinner is reserved for
loading preview metadata or queued/running render work.

Regression checks cover timing-only reuse, rejection after content edits, stale
draft versions and terminal preview messages. Owner Chrome check: reload the
storyboard, select Scene 05, and confirm the pitch-offset/full-range sketch appears
and animates over the current narration interval. In Render Preview, a failed
still should show a failure status rather than a preparation spinner.

## Selection and playback

Selecting a scene thumbnail seeks the storyboard to that scene's start while
preserving whether the player is paused or playing. Selecting the current scene
also seeks to its start. Selection alone never starts playback. During playback,
audio and animation jump together, then continue through following scenes.
Natural scene transitions update the selected thumbnail without seeking again.
AI and uploaded narration endpoints return single HTTP byte ranges (`206` and
`Content-Range`) so browsers can seek WAV audio. Responses retain the existing
ownership checks and private cache policy. Unsatisfiable ranges return `416`;
unsupported or malformed range forms receive the complete response.

`WorkspacePanels` sends an explicit selection counter to `AnimaticPlayer`,
separate from scene changes reported by playback. While that selection is being
handled, the previous playback frame cannot overwrite the selected scene.

Validation uses synthetic scenes and audio without live projects or model calls:

```sh
make app-build
pnpm --filter @menumotion/studio test:app
env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/storyboard_browser.py
```

The browser check covers paused selection, forward/backward jumps while playing,
reselecting the current scene, audio synchronization, continuous playback across
scene boundaries, and stopping only at the full storyboard's end. Run
`make stack-up` to serve the rebuilt frontend locally.
