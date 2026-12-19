# Local Manim adapter (Task 4.4)

`ManimAdapter` is a reviewed, offline SDK adapter named `manim`. Catalog schemas
and allowed labels are published directly into the planner catalog. No template fits? Supply the author's figure to
`figure_callout@1`; there is no generated-code or provider fallback.

| Template | Required params | Optional params | Input file |
| --- | --- | --- | --- |
| `title_card@1` | `title` | `subtitle` | None |
| `flow_chain@1` | `items` (2–6 strings) | None | None |
| `figure_callout@1` | `figure_id` | `region`, `callouts` (up to 4) | `/input/figure`, PNG |
| `image_compare@1` | `version`, `figure_id`, `comparison_id`, `left_label`, `right_label` | `focus` | `/input/figure` and `/input/comparison`, PNG |
| `equation_build@1` | `equation_id` | None | `/input/equation`, UTF-8 LaTeX |

Input references use `figure`, `comparison` (the paired-image input), or `equation`, a SHA-256 and
private visibility. The corresponding `*_id` is the UUID of the private artifact
in that project. The API checks ID, project, hash, MIME (`image/png` or
`text/plain`) and a 2 MiB byte bound before issuing scoped transfer URLs. The host
checks downloaded bytes and writes only declared files to the read-only input
mount. The sandbox checks names, regular files, sizes and hashes again; figures
are bounded to 16 million pixels. Equations are limited to 2,048 characters and a
reviewed math-command allowlist. TeX I/O and macro definitions are rejected.
There are no network fetches from inside the adapter. `results_ref` is unsupported.

`region` means normalized `[left, top, width, height]` within the image. A region
must have positive area and stay entirely inside `[0,1]`. Callouts occupy the
right side of the safe frame. The adapter never infers evidence labels: catalog
permissions are metadata, and downstream composition stamps the scene's label.

| Tier | Resolution | FPS | Default frames | Minimum font (pixels) |
| --- | --- | --- | --- | --- |
| still | 960 × 540 | 30 | 1 | 24 |
| preview | 640 × 360 | 15 | 30 | 16 |
| final | 1920 × 1080 | 30 | 60 | 48 |

Use `tier_settings()` for defaults. Specs must use the tier's resolution/FPS;
preview/final durations can vary up to 1,800 frames. `plan()` splits sequences into
chunks of at most four frames, preserving the SDK's 2 MiB/file and 8 MiB/chunk
bounds. All tiers output PNGs, including RGB or RGBA according to `alpha`.
Still output shows the declared representative state at 1 second: finished title,
complete chain, figure with every callout/region, or fully assembled equation.
Preview/final progressively reveal components during the first second, then hold.
Frames use absolute timeline indices and the specified seed, so chunk boundaries
do not affect content. No wall-clock text or external data is used.

Pure layout checks conservatively estimate glyph width and line height at the
minimum tier font size; they reject text that would require shrinking below the
minimum. Equations also receive a measured geometry check during rendering.
The sandbox verifies file existence, signatures, PNG IHDR dimensions, alpha,
frame range/count, size and hashes. API completion independently verifies the
exact requested frame set, PNG headers, hashes, bounded envelope and checks
before storage/cache insertion. Unsupported formats, including MP4, are rejected.

The exact adapter version hashes the reviewed adapter Python sources plus the
pinned `manim==0.22.1` string. It never reads installed runtime versions on the
host. Runtime Manim, Python, NumPy, Pillow, Cairo and Pango binding versions go in
`RenderResult.tool_versions`. Rebuild the services base after source changes;
a stale image fails the exact-version check.

The fixed sandbox registry selects `menumotion-render:local` for `compositor` and
`menumotion-manim:local` for `manim`. Reference rendering keeps its previous limits.
Manim uses explicit 2 GiB RAM, 2 CPUs, 128 PIDs, a 175-second container hard kill,
180-second host timeout and 240-second queue job deadline. The existing runner
enforces gVisor, no network/devices/credentials, non-root UID, read-only root/input,
64 MiB scratch and 16 MiB output tmpfs. Larger or highly textured figures can exceed
output/scratch bounds and fail safely. These limits need real-image benchmarking.

Build on the lead's network-enabled machine:

```sh
make rebuild IMAGES="manim matplotlib"
```

With the local PostgreSQL/S3 stack, Docker permission, non-root host user and
`runsc` installed, run the supported template cases at every tier through the real queue:

```sh
MENUMOTION_INTEGRATION=1 env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_manim_integration.py
```

Each case renders every planned chunk, checks stored PNGs and verification checks,
and requests each chunk again to prove cache reuse without a second job. The test
skips unless integration is enabled and the image exists. Offline unit tests need
no Manim; native render tests skip unless importing Manim succeeds:

```sh
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_manim_adapter.py tests/test_adapter_sdk.py
```

The coding sandbox has no network or Manim. Image construction, native rendering,
visual inspection and real-queue integration must be verified by the lead.

## Calibration and visual review (2026-11-11)

Layout minima are glyph heights in output pixels. Manim `font_size` is not a pixel
size: with DejaVu Sans in manim 0.22.1, one unit renders about 1.81 px tall at 1080p
(`font_size` 48 is 87 px), so the adapter divides by `MANIM_PX_PER_FONT_UNIT = 1.81`.
After calibration, glyphs average 0.54 em. Validation estimates 0.6 em and wraps
words with the same function the renderer uses (titles, subtitles and callouts up
to two lines; flow items one line). The renderer then measures the real text width
and fails with a clear check rather than overflowing. A visual review of realistic
stills also moved callout arrows to the highlighted region, and equations now scale
up from the legibility floor to fill the safe area.


## Wave-5 callout review fix

When no `region` is supplied, callouts form a labelled list beside the figure.
Their arrows target distinct, evenly spaced inset positions from top to bottom
along the figure's right (near) edge. These positions indicate list associations,
not inferred scientific regions. With a supplied region, arrows retain the existing
highlighted-region target. The pure `callout_edge_offsets` layout function handles
one to four entries and is also exercised through the renderer's object builder.

Adapter/layout source changes advance the existing source-hashed version and reject
stale images. See [local checks](Local_Live_Checks.md) for verification
and rebuild steps.

## Motion (rich video plan, 2026-11-15)

- Build-up templates (`title_card`, `flow_chain`, `stage_sequence`, `concept_sketch`)
  fade and rise each group in with easing; everything is visible by 60% of the scene
  and then holds. Small layouts scale toward the safe area, a 3% camera push runs over
  the scene, and a gradient backdrop with a soft glow replaces the flat colour.
- `figure_callout` moves a camera over the author figure (`figure_motion.py`): a
  left-to-right wipe, then one stop per callout, cropping and zooming to the plan's
  `region` or to panels found from blank gutters in the figure's ink profile (or a
  left-to-right travel at 1.6x when no panels are found), then a pull-back to the whole
  figure with every callout visible. The callout being explained stays brightest.
  Pixels are only cropped and scaled (zoom at most 2.2x), never altered. Stills show
  the whole figure with all callouts.

## Executable cargo actions (2026-11-17)

`cargo_transport@1` uses `cargo-actions-v1`: three stable object IDs, source IDs,
viewer goal, exact narration anchors and ordered attach/transport/release windows.
Preview simplifies the carrier's layers; final preserves every action and ending
state. See [the complete contract, audit and acceptance notes](Visual_Templates_and_Contracts.md).
Run `make cargo-actions-check` for the synthetic real-queue clips and pixel checks.
The generic advanced parameters editor exposes the full closed parameter document.
This bounded illustrative kit does not supply arbitrary physical simulation.

## Side-by-side image comparison (2026-11-17)

`image_compare@1` holds two full sources or executes a shared relative zoom and
return with full-image overviews. It preserves source aspect ratios, labels both
conditions and explicitly disclaims spatial registration. It has no global camera
push. Both figures must be cited, owned and permitted by author choices.
See [contracts, limits and acceptance](Visual_Templates_and_Contracts.md).
Run `make image-comparison-check` for static and zoom samples through the real queue.

## Equation highlights and pipeline traces (2026-11-17)

`equation_explain@1` splits a cited equation into terms that must reproduce it
exactly, reveals them, then highlights one term at a time with a label quoted from
the narration. `pipeline_trace@1` shows cited stages with intermediate outputs, moves
a token forward along them and highlights a stage, labelled illustrative. Both share
the cargo kit's render path and plan provenance. See
[the contracts and acceptance](Visual_Templates_and_Contracts.md); run
`make explain-actions-check` after rebuilding the Manim image.
