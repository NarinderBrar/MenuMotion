# S4 findings — 2026-11-09

**Task 1.9 passed locally.** Two independent headless Chrome 157.0.8103.38
processes produced identical decoded RGBA pixels for eight 640×360 frames and
three 320×180 chapter thumbnails. Tolerance: zero changed pixels, zero channel
delta. The template does not need to be deferred.

Evidence: [final verification](20261109T123042381901Z.json), generated using
`make s4-capture`. [Initial experiment](20261109T122943454209Z.json) also passed.
PNG files are retained locally under ignored `../artifacts/<timestamp>/`;
the committed reports include decoded pixel hashes and comparisons.

Environment: Linux x86_64, 16 logical CPUs, Python 3.12, Playwright 1.56.0,
Pillow 13.0.0, Three.js r180. WebGL reported:

```text
ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)
```

This is software rendering on the CPU, despite Vulkan appearing in the renderer
string. No physical GPU, GPU provider, AI provider or paid API was required.
The renderer check fails if SwiftShader is not reported.

| Measurement                                        | Samples     | Mean      | Range            |
| -------------------------------------------------- | ----------- | --------- | ---------------- |
| Warm seek/render roundtrip, including WebGL finish | 16 frames   | 2.76 ms   | 2.36–3.47 ms     |
| Warm seek plus canvas screenshot                   | 16 frames   | 64.63 ms  | 48.48–97.26 ms   |
| Fresh-page chapter ready plus capture              | 6 chapters  | 178.53 ms | 167.45–202.22 ms |
| Browser launch                                     | 2 processes | —         | 75.11–484.05 ms  |
| First lab page ready                               | 2 pages     | —         | 271.07–303.64 ms |

The screenshot path corresponds to about 15.5 sampled frames per second at this
resolution, excluding decoding, comparison, disk output and video encoding. It
is not a measured end-to-end video FPS claim. Chapter timing includes decoding
and saving its PNG, but excludes browser launch, page creation/close and comparison.
Each chapter opens a fresh page in the same browser context; this is not a claim
about cold machine or filesystem caches. Three.js compilation occurs on page load.

Random-access seek sequence 1.5 → 4 → 0 → 1.5 matched each run's reference
frames. Changed time and changed seed produced different pixels, and all images
contained more than 16 colors, ruling out a trivially static or blank comparison.
All three chapter presets use the same real scene module and `window.__seek(t)`
as the shot frames, at a smaller resolution. They are a synthetic lab demonstration,
not a scientific simulation or an existing production chapter integration.

Proceed with the CPU path for this small template and remeasure representative
production scenes at target resolution. Exact equality is established only for
this software renderer and browser on this host; hardware GPUs, other operating
systems/browser versions, long simulations and larger scenes remain untested.
Production evidence labels, content-hash cache invalidation and chapter routing
remain later implementation work. This experiment does not change Task 1.8:
Safari/WebKit verification remains open.
