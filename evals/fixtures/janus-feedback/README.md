# Synthetic Janus manuscript package

Built from [the test manuscript plan](../../../docs/Test_Manuscript_Plan.md). All results are synthetic and the fictional authors are placeholders.

## Boundary between input and expected output

- `package/` contains only the uploaded manuscript PDF, Video/Lab instructions, references, seven CSVs and ten PNG figures.
- `janus-feedback-upload.zip` contains exactly `package/`, with no enclosing directory. It has one manuscript and no JSON, editable manuscript, storyboard, narration script, generator or answer key.
- `editorial/` holds the six-scene, 125-second storyboard and narration scripts. These are withheld review aids, not planner inputs or the completed evaluation answer key. No audio is supplied.
- `src/manuscript.md` is the editable manuscript text. There is no LaTeX source.
- `manifest.json` records SHA-256 for each input file and stays outside the upload.
- `truth/` holds numerical references, four starter source claims, forbidden claims and the verification report. The proposed 25-claim key and reviewer sign-off are task 1.2.
- `janus-feedback-complete.zip` includes source, editorial aids and truth for local reproducibility. Never upload this archive to assess a planner against withheld answers.

All seven CSVs are retained. `feedback_trials.csv` is required to independently recompute all 27 restricted-mean/capture-fraction summaries and can support trial-level exploration. Every CSV, including the measurement-shaped speed table, is synthetic/model output.

Figures 1–8 are the original quantitative plots, corresponding to the manuscript captions. Figures 9 and 10 add an original Janus-motor schematic and delayed-feedback/replay loop, explicitly labelled synthetic illustrations. They are supplied PNGs, not evidence of a calibrated propulsion mechanism or a Blender scene. No `.blend` file is an accepted upload.

## Build and verify

Use the repository's locked Python workspace. Install Poppler's `pdfinfo` and `pdftotext` tools for PDF checks (Ubuntu: `sudo apt-get install poppler-utils`). From the repository root:

```sh
make setup
make fixture-build
make fixture-verify
```

`fixture-build` reads the committed CSVs and numerical references, rebuilds the PDF/figures/editorial aids/upload, refreshes the illustrative shared-contract fixture's PDF anchors and nested hashes, and runs verification. It does not rerun the simulation. The PDF's creation/modification metadata and upload ZIP's timestamps/permissions are fixed; repeated builds with the pinned libraries are checked for reproducibility. Source Markdown paths point to the figures under `package/`.

`make fixture-package` only refreshes the external checksum manifest and upload ZIP after an intentional input change. `make fixture-verify` checks numerical meaning, PDF pages/quotes, figures, editorial timings, file roles and exact ZIP payload hashes, then refreshes the verification report and complete ZIP. CI runs it in a dedicated job, while ordinary tests also check the upload boundary and reject planted answer files, stale manifests, changed payloads and symlinks.

The committed data were generated with fixed seeds in an earlier NumPy/SciPy environment, recorded in `truth/reference_values.json`. The current locked build/verifier consumes those data without claiming a new simulation or numerical convergence study. Regenerating the data is a separate change requiring review of numerical references and claims.

## Scientific limits

The feedback controller is an explicit bounded proportional heading controller, held for 0.2 seconds between updates. The replay comparator receives the same donor command history with independent initial heading and noise. This is a fixture choice, not a reconstruction or validation of the example lab.

The generated heading-age score is about 0.936 at zero delay, -0.029 at 0.5 rotation times and 0.015 at three rotation times. The proposed half-value at 0.5 rotation times is unsupported and is not used as a claim or acceptance target. Curves and intervals are not clipped.

The translational and rotational diffusion constants are assigned independently, not claimed as a calibrated Stokes-sphere pair. Statistical consistency does not establish convergence, scientific validation, experimental performance or peer review. Variants, the complete scorer, real-paper evaluation and voice recording remain separate tasks.
