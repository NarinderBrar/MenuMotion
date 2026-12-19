# Synthetic speech source for T10

`voiceover.wav` is mono, 16-bit PCM at 8000 Hz, exactly 125 seconds long. It was
generated locally with Flite's `cmu_us_slt` voice from this project's original
synthetic narration. Each scene was resampled to its editorial target duration.
No person was recorded or imitated. `reference.json` records the source text,
segment boundaries, provenance and WAV SHA-256.

This checked-in source asset keeps variant builds independent of speech-engine
versions and does not add audio to the golden T0 upload. To deliberately
regenerate it on a system with `libflite.so.1` and
`libflite_cmu_us_slt.so.1` installed:

```
uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/build_voiceover.py
```

Flite is from Carnegie Mellon University (http://cmuflite.org). Speech is
synthetic and retimed, suitable for pipeline tests rather than production
narration. Regeneration can change the WAV hash; refresh T10 expectations
explicitly and review the change before committing.
