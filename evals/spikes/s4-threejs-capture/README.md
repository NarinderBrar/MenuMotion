# S4: deterministic Three.js capture

Task 1.9 local feasibility spike. The seeded particle lab is a synthetic template,
not a scientific model. Its browser scene serves both shots and chapter previews.
No production lab runtime or thumbnail cache is implemented here.

From the repository root, with Node/npm, uv and local Google Chrome or Chromium:

```sh
make s4-capture
```

This installs Three.js 0.180.0 from the spike's own npm lockfile, with lifecycle
scripts disabled. The spike is outside the pnpm workspace. Python uses the
repository's locked environment plus pinned Playwright 1.56.0 and Pillow 13.0.0;
the full Manim dependency group and browser downloads are unnecessary. Downloads
are needed on first setup; capture serves only loopback assets and blocks external
page requests. No AI services or paid APIs are used.

To use a different local Chromium executable after installing dependencies:

```sh
UV_CACHE_DIR="$PWD/.cache/uv" PYTHONPATH= PYTHONNOUSERSITE=1 \
  uv run --locked --with playwright==1.56.0 --with pillow==13.0.0 \
  python evals/spikes/s4-threejs-capture/run.py --chromium /path/to/chromium
```

The runner starts an ephemeral loopback HTTP server and launches two separate
headless browser processes. Both use ANGLE SwiftShader and must report SwiftShader
as the WebGL renderer. This establishes CPU software rendering feasibility without
a physical GPU. The Chromium sandbox is left at Playwright's default; this trusted
fixture does not test the gVisor render boundary or execute manuscript code.

`window.__seek(t)` renders synchronously from the initial seed and absolute time;
it rejects negative/nonfinite times. No animation loop, accumulated integration
state, remote textures, fonts, or wall clock is used. Context completion is awaited
with WebGL `finish()` before the canvas screenshot.

Acceptance checks:

- Seed 42, pixel ratio 1, 640×360: eight sample times from 0 to 4 seconds.
- Decode PNGs to RGBA; **tolerance is zero changed pixels and zero channel delta**
  between independent launches. This is a same-machine/browser/software check,
  not a cross-platform or cross-version guarantee.
- Revisit 1.5, 4, 0, 1.5 seconds to check random-access seeking.
- Seed 43 must differ from seed 42; 1.5 seconds must differ from time zero.
  Frames must contain more than 16 colors, guarding against blank captures.
- Three chapters (`initial`, `orbit`, `later`) open fresh pages at 320×180, seek
  to 0, 1.5 and 4 seconds, and capture through the same lab code. Both runs'
  thumbnails must match exactly.

Timestamped `results/*.json` record status, versions, renderer, flags, RGBA hashes,
pixel differences and timings. Any mismatch or browser error exits nonzero; a
report is also saved on failures after the server starts. PNGs go to ignored
`artifacts/<timestamp>/` and are not committed. Timings separate browser startup,
initial page readiness, warm seek/render, seek plus screenshot, and fresh-page
chapter readiness plus capture. Screenshot timing excludes PNG disk writes and
pixel comparison; chapter timing includes those operations, excluding browser
startup and page close. This sparse experiment does not measure encoded video
throughput, peak memory, full-resolution production scenes or GPU speed.

See [recorded findings](results/findings.md). Task 1.8's Safari gate remains open.

API references: [Three.js WebGLRenderer](https://threejs.org/docs/#WebGLRenderer)
and [Playwright browser launch](https://playwright.dev/python/docs/api/class-browsertype).
