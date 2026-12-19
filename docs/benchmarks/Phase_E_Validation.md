# Phase E validation record

Date: 2026-11-18. Scope: local, bounded engineering validation of scientific
figure choices and their production lifecycle. Scientific author acceptance is
pending. No live models were called and nothing was published.

## Verification results

- The three connected lifecycle cases passed (synthetic, microbots and DARPSP).
- `make verify` passed: 1,413 Python tests, 169 Node tests, 32 Vitest tests,
  lint, formatting, mypy, TypeScript, contracts and production bundles.
- All 87 Phase E unit checks passed.
- The full integration run passed 228 tests; one opt-in live production pilot
  was skipped. The three new lifecycle cases were also run separately, and the
  default `make integration` target now includes the synthetic lifecycle case.
- Both fast cancellation database regressions passed.
- Intake-figure and storyboard browser checks passed.
- Independent affine-model source-value checks passed at all tiers.
- All three exported artifact checks passed: 1920×1080, 120 actual decoded
  frames at 30 fps, four seconds, matching candidate hashes and whole-source endings.

Logs are retained at `.cache/phase-e-lifecycle-all.log`,
`.cache/phase-e-browser.log`, `.cache/phase-e-storyboard-browser.log`,
`.cache/phase-e-artifacts.log`, `.cache/phase-e-verify-final.log` and
`.cache/phase-e-full-integration.log`.

## Reproduce

```sh
make verify
make phase-e-unit-check
make phase-e-integration-check
make figures-browser-check
make storyboard-browser-check
make integration
```

The lifecycle regression uses an isolated PostgreSQL schema and project-private
objects, removed by the integration fixture on completion. The default case
creates three labelled synthetic images. It requires the existing local stack,
gVisor, and current Manim/composition images. Stack rebuilds must finish before
starting these checks.

For a paper regression, first prepare the source using the actual offline parser:

```sh
env -u PYTHONPATH UV_CACHE_DIR=.cache/uv uv run --locked --all-packages \
  python -m scripts.prepare_phase_e_paper \
  --paper '/absolute/path/to/paper.pdf' \
  --output .cache/phase-e/sources/paper.json
MENUMOTION_PHASE_E_SOURCES='[".cache/phase-e/sources/paper.json"]' \
  make phase-e-integration-check
```

Each prepared report retains its PDF hash, parser output, crop bytes, page and
bounding box. The regression verifies the PDF hash and stores the actual PDF
and crops privately. Three crops are required: Keep original, Animate original,
and Exclude. The fixture supplies controlled evidence/plan scaffolding and a
nonblocking historical plan summary; it does **not** pretend the extractive
preview is planning-ready or invoke the host's real evidence/planning providers.
Current source-choice validation, API mutations, approval, snapshots, queue,
workers, adapters, composition, review and downloads execute normally.

## Connected workflow and regression coverage

The executable case is
[test_figure_lifecycle_integration.py](../../tests/test_figure_lifecycle_integration.py).

| Boundary | Checked behavior |
| --- | --- |
| Intake and evidence | Autosaved choices freeze; exclusion retains evidence for other surfaces. |
| Storyboard and preview | Actual private PNG inputs reach sandbox previews; proposal bindings remain tied to scene/source hashes. |
| Unsupported reconstruction | A source image cannot satisfy reconstruction; approval blocks and intent stays `animate` until an explicit edit restores image animation. |
| Approval and production | Approved workflow/evidence persist unchanged in the production snapshot; duplicate active approval is rejected. |
| Cancellation | Cancel before rendering and again before composition; approve the same unchanged storyboard and finish with fresh jobs. |
| Retry | Exhaust an actual leased render attempt, then use the owner retry route and finish. |
| Final review | Final approval requires scene acceptance; fixture acceptances are explicitly technical, not author science review. |
| Export | Download the private final MP4 and verify its bytes against the candidate manifest. Export here means private download, not public release. |
| Stale edits and redo | A stale patch is rejected; changing one scene changes only its render keys. |
| History and reuse | Reuse the other scene's cached chunks and acceptance; invalidate final sign-off; the old candidate download still returns identical bytes. |

`make phase-e-unit-check` covers mixed-parent figure bindings across renderers,
missing inputs, conflicting numeric sources, evidence labels, measured versus
illustrative dynamics, cited equation/data validation, historical hashes and
current-choice approval enforcement. The integration target additionally covers
intake freezes, worker fencing, cancellation, retry limits, autosave races,
preview invalidation, composition and render-cache behavior. These checks have
different scopes; none alone establishes scientific correctness.

## Bugs found and fixed

1. Reapproving an unchanged storyboard after cancellation skipped every cancelled
   render key, leaving production permanently waiting. Scheduling now creates
   fresh jobs for cancelled keys and continues reusing completed cache entries.
   Repeated scheduling remains bounded even when timestamps tie within one
   transaction; cancelled records remain available.
2. A cancelled composition was returned as reusable work for the same revision.
   It now receives a fresh job identity while retaining its content identity and
   old cancelled job record. Successful compositions and active work still reuse
   their existing jobs.

Fast database regressions cover both cases independently of expensive rendering.
No schema, public contract, adapter version or historical candidate was changed.
The API stack was rebuilt through `make stack-up`.
The running container's `production.py` and `compose.py` source hashes matched
the tested workspace exactly after the rebuild.

The storyboard browser check also records actual audio seek events instead of
requiring a polling callback to observe a 300 ms playback window. The test still
checks the target time and continued playback.

## Actual artifacts and scientific review boundaries

The lifecycle produces two two-second scenes per case at 1920×1080. These are
short regression clips, not finished paper videos or reading-time recommendations.
Original sources and the candidate manifest are retained beside each video.

`scripts.review_phase_e_artifacts` verifies the exported video hash, independently
probes 120 decoded frames at 30 fps and four seconds, and decodes exact
frames 0, 15, 30, 59, 60, 75, 90 and 119, checks dimensions/sample count, compares
the static hold and guided action, and compares the ending with the whole-source
preview. It creates a contact sheet and `artifact-review.json`. Pixel checks
use a shared 480×270 raster for the cross-tier ending/framing comparison;
upscaling small preview text to 1080p introduces antialiasing differences that
are unrelated to source extent. Static/action checks use decoded final pixels.
These checks
establish visible movement and whole-source return; they cannot certify that a
focus region is scientifically useful, that every label is readable, or that
the narration is scientifically adequate.

The representative local paper cases are:

| Case | Source and scope | Retained artifacts |
| --- | --- | --- |
| Synthetic | Three explicitly synthetic panels; whole-source hold, guided view and exclusion | [Video](../../.cache/phase-e/synthetic/video.mp4), [contact sheet](../../.cache/phase-e/synthetic/contact-sheet.png), [lifecycle report](../../.cache/phase-e/synthetic/report.json) |
| Microbots | *Magnetic Control of Tubular Catalytic Microbots*; actual parser crops; no recovered trajectories or exact chart reconstruction | [Video](../../.cache/phase-e/microbots/video.mp4), [contact sheet](../../.cache/phase-e/microbots/contact-sheet.png), [lifecycle report](../../.cache/phase-e/microbots/report.json) |
| Image classification | *Dynamic Adaptive Random Projection with Stacking Pseudoinverse Learning for Image Classification*; actual parser crops; no inferred matrix values | [Video](../../.cache/phase-e/darpsp/video.mp4), [contact sheet](../../.cache/phase-e/darpsp/contact-sheet.png), [lifecycle report](../../.cache/phase-e/darpsp/report.json) |

Run `make phase-e-artifact-check` after these three cases. Parser preparation and
rendered files are local evidence, not portable checked-in fixtures. Their paths
are intentionally explicit; a missing file fails the check.

Frozen source PDF hashes:

- Microbots: `sha256:a3d4a8a90b6107740836b377a44cf823beeeee0e8a743585b5f8bb9ca852724a`.
- DARPSP: `sha256:dfb2ba2c540440186a31662407d0bc204e55271feec0635c7841e15fc6491b0f`.

The retained Phase C cargo, distribution and affine-model contact sheets were
also inspected. Cargo starts separate, attaches, moves with the carrier and ends
released at the destination; the illustrative label remains visible. Distribution
plots retain fixed scales, every raw observation, group counts, interval semantics
and an explicit synthetic label. The affine sequence retains equation rows,
fixed axes/units and the computed/no-measurements caption as its curve appears.
The microbots original retains all three source panels and their source labels.
The guided chart retains its original plotted values, error bars, inset and scale
bars; the central zoom temporarily clips axis context, and the ending restores the
whole chart. This is a source-image tour, not a measured trajectory or a new
quantitative comparison. Reading the inset needs a longer hold than the fixture.

DARPSP retains the three confusion-matrix panels, their condition names, cell
labels and separate colour scales in the whole-source ending. The high-frequency
cell text differs in rasterization between preview and final resolution; a shared
lower-resolution framing comparison and visual inspection confirm source extent.
The values remain image pixels, not extracted numeric arrays. A longer hold and
panel-specific author guidance are needed for a useful scientific explanation.

`make model-frames-check` independently rechecked actual curve pixels against the
source equation at all tiers. These existing kit artifacts broaden action review;
they are not newly generated experimental paper results.

## Remaining limits and author handoff

- Real evidence interpretation and model-generated planning were deliberately
  replaced by controlled fixtures. A full live-provider paper production is a
  separate opt-in smoke run, not a test-suite prerequisite.
- Two-second holds exercise timing and cache semantics but are too short for
  careful reading of dense figures. Authors must review hold lengths, focus
  regions, readable labels/legends and scientific context in their own storyboard.
- Mixed-renderer panel splitting is covered by contract tests, not by a new
  complete mixed-panel paper production in these two source-preserving clips.
- Microbots native text contains a known `mm`/`µm` extraction discrepancy.
  Preserving the source image does not resolve that conflict for numerical
  reconstruction. Numeric/units review and author confirmation remain required.
- The two source-preserving paper runs do not establish arbitrary specialist
  reconstruction, full Phase D template generalization, accessibility compliance,
  word-level narration alignment, or author scientific acceptance.
- No publication release or real author approval was created. Fixture API
  approvals test the workflow and disappear with their isolated schemas.

Scientific integrity review follows the installed
[scientific-visualization skill](../../.agents/skills/scientific-visualization/SKILL.md)
and its publication-integrity reference. Scientific Agent Skills attribution is
retained in the [scientific visual contracts](../subsystems/Visual_Templates_and_Contracts.md#scientific-skill-attribution).
