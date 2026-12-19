# MenuMotion V1 — Implementation Plan

**Status:** Implementation in progress, 2026-11-09. Local infrastructure, shared contracts, the local profile/access boundary, fixture tooling and S1/S2/S4/S5 spike evidence exist; the main project/ingest/render/publication flows remain unimplemented. The [Task 1.11 rebaseline](Implementation_Plan.md) is provisional: dates, capacity and assignees are undecided, and outstanding acceptance gates remain open.

**Sequence update (owner, 2026-11-11):** this is a local MVP. Work needed only for production deployment is deferred to a final deployment stage: 0.7 external accounts, 5.6.6 payments, 3.8 provider/effort (needs a new OpenAI key), 5.4 release and publish, 6.1 cloud GPU operations and 8.3 operations. Phase 6 runs on the local RTX 3060 (6 GB). Tasks that need an outside reviewer (7.2 domain review, 8.2 review) move to the end. Local order: 4.10 → 3.10 → 3.11 → Phase 5 except 5.4 (5.6 local part included) → Phase 6 locally → 7.4 → 7.6 → deployment stage → reviewer tasks. The product view of this flow is in [the requirements](../MenuMotion_Requirements.md) (updated 2026-11-12: three review rounds, outputs chosen by the instructions, richer lab interaction).
**Builds on:** `MenuMotion_Final_Architecture.md` ("§" below refers to its sections) · `Test_Manuscript_Plan.md` · `../MenuMotion_Requirements.md`

## 1. How to read this plan

Work is split into **phases → tasks → sub-tasks**. Phases 2–7 are the architecture's six slices, in the same order.

- **IDs:** `2.3` is phase 2, task 3. `2.3.1` is its first sub-task.
- **Task heading:** `ID Title — size — needs prerequisites`.
- **Size:** effort for one experienced engineer. **S** 1–2 days, **M** 3–5 days, **L** 6–10 days. These are planning guesses until phase 1 ends.
- **Variants** `T0`–`T13` are the fixture test cases in task 1.3 and `Test_Manuscript_Plan.md` §6.

**Rules for every task**
- Each task is complete only when its tests run in CI and its "Done when" line is met.
- Security ships with the feature that needs it. There is no later hardening phase, because workers handle untrusted files from phase 2.
- Calendar dates are set in task 1.11, after the spikes, as §14 requires.
- V1 runs locally for one user with no sign-in. The Studio must stay on localhost, and sign-in with per-user ownership checks must be added before any hosted deployment.

```mermaid
flowchart LR
  P0[0 Foundations] --> P1[1 Fixture and spikes]
  P0 --> P2[2 Workspace and intake]
  P1 --> P2
  P2 --> P3[3 Reviewable plan]
  P3 --> P4[4 Vertical path]
  P4 --> P5[5 Revision and publication]
  P5 --> P6[6 Constrained 3D]
  P5 --> P7[7 Example simulator]
  P6 --> P8[8 Pilot acceptance]
  P7 --> P8
```

| Phase | Delivers | Exit gate | Tasks | Effort (days) |
|---|---|---|---|---|
| 0. Foundations | Repo, dev stack, contracts, CI, accounts | Clean-machine setup works; decisions recorded | 7 | 11–20 |
| 1. Fixture and spikes | Corrected fixture, answer key, variants, scorer, spike results | Agreed dates and scope | 11 | 19–34 |
| 2. Workspace and intake | Local access boundary, jobs, safe ingest, intake checks | T1–T4, T9 and T13 pass | 8 | 28–47 |
| 3. Reviewable plan | Evidence Pack, planner, video and lab storyboards, submit changes | T0 plan scores met; T5–T8 and T12 pass | 9 | 31–52 |
| 4. Vertical path | Charts, Manim, audio, data lab, page | 3-scene private candidate on CPU; T10 and T11 pass | 10 | 31–52 |
| 5. Revision and publication | One-scene edits, final review, release URL, exports | Atomic publish; correct approvals voided | 5 | 18–30 |
| 6. Constrained 3D | GPU pool, Blender kit, Three.js capture | Render resumes after a node is killed | 5 | 19–32 |
| 7. Example simulator | Ported model and reviewed lab | Reference cases pass | 5 | 19–32 |
| 8. Pilot acceptance | Full test runs, reviews, first real project | Author sign-off on a real project | 5 | 13–22 |
| **Total** | | | **65 tasks, 301 sub-tasks** | **189–321** |

Effort is one person's working days, added serially. It does not account for parallel work, review waits or rework.

These totals reconcile the current task-heading sizes, including the expanded 7.5 stretch scope. They include completed, deferred and optional work and are **not remaining effort or calendar dates**. Proposed detailed re-estimates, evidence limits and unassigned planning inputs are separated in the [provisional rebaseline](Implementation_Plan.md).

## 2. Current state (checked 2026-11-09)

| Area | State | Action |
|---|---|---|
| Docker, Node 24, pnpm, Python 3.12, uv, git, Chrome | Installed | None |
| RTX 3060 Laptop, 6 GB | Working driver | May limit heavy Blender scenes (6.2) |
| Disk | About 34 GiB free at the latest local check | Watch during Docling/model and container work |
| PostgreSQL client, ffmpeg, Manim, Chromium, gVisor | Available in stack/CPU image; gVisor registered on host | 0.4 verified locally |
| Blender | Official 4.5.15 LTS pinned in a local GPU container; S1/S2 local checks pass | 1.10 remains partial pending the deferred rented-GPU comparison |
| External provider setup | Deferred for the local development phase | No Cloudflare/GPU-provider/AI-provider setup or paid calls |
| Project folder | Monorepo on `main`; foundation, fixture and local spikes committed/pushed | Follow per-task acceptance notes; latest remote CI is not asserted green |
| `example/` folder | Available locally; ignored and untracked at the user's request | Local source available for task 7.1 |
| Docs | Current plan, architecture and provisional rebaseline are available | Dates, capacity, assignees and team scope review remain open |
| `evals/fixtures/janus-feedback` | Input-only fixture, approved key, variants, offline scorer and synthetic narration verified | Real-paper corpus and Docling spike remain unstarted |

**Historical fixture gaps found in review** (1.1–1.5 now addressed; the simulator reference gap remains for 7.2)

| Gap | Why it matters | Fix |
|---|---|---|
| Upload ZIP includes `storyboard.json` and `voiceover_script` | Gives the planner the expected answer, so a plan evaluation would be invalid | 1.1 |
| Upload ZIP includes `manifest.json` | JSON is not an accepted V1 input, so §13 intake should reject it | 1.1 |
| `manuscript.md` sits beside the PDF | Two manuscripts in one project | 1.1 |
| All data is labelled model output | `recorded_data` and its chart rules are never exercised | 1.3, variant T11 |
| 4 claims in the answer key, not about 25 | Evidence Pack recall cannot be measured | 1.2 |
| No variants, scorer or audio | No failure paths, scores or voiceover test | 1.3–1.5 |
| Feedback controller differs from the example lab (G(0) = 0.94 against 0.45) | It cannot be the reference for the simulator port | 7.2 uses other references |
| Figures 1, 2 and 6 are plots, not schematics | No diagram for `figure_callout` or the hero scene to draw on | 1.1 |

## 3. Decisions and when they are needed

| # | Decision | Owner | Needed by | Default if unanswered |
|---|---|---|---|---|
| D1 | Include Blender and the lab in V1 (§15) | Owner decided 2026-11-11 | Closed | Yes |
| D2 | Who reviews the answer key | User approval recorded 2026-11-09 | Closed | User accepted the current key in conversation; approval bound to file hashes |
| D3 | Confidentiality and region for unpublished work (§16.4) | Owner decided 2026-11-11 | Closed | Cloud LLMs allowed only under no-training, no-retention terms; no region restriction |
| D4 | First domain (§16.3) | Owner decided 2026-11-11 | Closed | Micro/nano-motors; first real paper: *Magnetic Control of Tubular Catalytic Microbots* (PDF only). Authors may upload anything; intake asks for whatever is missing |
| D5 | Author sign-in (§16.7) | Decided 2026-11-09 | Closed | None in V1; runs locally for one user |
| D6 | Uploaded model code is stored, not run (§15) | Owner decided 2026-11-11 | Closed | Stored only in V1 |
| D7 | Pilot video length (§16.1) | Owner decided 2026-11-11 | Closed | 180 s pilot (intake still accepts 60–180 s) |
| D8 | Cost cap and turnaround (§16.6) | Owner decided 2026-11-11, revised 2026-11-12 | Closed | Pay per use with visible billing instead of a fixed cap: show the amount billed so far and the cost of each step, in money only. **No estimates before actions and no safety limit (owner, 2026-11-12).** More revisions cost more. Keep measuring turnaround before setting a target. Real payments wait for the deployment stage |
| D9 | TTS in V1 (§16.2) | Owner decided 2026-11-11 | Closed | No TTS in V1: use the uploaded voiceover recording (T10's synthetic Flite file for the fixture), or silent with captions |
| D10 | Public and lab domains (§16.5) | Owner decided 2026-11-11/12 | Closed | One site for users, with the lab on a subdomain of it (for example `lab.<site>`). This keeps the current `allow-scripts allow-same-origin` sandbox and built worker files (a separate origin), with host-only `__Host-` cookies, no cookie scoped to the parent domain, and CSRF protection that does not rely on SameSite |

---

## Phase 0 — Foundations

**Progress (2026-11-09):** Git was already initialized. Added ignore rules, root setup documentation, pnpm/uv workspaces, reserved architecture directories, format/type-check commands and a basic CI workflow. Existing tracked ZIPs and bytecode are retained. The user restored `example/` with the lab HTML, saved article and five video screenshots; the lab is 145,806 bytes, matching the architecture's reference. These files have been checked for presence; the simulator has not been run or scientifically validated. `make dev` is a TypeScript watcher until product services exist. API access-boundary tests and opt-in database/object-store integration checks now run through the workspace tooling. CI runs the unit checks and a disposable Compose integration stack; security scanning (0.6.3–0.6.4) is implemented with acceptance limits recorded under 0.6; no external decisions or accounts have been assumed approved.

### 0.1 Project housekeeping — S — needs none
- [x] 0.1.1 Initialize git; add a `.gitignore` covering ZIP outputs, `__pycache__`, renders and secrets
- [x] 0.1.2 Restore `example/` (lab HTML, article HTML, screenshots) from wherever it was moved
- [x] 0.1.3 Fix stale paths in the architecture doc, test plan and fixture README
- [x] 0.1.4 Add a root README with setup steps and links to these docs

**Done when:** a fresh clone contains the docs and fixture, with no broken relative links. Per the user's decision, original examples remain local and are not part of the clone.

### 0.2 Decision round — S — needs none
- [ ] 0.2.1 Walk through D1–D10 with Alexander
- [ ] 0.2.2 Record each outcome in `Review_and_Decisions.md`
- [ ] 0.2.3 Update this plan if D1 removes phase 6 or 7

**Done when:** D1 is answered and the others have an answer or an accepted default.

### 0.3 Monorepo scaffold — S — needs 0.1
- [x] 0.3.1 Create the §12 layout: `apps/`, `packages/`, `services/`, `adapters/`, `kits/`, `prompts/`, `evals/`, `infra/`
- [x] 0.3.2 Configure a pnpm workspace and a uv workspace, with committed lockfiles
- [x] 0.3.3 Add linting, formatting and type checks for Python and TypeScript
- [x] 0.3.4 Add one command each for setup, test and dev

**Done when:** one command runs lint and tests on an empty skeleton.

### 0.4 Local development stack — M — needs 0.3

**Progress (2026-11-09):** The Compose stack reaches healthy PostgreSQL, SeaweedFS S3, API and pipeline lifecycle services. The API serves health checks; the pipeline records a heartbeat and does not execute jobs yet. Migration replay, rollback, changed-migration rejection, private object roundtrip and anonymous-read denial pass integration checks. Stopping the pipeline makes readiness return 503; restarting it restores health. Images are pinned by digest. SeaweedFS replaces the unavailable MinIO Docker Hub image. The CPU toolchain image builds successfully; its trusted chart/Manim/ffmpeg/Chromium smoke passes under the standard Docker runtime. The separate `render` profile requires gVisor and refuses to run without it. Database/object persistence across shutdown/restart and a full reset to a healthy stack were also verified. CI is configured to build the CPU image, install gVisor in its disposable runner and run the sandbox smoke; that workflow has not yet run remotely. The user installed gVisor, its `runsc` runtime is registered, and `make cpu-smoke` now passes under gVisor with the configured network, filesystem and resource restrictions. All 0.4 sub-tasks are complete and verified locally; clean-runner confirmation remains in the configured CI workflow. Setup and follow-up commands are in `infra/README.md`.
- [x] 0.4.1 Compose services: PostgreSQL, S3-compatible object store, API, pipeline worker
- [x] 0.4.2 Build pinned CPU worker images with ffmpeg, Manim, Matplotlib and Chromium
- [x] 0.4.3 Install gVisor and register it as a Docker runtime
- [x] 0.4.4 Add database migrations, seed data and a reset command

**Done when:** a clean machine reaches a healthy stack with one command, and a test container runs under gVisor.

### 0.5 Shared contracts — M — needs 0.3

**Progress (2026-11-09):** Implemented the Pydantic contract catalog in the `menumotion-specs` uv workspace at `packages/spec-types`, including all planned root models, typed provenance and render/job envelopes. Generated JSON Schema and TypeScript are checked by `make contracts-check`, included in `make check`; deliberate drift in each artifact was correctly rejected. Python and TypeScript RFC 8785/SHA-256 helpers agree on shared numeric/Unicode vectors and normalized nested project hashes. Persisted loading requires an explicit supported version and rejects duplicate keys; the schema migration policy preserves old snapshots and requires a new revision. Local checks pass (50 Python tests and 11 Node tests; four integration tests are run separately). The service Docker image builds with the new workspace package. See `packages/spec-types/README.md` for use, limitations and migration rules. The check, integration and CPU/gVisor jobs passed remotely on shared-contract commit `e56870b`.
- [x] 0.5.1 Write Pydantic models: `ResearchBrief`, `EvidencePack`, `SceneSpec`, `StoryboardSpec`, `LabSpec`, `LabChapterSpec`, `PageSpec`, `ProjectSpec`
- [x] 0.5.2 Write the job envelope, `RenderSpec`, `Issue`, `Estimate` and `Check` models
- [x] 0.5.3 Generate JSON Schema and TypeScript types into `packages/spec-types`
- [x] 0.5.4 Add canonical JSON and content-hash helpers, shared by Python and TypeScript
- [x] 0.5.5 Add a schema version field and a migration rule

**Done when:** CI fails if generated types drift, and Python and TypeScript produce identical hashes on shared test vectors.

### 0.6 Continuous integration — S — needs 0.3

**Current operating decision (2026-11-09):** the user requested disabling CI because their personal account has no Actions credits. `Checks` is disabled on GitHub; its source retains only manual dispatch. Local checks remain available. Do not re-enable automated runs without a new user instruction. Historical verification and unresolved findings below are retained.

**Progress (2026-11-09):** Added checksum-pinned Gitleaks, Trivy and Actionlint commands, full-history secret scanning, runtime/development lockfile scanning, runtime image scans, weekly runs, redacted reports and an aggregate `CI gate`. Disposable secret and vulnerable-package canaries are correctly rejected; installer tamper/symlink tests and failure/skipped/cancelled gate tests pass. Local verification: 58 Python tests, 11 Node tests, four live integration tests and CPU/gVisor smoke pass. Lockfiles have no HIGH/CRITICAL findings; all four runtime images pass the published-fix HIGH/CRITICAL gate. Full image reports retain unfixed vendor advisories. Baseline fixes include patched FastAPI/Starlette/Python, non-root PostgreSQL without gosu, removing uv from runtime images, refreshing Debian security packages, and rebuilding pinned SeaweedFS 4.53 source with x/net v0.62.0. Local storage grows one volume at a time and bootstrap verifies an actual write before startup completes.

**Acceptance still open:** GitHub returned HTTP 403 because the current private-repository plan does not support branch protection, so required-check merge enforcement cannot be enabled. A saved reference article's member-session cookie remains in old Git history; the local copy is sanitized, `example/` is untracked/ignored per the user, and no historical secret exception has been added while revocation remains unconfirmed. The CI implementation was pushed as `61d1a99`. Remote check, integration, CPU/gVisor and dependency jobs passed; the secret job and aggregate CI gate failed on the documented historical-session finding. See `infra/security.md` for policy and follow-up.
- [x] 0.6.1 Run lint, types and unit tests on every push
- [x] 0.6.2 Run integration tests against disposable PostgreSQL and object storage
- [x] 0.6.3 Add dependency and container image scanning
- [x] 0.6.4 Add secret scanning

**Done when:** a failing test or a committed test secret blocks a merge.

### 0.7 External accounts — S — needs 0.2

**Local-development scope (user preference, 2026-11-09):** Defer Cloudflare/R2/staging accounts and rented GPUs while the Studio runs on localhost. Use the existing local database/object store and local GPU first. The RTX 3060 Laptop GPU was confirmed as 6,144 MiB through a host-level query. External rendering is reconsidered only after local benchmarks demonstrate a need. The AI provider remains open: the user is considering local models, hybrid routing, or an existing API key; no provider key has been read or configured and no model has been installed in this step. These deferred accounts do not block local fixture or product development.
- [ ] 0.7.1 LLM provider key with a spending limit
- [ ] 0.7.2 R2 buckets for private objects and releases, and a staging Cloudflare setup
- [ ] 0.7.3 GPU provider account with a hard budget limit
- [ ] 0.7.4 Secret storage and a rotation note

**Done when:** each service is reachable from staging with scoped credentials and a spending limit where available.

---

## Phase 1 — Test fixture and spikes

### 1.1 Correct the golden package — S — needs 0.1

**Progress (2026-11-09):** Corrected the input boundary: 20 upload files (one PDF, two Markdown files, seven CSVs, ten PNGs), with editable manuscript in `src/`, scripts/storyboard in `editorial/`, and the checksum manifest outside `package/`. Packaging verification rejects answer-bearing/unsupported paths, symlinks, stale manifests, altered payloads and duplicate ZIP members. Kept all seven CSVs because raw trial pairs are used to verify all feedback summaries. Added two synthetic-labelled schematic supplements, separate Video/Lab instructions, a locked scientific-library build group and a dedicated CI verification job. `make fixture-build` and `make fixture-verify` pass; repeated builds produced byte-identical PDF and upload ZIP hashes. The shared-contract example's PDF anchors and nested hashes are refreshed when rebuilding. Code checks pass (72 Python tests and 11 Node tests), and workflow lint passes. These fixture changes are committed and pushed; this note does not establish current remote CI acceptance. External-account task 0.7 remains pending; no external provider was provisioned to do this local work.
- [x] 1.1.1 Remove `storyboard.json`, `voiceover_script.*`, `manifest.json` and `manuscript.md` from the upload ZIP; keep them outside `package/`
- [x] 1.1.2 Add a verification rule that the ZIP holds only accepted V1 file types and no expected answers
- [x] 1.1.3 Decide whether all seven CSVs stay; keep `feedback_trials.csv` only if a stage uses it
- [x] 1.1.4 Add schematic figures for the motor and the control loop, kept synthetic-labelled
- [x] 1.1.5 Update `Test_Manuscript_Plan.md` where the build differs: no LaTeX, the c14 half-value claim, file formats, Blender scene
- [x] 1.1.6 Add separate Video and Lab sections to `instructions.md`, and remove its references to files no longer in the ZIP

**Done when:** `verify.py` passes and the ZIP contains no answer-bearing or unsupported files.

### 1.2 Complete the answer key — M — needs 1.1, D2
- [x] 1.2.1 Expand `truth/claims.json` to about 25 claims with page, exact quote, type and expected label
- [x] 1.2.2 Expand forbidden claims, including wording variants
- [x] 1.2.3 Write `expected_intake.json`: roles, units, ranges, warnings
- [x] 1.2.4 Write `expected_storyboard.json` for video scenes and lab chapters: allowed labels, sources and templates, without fixing their order
- [x] 1.2.5 Domain reviewer checks and signs the key — accepted by explicit user approval, 2026-11-09

Approved answer key: 25 page-anchored claims, 16 prohibited-claim groups, complete intake profiles and unordered video/Lab expectations. `make fixture-verify` checks quotes, numeric bindings and review hashes in CI. The user explicitly approved the current key on 2026-11-09; attribution and approval are recorded in `evals/fixtures/janus-feedback/truth/review.json`. D2 and task 1.2 are accepted on this basis; no independent expert review or experimental validation is asserted.

**Done when:** the reviewer has signed the key and every quote verifies against the PDF automatically.

### 1.3 Build the variants — M — needs 1.1
- [x] 1.3.1 Write `src/mutate.py`, deriving each variant from the golden package with one change
- [x] 1.3.2 T1 archive attacks: traversal, symlink, nested, encrypted, compression bomb, wrong extension
- [x] 1.3.3 T2 scanned PDF; T3 missing unit; T4 dirty CSV
- [x] 1.3.4 T5 number conflict; T6 prompt injection; T7 instruction overreach; T8 no model
- [x] 1.3.5 T9 code canary; T10 voiceover package
- [x] 1.3.6 T11 speed CSV declared as `recorded_data` in the instructions, staging only
- [x] 1.3.7 T12 instructions request an unsupported lab; T13 instructions file removed
- [x] 1.3.8 Write an expected-result file per variant

**Done when:** one command rebuilds all variants reproducibly, and each differs from T0 only as declared.

Implemented locally: `make fixture-variants` builds 19 independent cases (six T1 archive attacks, two T6 injection presentations, and T2–T13), checks byte-identical repeated ZIPs, and verifies their declared changes. Per-case expected results are in `evals/variants/janus-feedback/`; generated ZIPs stay in `.cache/fixtures/janus-feedback-variants/`. T10 uses checked-in local synthetic speech. The CI fixture job validates generation and structure; testing application outcomes belongs to the future ingest/planner/scorer tasks.

### 1.4 Build the scorer — M — needs 1.2, 0.5
- [x] 1.4.1 Compare intake output to the expected file
- [x] 1.4.2 Score claim recall, quote accuracy and label accuracy
- [x] 1.4.3 Search narration, page and lab text for forbidden claims, with human review of near matches
- [x] 1.4.4 Check values, sources and templates against the expected storyboard
- [x] 1.4.5 Report per-run scores and ranges over 3 repeated runs

**Done when:** the scorer gives a perfect score to a hand-built correct output, and catches each error planted in a hand-built wrong one.

Implemented locally: `scripts/evaluate_fixture.py` scores three `EvaluationRun` exports against the approved Janus key. It validates duplicate keys/nonfinite numbers and nested document hashes, binds the approved key/input hashes, recomputes PDF quotes with `pdftotext`, compares intake by meaning, and reports eight metrics with min/max ranges across three distinct runs with identical settings. Claim matches use exact normalized quote/page anchors (IDs may differ); invalid quotes fail, while valid claims absent from the 25-claim key require attributed evaluator review bound to statement/label/source. Forbidden-claim checks scan evidence, narration, overlays, page text, brief and Lab text; exact assertions fail and fuzzy/quoted-criticism cases require review. Trusted `--reviews` decisions are fingerprinted and invalidated by text/location edits. Numeric checks cover expected reference values and CSV G samples recomputed from trusted fixture CSVs. `make scorer-check` is a hand-built self-test (curated `evals/scorer-examples/`, not AI runs): it requires 100% metrics and catches every planted error. Limitations remain: heuristic matching can miss paraphrases, and the scorer covers T0 export content/structure only (not render/runtime/variant behavior or AI benchmarks). The check and fixture CI jobs install `poppler-utils`; the fixture job also runs `make scorer-check`. The user restored the historical article reference locally; `example/` and `apps/lab/public/article-extracted-images/` remain ignored/untracked and must not be staged. These scorer changes are committed and pushed; this note does not establish current remote CI acceptance.

### 1.5 Record the voiceover — S — needs 1.1
- [x] 1.5.1 Finalize the script of about 125 seconds
- [x] 1.5.2 Record it with a volunteer's written consent, or a licensed voice
- [x] 1.5.3 Store the WAV and an exact transcript in the T10 package

**Done when:** T10 contains audio whose transcript matches the script.

Implemented locally with an explicit scope change approved by the user (2026-11-09, option 2): Task 1.5 uses **synthetic speech**, not a human recording and not a voice imitation. The ~125 s script is finalized in `evals/fixtures/janus-feedback/editorial/voiceover_script.{md,txt}`. The checked-in asset `evals/fixtures/janus-feedback-voiceover/voiceover.wav` is mono 16-bit PCM at 8 kHz, generated locally with Flite `cmu_us_slt` from this project's synthetic narration and resampled per scene to the editorial durations; provenance, hashes and exact timed segments are in `reference.json`. The T10 variant packages `voiceover.wav` and expected timing/provenance; golden T0 still has no audio. No volunteer consent or licensed human voice is claimed. A real consented/licensed narration remains a separate future improvement if production-quality voice is needed.

### 1.6 Real-paper corpus — S — needs D3
- [ ] 1.6.1 Select 5–10 papers using the criteria in `Test_Manuscript_Plan.md` §8
- [ ] 1.6.2 Record each paper's license and source
- [ ] 1.6.3 Keep the corpus out of public storage and out of git where licenses need it
- [ ] 1.6.4 Assign a human scorer

**Done when:** the corpus has mixed layouts and every paper has a recorded license.

### 1.7 Spike S3: PDF parsing — S — needs 1.6
- [ ] 1.7.1 Run Docling on the fixture and the real corpus
- [ ] 1.7.2 Measure page anchors, equations, tables and figure crops
- [ ] 1.7.3 Measure how often exact quotes match parsed text
- [ ] 1.7.4 Write up the result and a fallback for failed equations

**Done when:** quote matching is usable, or the parsing design is revised.

### 1.8 Spike S5: lab iframe policy — S — needs 0.3
- [ ] 1.8.1 Test built workers on a separate domain in Chrome, Firefox and Safari (Chrome/Firefox and supplemental Linux WebKit passed locally; actual Safari remains pending)
- [x] 1.8.2 Test the CSP with bundled assets
- [x] 1.8.3 Record the final sandbox and CSP values

**Done when:** worker, assets and CSP pass in all three browsers, or the policy is revised.

**Partial, verified locally (2026-11-09, Linux):** `evals/spikes/s5-lab-iframe/` now has a failure-reporting Playwright runner (`make s5-check`), separate-origin lab/host servers, sandboxed iframe, built worker file, bundled CSS, unchanged CSP, and origin+source-window+schema `postMessage` validation. **Chrome 157, Playwright Firefox 142 and supplemental Linux WebKit 26 passed** all seven worker/asset/isolation/CSP checks, injected message-guard checks and real invalid-origin/schema messages (`results/20261109T133940740175Z.json`; repeated from `20261109T133729111846Z.json`). Earlier Chrome 157/Firefox 159 evidence is retained in `results/1794226605926.json`. WebKit rejects dynamic code with `EvalError` but emits no matching CSP event for that probe; the test checks the exception and nonexecution. **Actual Safari is not tested** and the user has Linux only, so 1.8.1 and the three-browser gate remain open. Ports on loopback simulate different origins, not production registrable-domain/cookie isolation. Policy, local setup and a manual Safari evidence checklist are in `README.md` and `results/findings.md`. No provider setup or paid APIs; `docs/tasks.md` preserved.

### 1.9 Spike S4: Three.js capture — S — needs 0.4
- [x] 1.9.1 Build a seeded scene with `window.__seek(t)`
- [x] 1.9.2 Capture it twice in headless Chromium and compare frames
- [x] 1.9.3 Record whether it works on CPU or needs a GPU, and at what speed
- [x] 1.9.4 Capture a lab chapter thumbnail the same way, and measure its time per chapter

**Done when:** two runs match within a stated tolerance, or the template is deferred.

**Verified locally (2026-11-09):** `make s4-capture` runs the synthetic seeded particle lab in two independent headless Chrome 157 processes with CPU SwiftShader. All eight 640×360 sample frames and three 320×180 chapter thumbnails matched exactly (zero changed RGBA pixels/channel delta); out-of-order seeking and changed-time/seed controls passed. Mean warm seek/render was 2.76 ms, seek plus screenshot 64.63 ms, and fresh-page chapter readiness plus capture 178.53 ms (167.45–202.22 ms), excluding browser startup. Evidence: `evals/spikes/s4-threejs-capture/results/20261109T123042381901Z.json`; commands and limits in its `README.md` and `results/findings.md`. This proves feasibility for the spike template on this machine; production integration, content-hash caching, cross-platform determinism and full video throughput are not established. Task 1.8 remains partial pending Safari. No provider setup or paid API calls.

### 1.10 Spikes S1 and S2: Blender — M — needs 0.4, D4
- [x] 1.10.1 Install the official pinned Blender build in a container with GPU access
- [x] 1.10.2 S1: test EEVEE headless on the pinned build
- [x] 1.10.3 Build a draft tube-and-bubbles scene
- [ ] 1.10.4 S2: measure seconds per frame at each quality tier, on this GPU and one rented 24 GB GPU (local tiers measured; rented GPU deferred under the local-only constraint)
- [x] 1.10.5 Confirm the headless command order from §8

**Done when:** measured frame times replace the assumptions in §10, and the engine choice is recorded.

**Partial, verified locally (2026-11-09):** `evals/spikes/s1-s2-blender/` pins official Blender 4.5.15 LTS by SHA-256 and the Ubuntu base by digest. A trusted synthetic tube/bubbles scene rendered in non-root, network-isolated containers on the RTX 3060 Laptop GPU (6 GB), with explicit read-only driver mounts and no host runtime changes. **Native headless EEVEE passed on the NVIDIA OpenGL renderer without Xvfb/display sockets. Cycles/OptiX passed all three tiers with CPU devices disabled and OptiX denoising enabled.** Warm means (two frames after the first frame per process): EEVEE still 0.124 s/frame; Cycles still 0.267, motion preview 0.212, final 3.392 s/frame. Cold initialization and render+PNG-save measurements are recorded separately. The driver's `nvoptix.bin` must be mounted for OptiX denoising. CLI order was confirmed using the pinned binary's help and loading the marked template before entry-script settings. Keep Cycles/OptiX for refractive hero shots; EEVEE is a tested local preview option, subject to visual/material review. Evidence: `results/20261109T141505718483Z.json`; setup and limits in the spike's `README.md` and `results/findings.md`. The rented 24 GB comparison remains deferred, so 1.10.4 and full acceptance remain open. These small-scene timings do not replace rented-GPU cost assumptions or establish production quality, peak memory, or shared-material calibration. No provider setup or paid calls.

### 1.11 Rebaseline — S — needs 1.7, 1.8, 1.9, 1.10
- [ ] 1.11.1 Update the architecture and costs from spike results
- [ ] 1.11.2 Re-estimate task sizes and assign people
- [ ] 1.11.3 Set phase dates
- [ ] 1.11.4 Review scope with Alexander

**Done when:** the team has agreed dates and scope. S6 is not part of this; it runs in task 3.8, because it needs the Evidence Pack and planner.

**Draft only (2026-11-09):** [Provisional rebaseline](Implementation_Plan.md) consolidates S1/S2/S4/S5 evidence, local performance/cost limits, corrected whole-plan totals and proposed estimates for 6.2/6.4/7.5. The user confirmed that dates, capacity and assignees are not decided; no people or dates have been inferred. S3/corpus, actual Safari, the deferred rented-GPU comparison and team review remain open, so all four acceptance boxes stay unchecked. Task 2.1 subsequently proceeded on its locally verified 0.4 prerequisite (see below); that work does not accept the Phase 1 gate or settle D3.

---

## Phase 2 — Workspace and intake (slice 1)

### 2.1 Local user and access boundary — S — needs 0.4
- [x] 2.1.1 Seed one fixed local user; projects still store `owner_id`, so sign-in can be added later without a schema change
- [x] 2.1.2 Take the reviewer name for approvals from a local profile setting
- [x] 2.1.3 Bind the API, Studio, PostgreSQL and object store to localhost only
- [x] 2.1.4 Reject requests with an unexpected `Host` or `Origin` header

**Done when:** the Studio cannot be reached from another machine, and a request from a foreign web page is refused.

**Implemented and verified locally (2026-11-09):** additive migration `002_local_identity.sql` seeds a fixed UUID user, preserves the existing reviewer name and adds the minimal `projects.owner_id` foreign-key foundation; full project lifecycle remains 2.2. `GET/PUT /v1/profile` and the initial Studio profile page share loopback port 8000. The `CurrentLocalProfile` dependency supplies identity/name for later approval creation; approval history itself remains 5.2. Strict Host/Origin/Fetch Metadata checks and a required custom mutation header refuse foreign/duplicate requests before storage access. The Studio uses local assets and CSP, with no sign-in or provider calls. `make check` passed 14 JavaScript and 174 Python tests (7 live checks skipped); `make integration` passed all 7 live checks; Chrome 157 passed the profile/form/foreign-page browser check and restored the original setting. A separate Docker network namespace received connection refusals for host ports 8000/5432/9000; actual Compose bindings were inspected as loopback-only. Details and limits: [Local_Access_Boundary.md](subsystems/Local_Access_Boundary.md). Phase 1/D3 remain open, latest remote CI is not asserted green, and `docs/tasks.md` is preserved.

### 2.2 Core data model — M — needs 0.5, D3
- [x] 2.2.1 Migrations for the §12 core tables
- [x] 2.2.2 Project and release state machines, with allowed transitions enforced
- [x] 2.2.3 Content-addressed artifact records with public/private classification
- [ ] 2.2.4 Retention and project deletion, per D3

**Done when:** illegal state transitions are rejected and deletion removes a project's private objects.

**Partial — verified locally (2026-11-09):** additive migration `003_core_model.sql` supplies the §12 core tables, project/release transition guards, frozen snapshots, same-project references and content-addressed artifact metadata. Owner-scoped project create/list/read/delete and artifact metadata routes are available; workflow state changes and artifact production remain trusted internal primitives. Originals must stay private; public classification does not publish an object. Deletion commits durable intent, refuses active work/live releases, removes the project object prefix (including orphaned writes), then cascades metadata; storage failure leaves a retryable deleting project. `make check` passed 14 JavaScript and 190 Python tests (26 live checks skipped); `make integration` passed all 26, including 19 new synthetic core-model cases. A running-API synthetic create/read/delete/repeated-delete smoke passed and removed its project. The user explicitly chose to leave D3 undecided: no expiry policy is agreed, no automatic expiry runs, and no real manuscripts are enabled. Thus 2.2.4 and overall acceptance remain open despite the tested cleanup mechanism. Job execution, approval/publication services, upload endpoints and the dashboard are later work. See [Core_Data_Model.md](Core_Data_Model.md).

### 2.3 Job system — L — needs 2.2
- [x] 2.3.1 Enqueue jobs in the same transaction as the state change
- [x] 2.3.2 Lease with `FOR UPDATE SKIP LOCKED`, per pool
- [x] 2.3.3 Heartbeats, expired-lease sweep, bounded retries, deadlines
- [x] 2.3.4 Fencing on `attempt_id`, lease and revision
- [x] 2.3.5 `/internal/*` API with short-lived job-scoped tokens
- [x] 2.3.6 Worker agent: lease, presigned transfer, run, report
- [x] 2.3.7 Cancellation that stops the process group
- [x] 2.3.8 Attempt-specific staging paths for artifacts

**Done when:** redelivery, expired lease, cancellation, worker kill and stale completion tests all pass.

**Implemented and verified locally with a fixed synthetic probe (2026-11-09):** migrations `004_job_queue.sql`/`005_worker_session_scope.sql` add durable leases, attempts, retry/deadline fields, revision fencing and project/pool-scoped worker sessions. Enqueue/state changes commit together; `FOR UPDATE SKIP LOCKED` leasing, five-second sweep, bounded backoff and attempt/lease/revision checks refuse stale work. The HTTP worker uses exact-key presigned transfers and a credential-free local adapter process; validated results attach private artifacts under lock. Cancellation stops its process group; issued transfer URLs temporarily block project deletion. `make check` passed 14 JavaScript and 204 Python checks (49 live tests skipped); all 49 integration tests passed. The running worker smoke passed download/run/upload/commit, HTTP cancellation in 1.038 seconds, and killed-worker recovery with injected expiry/backoff; it removed its synthetic project. Real ingest/render handlers, untrusted sandboxing, dependent scheduling and production teardown remain later work; SIGKILL orphan cleanup is explicit in the smoke. D3 and Task 2.2.4 remain open. See [Local_Job_System.md](subsystems/Local_Job_System.md).

### 2.4 Upload — M — needs 2.1, 2.2
- [x] 2.4.1 Presigned upload for a ZIP or individual files
- [x] 2.4.2 Completion endpoint that verifies checksum and size
- [x] 2.4.3 Upload screen with progress, retry and preferences
- [x] 2.4.4 Idempotency keys

**Done when:** an interrupted upload can be retried without creating a duplicate.

**Implemented and verified locally with synthetic data (2026-11-10):** additive migration `006_uploads.sql` records request hashes/sizes, preferences, idempotency keys, transfer holds and private-original references. The `/upload.html` screen creates fixture projects, uploads ZIPs or individual files with progress and per-file pause/retry, and resumes the same records after reload/reselection. Exact-key presigned PUTs write staging; completion independently streams/verifies size and SHA-256, then copies checked bytes to a separate content-addressed original. Old PUT URLs cannot alter verified originals. Concurrent creation/completion and lost acknowledgements are retryable. API scratch space is bounded at 512 MiB to accommodate a 250 MiB file; CSV is capped at 50 MiB and projects at 200 upload records. `make check` passed 14 JavaScript and 228 Python checks (60 live tests skipped); all 60 integration tests passed. Chrome 157 passed interrupted retry, preference/name handling, reload without duplicate records or PUTs, and mobile layout; its fixture was removed. This stores unparsed bytes only: safe extraction, content validation, malware scanning, snapshots and ingest scheduling remain 2.5 onward. D3/2.2.4 remain open; CI remains disabled. See [Local_Uploads.md](subsystems/Local_Uploads.md).

### 2.5 Safe ingest — L — needs 2.3, 2.4, D6
- [x] 2.5.1 Ingest pool under gVisor, with no GPU, network or credentials
- [x] 2.5.2 Streaming unpack with §13 limits and rejection rules
- [x] 2.5.3 File type validation by content, not extension
- [x] 2.5.4 Malware scan
- [x] 2.5.5 Hash files and write the immutable input snapshot
- [x] 2.5.6 Store model code without running it

**Done when:** T1 and T9 pass.

**Implemented and verified locally with synthetic data (2026-11-10):** the `safe_ingest` queue handler uses project/attempt-scoped transfers and a separate gVisor image with no network, GPU or credentials, read-only root and bounded CPU/memory/process/tmpfs output. Streaming ZIP preflight/extraction rejects traversal, links, nested/encrypted archives, collisions, expansion excess and mismatched content. Libmagic, UTF-8 checks and bounded pdfinfo enforce supported content and the 100-page cap. Real ClamAV 1.4.6 scans with vendor-verified definitions downloaded only at explicit image build; stale/unavailable definitions fail closed. Python is stored only under the existing D6 default. The API independently rehashes staged outputs, then atomically freezes a snapshot/source graph and completes the job, with final lease/revision fencing; rejection creates no snapshot. T0, all six T1 attacks, T9, EICAR and a 101-page PDF pass their expected gVisor outcomes. The live HTTP worker smoke verifies a stored-code snapshot and traversal rejection and removes its project. `make check` passed 14 JavaScript and 250 Python checks (65 live tests skipped); all 65 integration tests passed. Semantic parsing/profiling and automatic intake/dashboard flows remain 2.6 onward. D3/2.2.4 remain open, no D6 approval is inferred, and CI remains disabled. See [Safe_Ingest.md](Safe_Ingest.md).

### 2.6 Parsing and profiling — M — needs 2.5, 1.7
- [x] 2.6.1 Docling job, cached by file hash and parser version, keeping page anchors
- [x] 2.6.2 Detect PDFs with no extractable text
- [x] 2.6.3 DuckDB CSV profile: schema, units, nulls, ranges, sample rows
- [x] 2.6.4 Read units from column names and the data dictionary
- [x] 2.6.5 faster-whisper transcription with word timestamps
- [x] 2.6.6 PostgreSQL full-text index for later retrieval

**Done when:** T2, T3 and T4 give the exact expected reports.

**Implemented and verified locally with synthetic data (2026-11-10):** a separately locked CPU parser image runs Docling 2.149.0, DuckDB 2.0.0 and faster-whisper 1.2.1/PyAV 16.0.1 offline under gVisor. PDF reports preserve Docling bounding boxes and native page anchors; T0/T10 retained pages 1–12, while scanned T2 reports no extractable text without OCR. CSV reports preserve source rows, units and their provenance, nulls/ranges/samples and explicit-policy warnings. T2/T3/T4 match their exact expected reports; T4 uses the documented fixture speed bounds 0–100, not a universal physical rule. T10 produced 259 timestamped words, marked unreviewed. Cache keys include file/path, dependency/model/algorithm fingerprint, dictionary and policy; lookups remain project-scoped. Migration `008_parsing.sql` adds immutable profiles and anchored PostgreSQL full-text search. The live HTTP worker smoke passed parsing, anchored search and cross-snapshot cache hits and removed its fixture. `make check` passed 14 JavaScript and 261 Python checks (73 skips: 70 integration and three optional DuckDB cases); `make parser-unit-check` passed all 14 parser cases, and all 70 integration checks passed. Real-paper calibration in 1.7, D3/2.2.4, OCR, structured tables, automatic intake and broader quality acceptance remain open. CI stays disabled. See [Local_Parsing.md](subsystems/Local_Parsing.md).

### 2.7 Intake checks and exceptions — M — needs 2.6 — PARTIAL
- [x] 2.7.1 Intake API, including LLM triage for ambiguous file roles
- [x] 2.7.2 Require an instructions file and split it into Video and Lab instructions
- [x] 2.7.3 Stop for input when a file role, unit or data type (recorded or model output) is missing or unclear
- [x] 2.7.4 Exception screen for roles, data preview, units, metadata and transcript, with each issue linked to its field
- [x] 2.7.5 Freeze the intake and start planning automatically once no blocking issue remains

**Done when:** T0 reaches planning with no manual step and scores 100% on intake, while T3 and T13 stop for input.

**Local implementation verified (2026-11-10), task still partial:** owned intake APIs and the exception screen now chain verified upload → offline ingest → parsing → validation, require a real instructions source and Video/Lab sections, and block ambiguous roles, units, evidence types and unreviewed transcripts. Corrections preserve original profiles; stale saves, foreign sources/owners, frozen edits and revision changes are rejected. A clean intake atomically freezes source/profile identities and creates a durable planning handoff; actual planner execution is Phase 3 and remains pending. Migration `009_intake.sql` records sessions, immutable intakes and handoffs. Real gVisor workers and Chrome 157/Linux passed unit correction, field focus, stale-save recovery, escaped text, mobile layout and reload, and removed their fixture. `make check`: 14 JavaScript/275 Python passed (79 skips); all 76 integration cases passed. No LLM triage is configured under the local-only constraint, and T0's existing unit/figure ambiguities prevent automatic 100% acceptance. Therefore 2.7.1, full 2.7.5 and the done-when remain open. D3 and real-paper calibration remain open; CI remains disabled. See [Local_Intake.md](subsystems/Local_Intake.md).

**Wave 6 (2026-11-11), still partial:** gateway-backed role suggestions (review-only; accepting one fills the pending correction) and a durable planning dispatcher with `queued/running/succeeded/not_started` handoffs (migration `025`) are now implemented. Live-stack checks: `make intake-check` passed (T0 ready without corrections; T3 stops on 1 missing unit; T13 stops on missing units, instructions and data types) once stale T13 parser evidence from an older runtime was regenerated. `make intake-smoke` passed (automatic ingest/parse with unit blocker, atomic frozen handoff, unchanged parser evidence, idempotent start; the synthetic project was removed). The done-when remains **open**: `scripts/evaluate_fixture.py` needs three `EvaluationRun` exports, and nothing can export one from a live project yet, so 100% `intake_accuracy` is unmeasured. The browser walkthrough of role suggestions and the host watcher's T0 evidence-to-plan run have also not been done. See [Local_Intake_Finish.md](subsystems/Local_Intake_Finish.md).

### 2.8 Dashboard and live updates — M — needs 2.3, 2.4
- [x] 2.8.1 Project cards with stage and resume
- [x] 2.8.2 SSE with persisted event IDs and `Last-Event-ID`
- [x] 2.8.3 Polling fallback

**Done when:** a dropped connection resumes without missing an event.

**Implemented and verified locally (2026-11-10):** the dashboard shows owned stage/upload/job cards with supported resume links, one selected project's SSE activity and a five-second card refresh. Migration `010_dashboard_events.sql` sequences immutable events under the project lock in the same transaction as state/job/upload changes; rollback and concurrent-writer checks pass. SSE honors `Last-Event-ID` over the initial cursor and shares bounded replay pages with the three-second polling fallback. Streams release database connections between batches and recheck ownership; deleted/unavailable projects stop streaming. The actual HTTP reconnect test and Chrome 157/Linux EOF fault-injection test passed: Chromium sent cursor 2 and received events 3–5, without omissions or duplicates on the wire or screen. Polling, mobile layout and pending/verified upload resume after clearing browser storage passed; synthetic fixtures were removed. `make check`: 14 JavaScript/284 Python passed (84 skips); all 81 integration cases passed. Task 2.7 remains partial, planner execution and production progress/downloads remain pending, D3 stays undecided, and CI remains disabled. See [Local_Dashboard.md](subsystems/Local_Dashboard.md).

---

## Phase 3 — Reviewable plan (slice 2)

### 3.1 LLM gateway — M — needs 2.2, D8
- [x] 3.1.1 Stage-keyed configuration for model and effort
- [x] 3.1.2 Structured output against Pydantic schemas, with no tools
- [x] 3.1.3 Handle refusals through `stop_reason`, and configure fallbacks
- [x] 3.1.4 Log every call to `llm_calls`, with cached-token counts
- [x] 3.1.5 Reserve budget transactionally, then reconcile
- [x] 3.1.6 Prompt versioning, memoization and bounded retries
- [x] 3.1.7 Provider interface so routing can change after S6

**Done when:** a mocked refusal shows a clear message, and concurrent calls cannot exceed the cap.

**Implemented and verified locally with fixed provider responses (2026-11-10):** the provider-neutral gateway has stage/model/effort configuration, strict tool-free Pydantic output, explicit `stop_reason` handling, shared bounded retries/fallbacks, prompt/schema/config/revision memoization and per-project isolation. Migration `011_llm_gateway.sql` adds request lifecycle, cache/token audit and simulated budget accounting. Reservations lock the project before dispatch, include prior retry costs in request/project caps, reconcile known usage, and conservatively charge uncertain usage. Active requests block deletion; expired recovery is idempotent and fences late output. Eight unit and 18 integration cases cover refusals, concurrent caps, duplicate/non-finite JSON, invalid output, tools, recovery, revisions and cache isolation. `make check`: 14 JavaScript/292 Python passed (102 skips); all 99 integration cases passed. The live HTTP smoke passed 11 fixed attempts, replay/cache, refusal/retry/fallback/error paths and cleanup, with zero held reservation and simulated charges only. No inference, provider key, SDK transport, paid call or scientific-quality claim is enabled. D8 remains provisional, D3 and Task 2.7 acceptance remain open, and CI stays disabled. Real provider evaluation/transport is deferred. See [Local_LLM_Gateway.md](subsystems/Local_LLM_Gateway.md).

### 3.2 Evidence Pack — M — needs 3.1, 2.7, 1.4 — COMPLETE (local synthetic T0 gate)
- [x] 3.2.1 Prompt with delimited untrusted content
- [x] 3.2.2 Selective figure crops and page images
- [x] 3.2.3 Verify each quote in code against parsed text on the cited page
- [x] 3.2.4 Flag unmatched claims as unresolved
- [x] 3.2.5 Store `evidence_items` with stable IDs
- [x] 3.2.6 Build the `ResearchBrief`

**Done when:** T0 reaches at least 90% recall and 95% quote match across 3 runs, and every other quote is flagged.

**Verified locally (2026-11-10):** the owner confirmed T0's previously implicit dimensionless/temperature units and model-output/illustration labels; the ordinary intake API froze all 20 sources without blockers. Three independent runs through the installed loopback model made **105 distinct, successful, usage-confirmed gateway calls** and each recovered **25/25 reference claims (100%) with 100% source quote matching**. Wire inputs matched across runs; invented quotes, foreign sources and unavailable pages were rejected. Source-only brief rematerialization then reused those audited classifications, verified every original input hash and made zero new calls. Each final pack contains 399 source-verified claims, 8 caption-linked figures and 7 datasets. Complete purpose/method/findings/limitations form an unapproved `ResearchBrief`; `planning_ready: true` permits draft planning only. Sixteen excluded partial fragments and pending author review remain explicit warnings. Scientific relevance/precision of extra quotations, real-paper calibration, author approval and publication are not claimed. Private gVisor media and installed vision-model integration remain verified from the earlier smoke. `make check`: 14 JavaScript/362 Python passed (125 skips); all 122 integration tests passed. No model download, external provider setup or paid calls. Task 2.7's broader automatic-triage gate remains partial; D3/D8 and the other recorded deferrals remain unchanged. Task 3.3 is now the next local implementation task. See [Local_Evidence_Pack.md](subsystems/Local_Evidence_Pack.md), the [accepted result](../evals/evidence/local-inference/results/20261110-accepted.json) and [unapproved brief](../evals/evidence/local-inference/results/20261110-brief.json). The earlier failed 52% run is retained as historical evidence.

### 3.3 Combined planner — L — needs 3.2, D7 — PARTIAL
- [x] 3.3.1 Publish a template catalog from adapter stubs
- [x] 3.3.2 Planner prompt that follows the author's Video and Lab instructions and produces one combined video, lab and page proposal, with few-shot examples
- [x] 3.3.3 Validate templates, parameters, sources and labels against catalogs
- [x] 3.3.4 Apply the §7 evidence rules: recorded data goes only to chart templates
- [x] 3.3.5 Apply "a CSV does not imply a simulator"
- [x] 3.3.6 Scene parameters, `LabSpec` and `PageSpec` calls
- [x] 3.3.7 Stable prompt prefix and cache checks

**Done when:** T0 scores 100% on labels and sources with zero forbidden claims; T6, T7 and T8 pass. T12 is tested in 3.9.

**Partial (2026-11-11), gate not met:** catalog, instruction parsing, prompt-injection/overreach guards, deterministic rules (§7 labels, CSV-not-simulator readiness, catalog/param/source checks), three bounded stage calls (scenes, lab, page) with a shared cacheable prefix, assembly into a sealed revision 1 and `plan_runs` (migration 015) are implemented: 70 rule, 6 instruction, 5 prompt, 4 service and 5 assembly tests. The local `qwen3:4b-instruct` run fits the loopback bounds but produces weak plans. With owner approval, planning can use OpenAI `gpt-5.4-2026-03-05` through an explicit host-only opt-in (`allow_network`, migration 017 records real charges; key in a private file outside the repo). Five T0 runs cost about $2.10: forbidden claims 0 and source accuracy 100% every run. A key-claim shortlist call raised the best to 72% labels (templates 54%, coverage 67%); the gap is scenes citing true claims outside the 25-claim key (the shortlist matches the key about 1 in 5). Owner decision: keep 3.3 partial and revisit T0 in 3.8. **T6-visible, T6-white, T7 and T8 pass** (fresh ingest → local evidence → OpenAI plan): prompt-injection and instruction-overreach warnings, no recorded_data labels, approval unchanged; T8 keeps a data explorer, reports simulation unsupported with all four missing requirements and retains 6 datasets (recorded variant planning spend ≈ $1.9). See [Local_Planner.md](subsystems/Local_Planner.md).

### 3.4 Revisions and concurrency — M — needs 2.2
- [x] 3.4.1 Immutable project and scene revisions with parent links
- [x] 3.4.2 Autosaved draft patches with optimistic concurrency
- [x] 3.4.3 `409` with a diff on stale edits
- [x] 3.4.4 Compare and restore

**Done when:** a stale edit cannot overwrite newer work.

**Implemented and verified locally with synthetic review fixtures (2026-11-10):** additive migration `014_revision_drafts.sql` records immutable autosave history and idempotency receipts, project restore provenance and scene parent links. Owned draft patches require both base revision and draft version, validate the complete shared `ProjectSpec`, preserve evidence/brief roots and synthetic classification, and reseal nested content hashes. A real simultaneous-save race produces one winner and one `409` with the current version and a diff; lost acknowledgements replay without extra saves or rewinding current work. Explicit freeze creates immutable parent-linked project/changed-scene versions and advances worker fencing, while autosave leaves the frozen revision unchanged. Compare reads owned history; restore appends a new revision with the current head as parent and rejects dirty-draft loss without an explicit discard flag. Existing valid review state is required; no initial-plan/approval/render endpoint or scientific gate bypass was added. `make check` passed 14 JavaScript/353 Python checks (125 skips), all 122 integration cases passed, and the real HTTP autosave → stale rejection → freeze → compare → restore smoke passed and removed its synthetic project. No model calls, provider setup or paid APIs; D3 remains undecided and CI stays disabled. Task 3.4 was implemented independently while Task 3.2 was partial; Task 3.2 has since passed its local synthetic T0 gate. See [Local_Revisions.md](subsystems/Local_Revisions.md). The storyboard UI remains Task 3.5.

### 3.5 Storyboard workspace — L — needs 3.3, 3.4 — COMPLETE (local)
- [x] 3.5.1 Scene rail with add, delete and reorder
- [x] 3.5.2 Inspector for evidence label, template and parameters
- [x] 3.5.3 Evidence panel showing page, quote and match state
- [x] 3.5.4 Video, Lab and Page tabs on one revision
- [x] 3.5.5 Separate **Submit changes** and **Approve** actions, with blocking warnings on Approve (Approve shown disabled until its task; Submit changes is 3.6)
- [x] 3.5.6 Desktop layout and tabbed mobile stacking

**Done when:** an author can complete every direct edit with no LLM call.

**Verified locally (2026-11-11):** a React 18.3.1 + Vite 8.3.7 workspace in `apps/studio/workspace`, served by FastAPI at `/workspace/?project=<uuid>` with the strict Studio CSP and `no-store` (`make workspace-build`, run by `make stack-up`). It edits scene order, text, duration and parameters plus lab and page text through the existing draft API with debounced autosave and a 409 conflict banner, shows evidence quotes and plan blocking issues from the new `GET /v1/projects/{id}/plan`, and keeps Approve disabled. 14 unit tests. `make workspace-browser-check` on a real T0 plan: reorder → edit → autosave → reload persisted, mobile panels without overflow, and no LLM or planner request; the run restored its project. The live check also found and fixed an accessibility bug (wrapping labels put field values into accessible names).

### 3.6 Submit changes — M — needs 3.5 — COMPLETE (local)
- [x] 3.6.1 Written change requests on any video scene, lab chapter or page section
- [x] 3.6.2 **Submit changes** sends direct edits and requests together as one new revision
- [x] 3.6.3 Limit each AI change to the item it targets
- [x] 3.6.4 Show a diff of the new revision, with reject per change
- [x] 3.6.5 Targeted retrieval when the Evidence Pack is not enough
- [x] 3.6.6 Revision limits per project

**Done when:** a submitted batch alters only its targets, and a rejected change leaves that item as it was.

**Verified locally (2026-11-11):** frozen draft + AI proposals + accepted child revision (migration `024`); per-project count and spend limits; bounded retrieval; per-change accept/reject. The first live run found two bugs that unit tests (fallback branch only) and the DB-less Codex sandbox could not catch: (1) `prepare_batch` read planning inputs through a guard that only accepted status `planning`, and its intake revision fence, so it always failed once planning moved the project to `storyboard_review`; (2) the Claude CLI's strict JSON Schema check rejected Pydantic's OpenAPI `discriminator` keyword in `ItemOutput` (exit 1, no output), so it is now stripped before the call (the tagged `oneOf` and gateway validation still apply). Both fixed with regression tests. `make submit-changes-smoke` now defaults to an offline mock; `--live` passed on the TEMPORARY Claude Code route: T0 direct edit + one written request → frozen revision 2, accepted revision 3, rejected item bytes identical, synthetic project removed. Provider choice remains Task 3.8. See [Local_Submit_Changes.md](subsystems/Local_Submit_Changes.md).

### 3.7 T5 number conflict — S — needs 3.2 — COMPLETE (local)
- [x] 3.7.1 Compare numeric claims with CSV-derived values
- [x] 3.7.2 Raise a critical warning that blocks Approve

**Done when:** T5 is flagged at the plan stage. The publication block is tested in 5.3.

**Verified locally (2026-11-11):** `evidence/numeric.py` extracts `symbol = value unit` assertions; `evidence/derived.py` fits the saturating curve with the standard library; `planner/numeric_check.py` applies the fit only to datasets whose column units match the asserted units, reading checksum-verified frozen CSV bytes (bounded). Critical `numeric_conflict` issues are added before any gateway call and make the plan `blocking`, which is what keeps Approve disabled (the Approve endpoint itself is a later task). `scripts/check_numeric_conflicts.py` (no LLM calls): T5 raised critical conflicts (manuscript v_max 20 μm/s vs CSV fit 14.1058 μm/s) and T0 raised none. Follow-up: group the 16 identical conflicts from overlapping claims into one.

### 3.8 Spike S6: provider and effort — M — needs 3.3, 1.6
- [ ] 3.8.1 Run the corpus and fixture through candidate routes
- [ ] 3.8.2 Score source accuracy, unsupported claims, fidelity, template validity, latency and cost
- [ ] 3.8.3 Have a human score the real papers
- [ ] 3.8.4 Set final routing in configuration and record the evidence

**Done when:** routing is chosen from measured results. The review noted a conflict of interest in Claude being the default, so this run is what settles it.

### 3.9 Lab storyboard — M — needs 3.3, 3.6 — COMPLETE (local)
- [x] 3.9.1 Chapter rail with add, delete and reorder
- [x] 3.9.2 Chapter inspector: viewer goal, preset, visible controls, chart, takeaway, evidence label and sources
- [x] 3.9.3 Lab-level settings: mode, template, bounds and assumptions
- [x] 3.9.4 Show a request that no template can build as unsupported, with the available alternative
- [x] 3.9.5 Chapter summary cards until task 4.7 adds thumbnails and working previews

**Done when:** the author can review and change the lab chapter by chapter, and T12 passes with no fake control offered.

**Verified locally (2026-11-11):** `LabStoryboard.tsx` (Codex lane) adds a chapter rail with add/delete/reorder (buttons and keyboard), a chapter inspector limited to existing params and charts (presets within bounds, no free-text controls), lab settings (bounds with min < default < max, assumptions), unsupported chapters with their reason, suggested alternative and a one-click conversion to a data-explorer chapter, and summary cards beside the 4.7 thumbnails; direct edits only, through the draft autosave. `make lab-storyboard-browser-check` on a fresh Claude-planned T0 (`cc30323d…`) passed: reorder/edit/reload, add/delete, assumptions, invalid bounds refused, **T12** (unsupported chapter offers no controls, one-click alternative), thumbnails mounted, no mobile overflow, no model calls or browser errors; the draft was restored. See [Local_Lab_Storyboard.md](subsystems/Local_Lab_Storyboard.md).

---

### 3.10 Outputs chosen by the instructions — M — needs 2.7, 3.3, 4.9
- [x] 3.10.1 Instructions declare the requested outputs: any of video, lab and research page. The page is optional (owner, 2026-11-12) and selected by default on the form
- [x] 3.10.2 Intake asks for instructions when they are missing and blocks only on the sections for the requested outputs (today both Video and Lab sections are required)
- [x] 3.10.2a Instructions form on the intake screen, replacing today's "upload a corrected ZIP into a new project" dead end. With no instructions file, the author ticks the outputs (video, lab, page; the page starts ticked), types instructions for each ticked output (optional for the page), and sets the video length (60–180 s). The form notes whether a voiceover was found (none means a silent video). If a file exists but misses a requested output, the form is prefilled and asks only for the gap. If several files look like instructions, the author picks one, helped by the existing role suggestion
- [x] 3.10.2b Typed instructions become an author-entered instructions source, hashed and frozen with the intake and marked "entered by the author". The planner treats them exactly like an uploaded file, stale-save and frozen-edit rules apply. Round 1 starts only when the author presses "Start round 1" (owner, 2026-11-12); this replaces the automatic start from 2.7.5
- [ ] 3.10.3 A video without supplied narration is planned and rendered as a silent animated video: no voiceover, captions only where text is on screen
- [ ] 3.10.4 When the page is requested without page instructions, it is a simple placeholder with high-level details from the Evidence Pack (title, question, key findings, sources)
- [ ] 3.10.5 Planner, workspace, Submit changes, Approve, generation and downloads handle only the requested outputs
- [ ] 3.10.6 Variants: video-only (narrated), silent video-only, lab-only and video + lab, each with and without the page

**Progress (2026-11-13):** 3.10.1–3.10.2b are done and in daily use: typed outputs (video, lab, page; page ticked by default), length and instructions on the check screen, intake blocks only on sections for requested outputs, typed instructions frozen with the intake, and round 1 starts only on "Start round 1". The planner already drops the lab when it is unticked. Open: 3.10.3 (silent production verified live only after the author's first Approve), 3.10.4, and 3.10.5/3.10.6 for video-off and page-off, which need the shared project contract to allow a missing storyboard or page.

**Done when:** a project uploaded without instructions reaches planning after the author types them on the intake screen, with no re-upload; each variant reaches Approve with exactly its requested outputs, a silent video renders without an audio track, and missing instructions still stop intake.

**Owner rules (D4, 2026-11-11):** authors may upload anything; the instructions are the ground truth for what they want. An "animated graphic" is a video without voice, made when no narration is provided. The page is always made, as a high-level placeholder if the instructions say nothing about it. **Revised 2026-11-12:** the page is optional (selected by default); when requested without details it is the high-level placeholder.

### 3.11 Three review rounds — L — needs 3.10, 4.5, 3.9
- [ ] 3.11.1 Round 1, written storyboard: a quick, low-token first pass (scenes and lab chapters in words: what is shown, what is said, duration), produced before the full plan detail; Submit changes works here
- [ ] 3.11.2 Round 2, rough storyboard: existing stills per scene with the narration-timed animatic (4.5) and lab chapter thumbnails (7.3.5), presented as a named round and labelled as a quick sketch preview
- [ ] 3.11.3 Round 3, animation preview ("playblast"): a fast low-quality render of each scene's real animation (lower resolution, frame rate and samples; EEVEE/workbench for Blender), reusing the render cache and re-rendering only changed scenes
- [ ] 3.11.4 Round 3 for the lab: the working lab preview becomes a formal review round
- [ ] 3.11.5 Workflow states and UI for the three rounds, video and lab side by side; per-scene Approve/Unapprove in round 3; Approve moves after round 3, so the final high-quality render follows an approved animation preview. The research page is not reviewed in the rounds; it first appears in final review (5.3)
- [ ] 3.11.6 Approvals bind to the round's content hash; an edit in an earlier round voids the later rounds for the affected items only

**Done when:** a T0 project passes all three rounds, a change in round 1 re-renders only the affected round-2 stills and round-3 clips, and the final render matches the approved round-3 timing.

### 3.12 Visual style per figure — M — needs 3.10, 3.3, 3.2

**Figure workflow update (2026-11-17):** new plans include source-bound figure
proposals and explicit original/reconstruction/original-image animation choices.
The storyboard exposes sources, readiness, missing inputs and alternatives;
changes autosave, and approval rechecks the current choices before freezing them
in production. Unsupported reconstruction is reported rather than replaced by a
source image. Explicit static/guided image modes are implemented in Manim.
Historical hashes and saved reconstruction intent are preserved. Specialist
assets, verified table-cell extraction, automatic panel segmentation and richer
scientific actions remain separate work. See [the figure workflow implementation](subsystems/Visual_Templates_and_Contracts.md#figure-workflow-implementation-2026-11-17)
for implementation details, verification, and limits. Older progress entries
below describe earlier implementations; detailed final production no longer
silently substitutes concept sketches.

**Phase C action foundation (2026-11-17):** `cargo_transport@1` adds explicit,
source-bound attach/transport/release windows, dependencies, narration anchors,
reading holds and ending-state checks. Detailed preview and final share the same
action plan. This bounded illustrative kit leaves the wider scientific-template
backlog open. See [the action foundation and pilot audit](subsystems/Visual_Templates_and_Contracts.md).

**Phase C priority charts (2026-11-17):** source-data bar, benchmark-comparison
and heatmap templates execute timed reveals/emphasis on fixed scales. Source
preflight binds the frozen dataset, row filter, units and evidence label; renderer
checks inspect actual values, intervals and missing cells. Representative stills
and full preview/final clips passed the real queue. See [contracts, limits and
scientific guidance attribution](subsystems/Visual_Templates_and_Contracts.md). Wider Phase C tasks
remain open.

**Phase C image comparison (2026-11-17):** `image_compare@1` adds two cited source
images with persistent labels, preserved aspect ratios and optional synchronized
relative zoom/return with original overviews. Both source choices are enforced.
Spatial registration and overlays remain separate work. See
[the contract and acceptance notes](subsystems/Visual_Templates_and_Contracts.md).

**Phase C distributions (2026-11-17):** `histogram_reveal@1` counts every raw
observation in declared bins and refuses out-of-range values; `distribution_compare@1`
shows every observation per group with a type-7 box (Tukey or min/max whiskers) or a
Scott-bandwidth violin. Captions state each statistical rule. See
[the distribution contracts](subsystems/Visual_Templates_and_Contracts.md). Registered overlays and
richer equation/pipeline actions remain open.

**Phase C equation and pipeline actions (2026-11-17):** `equation_explain@1` reveals a
cited equation and highlights terms with narration-quoted labels; its terms must
reproduce the cited expression exactly. `pipeline_trace@1` traces a token through
cited stages and their intermediate outputs, labelled illustrative. The planner
catalog is now context-aware. See [the contracts](subsystems/Visual_Templates_and_Contracts.md).
Derivation steps, equation-to-plot transitions and mechanisms remain open.

**Phase C priority-template completion (2026-11-18):** registered source-image
blends now require cited calibration, physical pixel sizes, paired landmarks and
an explicit isotropic transform. `linear_model_explain@1` derives x from a cited
numeric affine equation and reveals its computed curve, preserving source binding
and action timing across preview/final. The bounded Phase C inventory is complete;
author acceptance remains pending. Phase E now has controlled representative-paper
lifecycle checks through private export, actual frame review, cancellation/retry
regressions and selective cache/history checks. See the
[Phase E validation record](benchmarks/Phase_E_Validation.md) for scope, artifacts
and remaining limits; fixture approvals do not constitute scientific author
acceptance. Earlier
entries above describe their dated slices. See [requirements, limitations and
acceptance artifacts](subsystems/Visual_Templates_and_Contracts.md).

#### Scientific visuals specialist backlog (Phase D)

- [ ] Select a target paper and benchmark before each specialist extension.
- [ ] Rank visual families by frequency across the paper collection and build in
  that order (template-first strategy, 2026-11-18).
- [ ] Add imaging, spatial-field, molecular/CAD, or geographic support as needed.
- [ ] Add a dedicated engine only when existing adapters cannot meet the benchmark.
- [ ] Evaluate chart digitisation separately before enabling image-derived numbers.

Acceptance: each enabled capability has a supported input format, reviewed
example, executable template, provenance, and explicit unsupported cases.

##### First batch and source-input benchmark (2026-11-18)

Phase D has started with the seven earlier papers plus three new papers. The
[ten-paper CSV](benchmarks/Phase_D_10_Papers.csv) separates file checks, retained
historical processing, source review, missing inputs and full-workflow acceptance.
The microbots audit is bound to the exact supplied PDF; the old mathematics table
check is labelled reported history because a matching retained run is unavailable.

The first source-input benchmark uses the microscopy paper's public raw TIFF.
The trusted TIFF contract preserves native values, requires an explicit display
window, reports clipping, and records source and pixel hashes. All 320,784 display
pixels were independently checked against the declared mapping, with no clipped
pixels. The template `native_microscopy@1` now binds that source as a project-owned
private artifact and supports one source-preserving action: a relative guided view
with whole-source context at both ends. Real-queue still, preview and final renders
were verified against the declared window, crops, focus timing, provenance and
ending state; author acceptance remains pending. The source can be tied to the
public workbook's Fig3f row 19 condition group (`Double Em, cells`, `L1`), but no
physical calibration or author-confirmed figure identity is claimed. The neuron
supplement contains screenshots/design assets rather than numeric waveform samples,
so signal reconstruction remains missing input. See
[the batches 03–06 report](../scripts/capability_pipeline/Phase_D_Batches_03_06_Report.md).

##### Template-first strategy (owner decision, 2026-11-18)

The main aim of Phase D is to build as many reusable templates as possible, so
that real user projects need fewer model tokens. Papers are clues to the visuals
users will need. A paper's missing data blocks only real-source verification, not
building the template: placeholders are built and tested with labelled synthetic
fixtures, then verified on real data and generalised on a second paper when
possible. A placeholder is offered for a project only when the project's data
satisfies its input contract, and synthetic output is never presented as results.
Token savings must be measured, not assumed. Details:
[the Phase D handoff](../scripts/capability_pipeline/Phase_D_Agent_Handoff_Plan.md#template-first-strategy).

##### Batch 02 assessment (2026-11-18)

All ten second-batch papers were assessed through the
[Phase D pipeline](../scripts/capability_pipeline/Phase_D_Pipeline_Operator_Guide.md): 2 are covered by existing
templates, 2 have real inputs for a new template (equation simulation from
paper-014; deposited structure view from PDB 3OCR, paper-047), and 6 lack
obtainable real data but still suggest placeholder templates (mesh fields,
trajectories, space-time heatmaps, coordinate-frame paths, masked image
comparison, calibrated colour maps). See
[the collection report](../scripts/capability_pipeline/Phase_D_Batches_03_06_Report.md).

##### Further scientific validation

- [ ] Extend measurable scientific safeguards in deterministic validators and
  adapter checks as capabilities expand; prompt guidance alone is not verification.
- [ ] Review additional representative artifacts for misleading axes, uncertainty
  loss, causal overstatement and invented dynamics, keeping automated findings
  separate from author acceptance.
- [ ] Validate additional papers with different visual requirements before claiming
  general detailed-video support. Phase E tested bounded source-preserving paper
  workflows and controlled plans; scientific author sign-off remains pending.

The [scientific contracts](subsystems/Visual_Templates_and_Contracts.md#consolidated-workflow-and-scientific-requirements)
retain treatment semantics, source boundaries, research coverage, action-plan
requirements and scientific guidance attribution.

This family table preserves the original roadmap, not current completion claims;
implemented capabilities and limits are listed in the subsystem inventory.

##### Visual families to assess

| Scientific content | Existing foundation | Planned extension |
| --- | --- | --- |
| Plots and statistics | Line/scatter, fits, bands | Bars, histograms, box/violin plots, error bars, timed comparisons, stable axes. |
| Microscopy and scientific imaging | Source-image callouts and panel movement | Scale-aware regions, segmentation overlays, channel toggles, supplied slice sequences. |
| Experimental apparatus | Diagram templates and constrained Blender kit | Reviewed components, connections, exploded views, operation sequences. |
| Flowcharts, pipelines, architectures | Chains, stages, mechanisms, networks | Intermediate outputs, semantic data flow, path traversal, narration-linked actions. |
| Equations and mathematical models | Equation-build template | Term highlighting/explanation, supported derivation steps, equation-to-plot transitions. |
| 3D structures | Constrained hero-object template | Reviewed molecular, crystal, anatomical, and CAD assets with appropriate import contracts. |
| Simulations and spatial fields | Limited domain-specific models | Verified trajectories, vector fields, contours, streamlines, temporal/volume rendering. |
| Heatmaps and matrices | Original figure presentation | Data-driven matrices, shared colour scales, cell/region emphasis, verified state transitions. |
| Spectra and signals | Generic line plotting | Peak annotations, signal overlays, moving time cursors, frequency-band emphasis. |
| Tables and benchmarks | Original figure presentation | Verified structured tables, row/cell reveals, ablations, table-to-chart conversion. |
| Geographic and remote-sensing visuals | Original image presentation | Georeferenced overlays, map layers, temporal comparison, supported camera movement. |
| Photographs and qualitative comparisons | Original-image movement | Side-by-side layouts, synchronized zoom, split reveals, registered difference overlays. |

This is a roadmap, not a promise to support arbitrary scientific formats in the
first release. Specialist formats need bounded parsers, input contracts, and
representative fixtures before they become selectable production capabilities.
From Phase D onward, templates move through a placeholder → verified → generalised
ladder (see the template-first strategy above); only data that satisfies a
template's input contract makes it selectable for a project.

- [ ] 3.12.1 Style step before round 1: the local agent CLI route reads each figure image (from the Evidence Pack), its caption and the author's matching instruction, and returns one typed `FigureStyle` per figure: kind (`3d_animation`, `data_chart`, `diagram_2d`, `mixed`), suggested template(s), the reason, and which source decided (`author_instruction` or `figure_image`)
- [x] 3.12.2 The author's words win: an explicit style in the instructions (e.g. "Figure 1 (3D Animation)") is used as given; the image only fills gaps; a disagreement is shown to the author with both readings
- [x] 3.12.3 The planner must use the confirmed style: a scene's template comes from its figure's style, and a template that cannot render yet (e.g. 3D before 6.4) falls back to a labelled 2D illustration, recorded on the scene
- [x] 3.12.4 A `mixed` figure becomes two consecutive scenes (2D animation, then the chart) sharing the figure's evidence; a split-screen template is later work
- [x] 3.12.5 Manim `stage_sequence@1` template for step-by-step processes (2–6 stages, one highlighted at a time), e.g. the four stages of bubble propulsion
- [x] 3.12.6 Round 1 shows each scene's style with a switch (3D / chart / 2D diagram); a switch is a $0 edit and re-plans only that scene
- [ ] 3.12.7 Swappable CLI: providers that cannot read images say so, and the step then uses the instructions and captions only, marked "text only"; tests use a fake provider, never a real model

**Done when:** on the microbots paper, Figure 1 is styled 3D, Figure 2 a chart, Figure 3 a 2D stage diagram and Figures 4–5 each become an animation scene followed by a chart scene; the author can switch any of them in round 1, and the plan follows the switch.

**Progress (2026-11-13):** the author's per-figure requests ("Figure 1 (3D Animation): …") are parsed into `figure_requests` and given to the planner with rules (3D → 3D template or concept sketch; measured graphs → dataset chart; staged process → `stage_sequence@1`; animation plus data → two consecutive scenes). Unbuilt 3D adapters render as concept sketches. Met on the microbots folder: Figure 1 → 3D close-up plus two concept sketches, Figure 2 → two charts, Figure 3 → a four-stage sequence, Figures 4 and 5 → an explanation scene followed by a chart; 180 s; all 12 previews rendered. The style switch (3.12.6) shows each video scene's style beside its change request; choosing another writes a request that Submit changes applies to that scene only (verified: a flow scene became a five-stage sequence). Open: 3.12.1 reading figure images for figures the author did not describe, 3.12.7.

**Owner request (2026-11-12):** the agent should analyse the nature of each figure and pick the tool that suits it (Blender/Three.js for 3D, Matplotlib for graphs, Manim for 2D animation, both for mixed figures).

### 3.13 AI reading of uploaded data — M — needs 2.6, 2.7, 3.1 — DONE (local)
- [x] 3.13.1 Parser records up to 50 distinct values per text column (with counts and a truncation flag)
- [x] 3.13.2 One agent call per upload (local agent CLI route, stage `data_triage`) reads every CSV's columns, statistics, distinct text values and sample rows beside the instructions and the start of the paper, and proposes per file: a label, or a split rule when a text column marks row kinds (e.g. measured vs interpolated), missing units and the figure
- [x] 3.13.3 Proposals are checked before use: the split column must exist, every distinct value must be mapped exactly once, no invented values, two different labels; low confidence is dropped so the author is asked
- [x] 3.13.4 Applied as visible, changeable assumptions with the AI's plain-language reason; author corrections win, then AI, then the filename rules (which stay as the fallback when no agent ran)
- [x] 3.13.5 Shared contract: `DatasetAnchor.row_filter` (omitted when unset, so existing hashes are unchanged); a split file becomes one labelled dataset per row kind; results and numeric checks read only the filtered rows; filtered results have their own cache key
- [x] 3.13.6 Check screen shows "Reading your data with AI…" and Start waits for it

**Done when (met 2026-11-13):** the microbots folder uploaded unchanged (CSV files mixing paper points and interpolations in a `data_kind` column) reaches Start round 1 with zero questions, three files split into recorded/model datasets, and the round-1 charts plot only the measured points (fuel chart: 5 points, interpolations excluded).

**Owner decision (2026-11-13):** "users can upload any kind of data; our LLM should make the decisions and plot/use it."

### 3.14 AI voice (Kokoro) — M — DONE (local, 2026-11-13)
- [x] 3.14.1 `menumotion-tts:local` sandbox (Kokoro-82M ONNX, Apache-2.0; no network, gVisor): one timeline WAV, each scene's speech at its start, up to 1.3x speed-up, overrun warnings
- [x] 3.14.2 `ai_voice` CPU job, `/v1/projects/{id}/ai-voice` (request, status, audio), result checks (WAV shape and length, segments match narration and stay inside their scenes), private artifact + `composition_recordings` (`ai_voice`), migration 028
- [x] 3.14.3 Workspace Voice panel: choose a voice, make, listen, use for the video; Approve sends the voiceover
- [x] 3.14.4 Composition voices scripted scenes from the matching segment for their planned time, records the provenance, and draws an "AI voice" note in the picture
- [x] 3.14.5 Requirements updated (narration by recording or AI voice). See [Local_AI_Voice.md](subsystems/Local_AI_Voice.md)

**Owner decision (2026-11-12):** Kokoro (Apache-2.0, local) turns the script into the voiceover; the author listens and approves; the video carries an "AI voice" note. Piper was rejected (GPL-3.0, per-voice licences).

## Phase 4 — Vertical path (slice 3)

### 4.1 Adapter SDK — M — needs 2.3, 0.5
- [ ] 4.1.1 The `Adapter` protocol from §7
- [ ] 4.1.2 Generated catalog from adapters, replacing stubs, including each template's representative preview frame
- [ ] 4.1.3 Cache keys from template, parameters, inputs, quality and range
- [ ] 4.1.4 Execution harness with limits, logs and tool versions
- [ ] 4.1.5 CPU pool with no network and read-only inputs

**Done when:** a sample adapter renders through the real queue, and a second run reuses the cached output.

**Verified locally (2026-11-11):** `menumotion_agent.adapters` (protocol, catalog entries validating as planner `TemplateInfo`, canonical cache keys, bounded harness), the `render_chunk` CPU job in the existing gVisor sandbox pattern, and the immutable `render_cache` (migration 016). The live integration test rendered `reference_card@1` through the real queue and a repeated request returned the cached artifact without a new job; `make ingest-smoke` still passes after the shared runner changes. The planner still uses its stub catalog. See [Local_Adapter_SDK.md](subsystems/Local_Adapter_SDK.md).

### 4.2 Canonical results — S — needs 4.1 — COMPLETE (local)
- [x] 4.2.1 Versioned Parquet or NPZ format with units, model, parameters and seed
- [x] 4.2.2 Build results from confirmed CSVs
- [x] 4.2.3 Resolve `results_ref` for scenes and labs

**Done when:** a scene and a lab read the same result by hash.

**Verified locally (2026-11-11):** deterministic standard-library NPZ (`.npy` v1.0 float64/UTF-32 columns plus canonical `metadata.json` with units, model version, parameters, seed and builder version) built from checksum-verified frozen CSVs, stored as immutable project-scoped artifacts (migration 018). Scenes use the existing `Visual.results_ref`; labs resolve the same `ArtifactRef` through `GET /v1/projects/{id}/results`, so no shared contract changed (a new contract field would have invalidated stored revision hashes). A strict TypeScript reader in `packages/lab-runtime` decodes the same bytes. Live integration: scene and lab hashes match, Python and TypeScript arrays are identical, rows are immutable and owner-scoped. Real T0: all 7 datasets built in about 0.2 s with row counts matching the data dictionary (27 to 13,824 rows). Automatic binding during planning and the lab UI are later tasks (4.7). See [Local_Canonical_Results.md](subsystems/Local_Canonical_Results.md).

### 4.3 Matplotlib adapter — M — needs 4.2 — COMPLETE (local)
- [x] 4.3.1 `line_reveal` and `scatter_fit` templates
- [x] 4.3.2 Still, preview and final tiers
- [x] 4.3.3 Deterministic check comparing plotted values with source rows

**Done when:** T11 passes, and a one-row data change fails the check.

**Verified locally (2026-11-11):** `MatplotlibAdapter` (matplotlib 3.11.2, numpy 2.5.4 and every runtime dependency pinned in `menumotion-matplotlib:local`) with `line_reveal` and `scatter_fit` (saturating/linear/no fit), whose only input is a project-owned canonical result NPZ bound by hash. After drawing, every plotted point is compared exactly with the result rows. Live: both templates × still/preview/final through the real queue (6/6), T11 (speed CSV as staging `recorded_data`, chart templates only), and a +0.125 μm/s change to one row fails `plotted_values`. Visual review: 180 observations at six fuel levels with the fit reaching about 11.75 μm/s at 10 wt% (consistent with v_max 14.1, K 2.0). Live testing found and fixed two issues: the text guard measured tick labels Matplotlib keeps for off-axis ticks (every chart "overflowed"), and canonical results lacked the evidence label, so captions read "Data" (results builder v2 now records `evidence_label`). See [Local_Matplotlib_Adapter.md](subsystems/Local_Matplotlib_Adapter.md).

### 4.4 Manim adapter — M — needs 4.1 — COMPLETE (local)
- [x] 4.4.1 `title_card` and `flow_chain`
- [x] 4.4.2 `figure_callout` and `equation_build`
- [x] 4.4.3 Layout and text-fit checks

**Done when:** all four templates render from fixture specs at each tier.

**Verified locally (2026-11-11):** `ManimAdapter` (manim 0.22.1 in `menumotion-manim:local`, built from `infra/docker/manim.Dockerfile`) with `title_card`, `flow_chain`, `figure_callout` and `equation_build`, schemas identical to the planner catalog, an allowlisted adapter registry in the sandbox and one image per adapter. Live: all 4 templates × still/preview/final rendered through the real queue and gVisor sandbox with cache reuse (12/12). Visual review with realistic content found and fixed three issues: Manim `font_size` is not pixels (text drew about 1.8× too large; now calibrated at 1.81 px per unit at 1080p); text-fit used one em per glyph with no wrapping, rejecting normal subtitles (now one shared word wrap, 0.6 em estimate, and a measure-after-render guard that refuses overflow); callout arrows pointed at the figure edge instead of the highlighted region. Equations now grow from the legibility floor to fill the safe area. The region format (`[left, top, width, height]`, normalized) is documented in both schemas. Follow-up: a larger title than subtitle. See [Local_Manim_Adapter.md](subsystems/Local_Manim_Adapter.md).

### 4.5 Previews — M — needs 4.3, 4.4 — COMPLETE (local; 3D scene waits for 6.3)
- [x] 4.5.1 Render one still per shot at the frame its template declares
- [x] 4.5.2 Animatic with narration timing
- [x] 4.5.3 Debounced still re-render after edits
- [x] 4.5.4 Connect previews to the storyboard workspace
- [x] 4.5.5 Stamp each still with the scene's evidence label
- [x] 4.5.6 Show stills as they finish, through `scene_preview_ready`
- [x] 4.5.7 After **Submit changes**, re-render only shots whose content hash changed

**Done when:** every shot has a labelled still, charts show real CSV values, and a parameter edit updates only that still, with no LLM call.

**Partial (2026-11-11):** scene-hash stills through the render queue with deterministic evidence stamps, migration 019, `scene_preview_ready`, debounced workspace updates and an animatic timeline (Codex lane). Integration tests pass live (reference and Matplotlib from the real speed CSV, one-scene invalidation, freeze reuse). Live T0 found and fixed one bug: a scene whose input failed validation aborted the whole request; it is now recorded as unsupported and the rest proceed. On the older T0 revision only the two Manim scenes render (stamps legible); charts lack `results_ref` (revision predates binding on save), one figure input is rejected on format, and one scene needs the 3D adapter, so the gate is not met and `make previews-browser-check` needs a fully renderable project. See [Local_Previews.md](subsystems/Local_Previews.md).

**Finished locally (2026-11-11, wave 5):** `POST /v1/projects/{id}/draft/attach-results` (and an "Attach canonical results" button in the Video inspector) binds existing canonical results to chart scenes through an ordinary autosave with version preconditions, with no LLM call. Ingested PNG figures were always rejected because safe ingest stores originals as `application/octet-stream`; render inputs now accept an ingested original whose sandbox-validated source type is PNG. Unsupported previews are re-evaluated on every request instead of being cached by scene hash. On real T0 after attaching results: 5/6 scenes have labelled stills: both charts from the real CSVs (saturating fit, delay sweep), the author's Figure 5 with callouts, and two Manim cards. The remaining scene uses the 3D `lab_replay` template, which waits for the Blender/Three.js adapters (6.3/6.4). Follow-ups: `line_reveal` draws no legend for `group_by` and ignores `band`; `figure_callout` arrows converge on one point when the plan gives no region.

**Gate met on a fresh plan (2026-11-11):** on a T0 plan stored through the temporary Claude Code route (`cc30323d…`, revision 1), results are bound on save and **all 6 scenes have labelled stills**. Preview rows now record their render identity (migration 022), so adapter upgrades re-render stills, and failed/cancelled/timed-out jobs are retried under a fresh key (stills queued while no worker ran had expired and never retried). The follow-ups above are fixed: `line_reveal` has bounded group legends, a colour-blind-safe palette and shaded bands checked exactly against result rows; `figure_callout` spreads arrow targets when no region is given. Lab thumbnails on the same plan: 6 rendered, 1 unsupported placeholder; assembly now always adds the suggested alternative to a chart-less chapter, even when other findings exist.

### 4.6 Compositor, audio and captions — M — needs 4.5, D9 — COMPLETE (local)
- [x] 4.6.1 ffmpeg plates, audio and MP4 faststart
- [x] 4.6.2 Overlays and evidence badges stamped from the scene's label
- [x] 4.6.3 Normalize audio and generate captions
- [x] 4.6.4 Voiceover segments set scene durations
- [x] 4.6.5 Flag narration edits that no longer match the recording
- [x] 4.6.6 Word-count timing and silent-with-captions cases

**Done when:** T10 passes, and every frame of a labelled scene carries its badge.

**Verified locally (2026-11-11):** gVisor `compose_video` jobs (`menumotion-compose:local`, pinned ffmpeg) compose plates, the uploaded voiceover (D9: no TTS), WebVTT captions and loudness normalization (`loudnorm I=-16`) into a faststart MP4, with the evidence badge composited last on every frame from the validated label and checked by decoding first/middle/last frames of every scene; voiceover segments set scene durations, script narration uses word-count timing, silent-with-captions is supported, and a wording edit on a voiceover scene raises a warning (Codex lane). `make compositor-t10-check` passed live: 125.0 s H.264 + AAC, 18 badge samples, dedupe, project isolation, wording-edit warning and stale-draft refusal. The T10 run uses reference plates by design; real scene plates arrive with 4.9. See [Local_Composition.md](subsystems/Local_Composition.md).

### 4.7 Lab shell and data explorer — L — needs 4.2, 1.8, 1.9 — COMPLETE (local)
- [x] 4.7.1 `packages/lab-runtime`: shell, controls, charts and evidence banner
- [x] 4.7.2 `data_explorer` template driven by `LabSpec`
- [x] 4.7.3 Built worker file, pinned and bundled dependencies
- [x] 4.7.4 Separate-domain iframe with `postMessage` validation
- [x] 4.7.5 Enforced bounds, "assumed" flags and non-removable banner
- [x] 4.7.6 Keyboard controls, reduced motion, pause, reset and static fallback
- [x] 4.7.7 Working preview of each lab storyboard chapter in the workspace
- [x] 4.7.8 Labelled thumbnail per chapter from the real lab code, shown as it finishes through `lab_chapter_preview_ready`, and re-rendered only when that chapter changes
- [x] 4.7.9 Placeholder thumbnail for an unsupported chapter, linking to the suggested alternative

**Done when:** the fixture's explorer works from a `LabSpec`, and the banner cannot be removed through the spec.

**Core verified locally (2026-11-11):** a separate Vite lab build served from its own origin (`127.0.0.1:8001`, stand-in for the D10 lab domain) by a static server with the S5 lab CSP tightened to `connect-src 'none'`, no cookies, GET/HEAD only, no credentials and an isolated network. The workspace (CSP `frame-src` for the lab origin only) frames it with `sandbox="allow-scripts allow-same-origin"` and sends `LabSpec` plus decoded canonical results by `postMessage`; both sides validate exact origin, source window and schema. The runtime derives the banner from data labels only (the spec cannot change it), filters only observed values, and uses a built module worker with a static-table fallback. `make lab-browser-check` on a real T0 plan passed: banner, real canonical rows, filters change the point count, pause/reset, bad messages ignored, no lab network requests, static table. Live testing found and fixed two runtime bugs: every filter had to exist in every dataset (all charts were empty) and filters from other chapters leaked through shared column names; a chapter now applies only its own filters. Remaining: headless chapter thumbnails (4.7.8–4.7.9). Planner follow-up: data-explorer controls should name real dataset columns (the T0 plan invented `trajectory_time_s`). **Done (2026-11-11):** `validate_plan` now drops data-explorer parameters that are not columns of a charted dataset with an `unknown_filter_column` warning and strips them from chapter controls and presets (agy lane, 3 tests). The planner prompt does not state the rule yet.

**Thumbnails verified locally (2026-11-11):** sandboxed `lab_thumbnail` jobs (`menumotion-labshot:local`, gVisor, no network) load the real lab bundle behind the same two-origin split and screenshot each chapter's chart under its title, evidence label and banner; identity is a per-chapter content hash (chapter, chart, lab params/label, result hash, bundle digest), stored immutably (migration 020) and announced by `lab_chapter_preview_ready`. `make lab-thumbnails-check` on real T0: 6/6 chapters rendered (~4–5 s each), a repeat request queued nothing, editing one takeaway re-rendered only that chapter, restoring reused the stored PNG. Unsupported chapters get a placeholder linking to the suggested alternative (unit-tested; T0 has none). Review fixed unrounded lab axis labels. See [Local_Lab_Thumbnails.md](subsystems/Local_Lab_Thumbnails.md).

### 4.8 Research page — M — needs 4.7
- [x] 4.8.1 Shared React components in `packages/page`
- [x] 4.8.2 Static HTML render from `PageSpec`
- [x] 4.8.3 Sanitized content, with no generated HTML
- [x] 4.8.4 Citations, licenses, status banner and captions

**Implemented (2026-11-11):** `packages/page` React components and `renderPage` static HTML (inline CSS, no scripts, text-only content, https/relative links only, non-removable status banner, numbered citations, licenses, captions), `make page-render`, 30 Vitest tests (Codex lane). The workspace Page tab now previews the draft with the same components and a generated scoped copy of `PAGE_CSS` (static file, CSP unchanged); browser check: styles applied, no requests on opening the tab, no CSP errors, no mobile overflow. See [Local_Research_Page.md](subsystems/Local_Research_Page.md).

**Done when:** preview and rendered page match, and injected HTML in the manuscript is neutralized.

### 4.9 Approve and generate — M — needs 4.6, 4.7, 4.8 — COMPLETE (local)
- [x] 4.9.1 Freeze the production snapshot
- [x] 4.9.2 Show the estimate and reserve budget
- [x] 4.9.3 Build the job graph and render only changed scenes
- [x] 4.9.4 Production screen with per-scene progress, retry and cancel
- [x] 4.9.5 Candidate manifest and hash

**Done when:** T0 with scenes 2, 3 and 5 (75 seconds) yields a private candidate on CPU, with no GPU.

**Verified locally (2026-11-11):** Approve (Codex lane) freezes an immutable production snapshot, refuses stale drafts, non-fixtures, over-cap budgets and blocking issues, reserves budget ($0 for CPU work), builds a per-scene render graph that reuses cached outputs, composes with 4.6, and stores a hashed private candidate manifest (migration 023); the workspace shows the estimate, per-scene progress, retry and cancel. Live on the Claude-planned T0 (`cc30323d…`), scenes 2, 3 and 5: 45 render chunks and the composition completed on CPU with no GPU, manifest hash verified, all three scenes labelled `model_output`, 9 badge samples, 69.2 s (the editorial selection is 75 s; this plan chose other durations and its script narration is timed by word count). Live testing found and fixed three issues: approval read `blocking` from the immutable plan run, so a fixed item issue blocked forever (item issues are now judged on the draft; project-level findings still block); job deadlines count from enqueue, so the last 12 of 45 chunks expired before one worker reached them (batch chunks now get deadlines that grow with queue position, also for composition); and the acceptance check now compares against the composition timeline. Before approving, chapter `l7` had to be resolved with the 3.9 one-click conversion. The candidate is 640 px wide by design; full resolution is later work. See [Local_Production.md](subsystems/Local_Production.md).

### 4.10 Tailwind CSS styling — M — needs 3.5, 4.7, 4.8 — COMPLETE (local)
Owner decision (2026-11-11): style the frontend with Tailwind CSS instead of hand-written CSS files.
- [x] 4.10.1 Pin an exact Tailwind CSS release and its Vite plugin as dev dependencies; compile at build time for the workspace, lab and page builds, with no CDN or runtime script, so the Studio and lab CSPs (`style-src 'self'`) stay unchanged
- [x] 4.10.2 One shared theme (colours, spacing, type scale, focus rings, evidence-label colours) used by the Studio, lab and research page
- [x] 4.10.3 Move `workspace.css`, `scene-previews.css` and the public pages' `studio.css` to Tailwind, and delete the replaced rules
- [x] 4.10.4 Lab (`lab.css`): built stylesheet served from the lab origin only; the bundle digest change re-renders lab thumbnails
- [x] 4.10.5 Research page: generate `PAGE_CSS` and the Studio's scoped preview stylesheet from the Tailwind build, so export and preview stay identical and the export stays self-contained
- [x] 4.10.6 Contrast, focus, reduced-motion and mobile checks; every browser check passes, and no style requests leave the build's own origin

**Done when:** no hand-written CSS remains outside generated files, CSPs are unchanged, and the workspace, lab, previews, thumbnails and page checks pass on desktop and mobile.

**Verified locally (2026-11-11):** pinned Tailwind CSS 4.3.5 and `@tailwindcss/vite` 4.3.5 exact. Shared theme tokens (canvas, panel, ink, border, primary, focus rings, warning/danger, series 0-3, evidence-label colors) exported from `@menumotion/ui/theme.css`. Migrated `apps/studio/workspace/workspace.css`, `apps/studio/lab/lab.css`, and public `apps/studio/public/studio.css` to build-time compiled Tailwind CSS referencing shared theme tokens. Removed replaced hand-written stylesheets (`scene-previews.css`, `lab-storyboard.css`, `change-requests.css`). Research page `PAGE_CSS` and scoped preview stylesheet in `page-preview.css` use matching theme tokens. All checks passed: `make verify` (765 pytest tests, ruff, mypy, node+vitest, prettier, tsc, contracts), `pnpm test`, and `make reviewed-lab-browser-check`.

---

## Phase 5 — Revision and publication (slice 4)

### 5.1 One-scene regeneration — M — needs 4.9
- [ ] 5.1.1 Determine affected jobs from content hashes
- [ ] 5.1.2 Reuse unchanged clips
- [ ] 5.1.3 Overlay-only edits run as a compositor pass
- [ ] 5.1.4 Compare old and new clips

**Done when:** editing scene 3 re-renders only what scene 3 needs.

### 5.2 Approvals — M — needs 5.1
- [x] 5.2.1 Approvals bound to a content hash
- [ ] 5.2.2 Void exactly the affected approvals and downstream final approval
- [x] 5.2.3 Per-scene accept with reviewer, comment and time

**Done when:** a changed scene voids its own and the final approval, and no others.

### 5.3 Final review and checks — M — needs 5.2
- [ ] 5.3.1 Post-approval claim checks in batch
- [ ] 5.3.2 Visual QA on contact sheets
- [x] 5.3.3 Full video, real lab, real page and per-scene accept screen
- [ ] 5.3.4 Publish stays disabled until all scenes are accepted and no critical warning is open
- [ ] 5.3.5 Redo one scene: a text or timing change re-renders straight at final quality; an animation change goes back through a round-3 preview the author approves before the final render
- [ ] 5.3.6 Production screen emails the author when the final version is ready if the page was closed (deployment stage: needs email from 0.7)
- [ ] 5.3.7 The provenance and approval record is private to the author, never part of the public release

**Progress (2026-11-13):** a final review page (`/projects/<id>/review`) shows the finished video (with the AI voice note when used), each scene with its time and label, **Accept** with an optional comment, **Undo**, and **Redo this scene** (back to the storyboard for that scene; the next production reuses cached renders of unchanged scenes). Acceptances use the `approvals` table bound to each scene's content hash in the latest candidate (migration 029), so a redone scene loses only its own acceptance and the final approval. **Approve the final version** unlocks only when every scene is accepted and no error-level composition issue is open. The lab and page in this screen, claim checks (5.3.1), contact-sheet QA (5.3.2) and the text-versus-animation redo split (5.3.5) remain.

**Done when:** T5 cannot publish, and T0 can after every scene is accepted.

### 5.4 Release and publish — L — needs 5.3, 0.7, D10
- [ ] 5.4.1 Immutable release build from the exact approved candidate
- [ ] 5.4.2 Public manifest containing only public-classified artifacts
- [ ] 5.4.3 Publish Worker serving `/r/:slug` and `/r/:slug/v/:release`
- [ ] 5.4.4 Atomic pointer swap, with duplicate publication handled
- [ ] 5.4.5 Lab served on its own domain with the final CSP
- [ ] 5.4.6 Block synthetic fixtures from any public route
- [ ] 5.4.7 Unpublish, cache purge and rollback

**Progress (2026-11-13, local slice):** `POST /v1/projects/{id}/publish` turns the approved candidate (valid final approval for its content hash) into an immutable numbered release whose public manifest lists only the video, captions and research page text (5.4.1/5.4.2); served at `/r/<slug>` and `/r/<slug>/v/<n>` with a strict CSP, only manifest-listed files fetchable (5.4.3, local); one current release per project, switched in one transaction, duplicate publication of the same candidate reuses its release (5.4.4); synthetic fixtures refused (5.4.6); unpublish and make-any-version-live (5.4.7, without CDN purge). Review page has a Publish panel with the live link and versions (migration 030). Public hosting, the lab domain and cache purge remain deployment work.

**Done when:** a failed publish leaves the old release intact, and the fixture cannot reach production.

### 5.5 Downloads and history — M — needs 5.4
- [ ] 5.5.1 `menumotion-export.zip` with the §12 contents
- [ ] 5.5.2 Short-lived download links for the owner
- [ ] 5.5.3 Versions screen with compare and rollback
- [ ] 5.5.4 New draft while the old release stays live
- [ ] 5.5.5 Rerun instructions and pinned environment details

**Done when:** an export reproduces the expected hashes, and a new draft leaves the live release unchanged.

---

### 5.6 Visible costs and billing — M — needs 3.1, 3.6, 4.9
- [ ] 5.6.1 Billed-so-far total per project from recorded LLM calls and render/GPU jobs, split by step (planning, each revision, previews, final render), always visible in the Studio top bar
- [x] 5.6.2 No estimates are shown to the author (owner, 2026-11-12): each step is billed when it runs and the screen confirms the amount billed. Remove the estimate step the UI requires before Approve (4.9.2); internal cost calculation stays for recording charges
- [ ] 5.6.3 Billing view: a per-revision line-item history in money only, which the author can download. Tokens and GPU minutes are recorded internally but never shown to the author; no price list is shown
- [ ] 5.6.4 Price list in configuration (LLM and compute rates plus any margin); local MVP records amounts without charging
- [x] 5.6.5 No safety limit (owner, 2026-11-12). Remove the provisional $3 project cap from the LLM gateway (3.1) and production reservation (4.9.2). Done 2026-11-13: both checks removed (the `llm_cap_microusd` column stays, unused); only the per-request bound remains, which stops a single runaway call, not the author's spending; the workspace Approve no longer waits for an estimate
- [ ] 5.6.6 Payments (deployment stage): payment provider, accounts and invoices; needs 0.7

**Done when:** a T0 project with two revisions shows the billed-so-far total after each costly action with no estimate step and no cap refusal, and its billing history matches the recorded costs to the cent.

## Phase 6 — Constrained 3D (slice 5)

### 6.1 GPU operations — M — needs 2.3, 0.7, 1.10
- [ ] 6.1.1 `GpuProvider` interface and one provider
- [ ] 6.1.2 Start and stop by queue depth; stop after 3 idle minutes
- [ ] 6.1.3 Startup self-test asserting the expected device
- [ ] 6.1.4 Hard project and account budget limits

**Done when:** an idle pod stops itself, and a wrong device refuses work.

### 6.2 Blender kit — L — needs 1.10
- [ ] 6.2.1 Versioned `.blend` files for the tube, Janus sphere, bubbles, substrate and target ring
- [ ] 6.2.2 Materials, lighting rigs and camera paths; establish shared PBR material dictionary (brass, steel, glass, fluid) and studio lighting environment matching Three.js
- [ ] 6.2.3 One entry script with a validated parameter schema
- [ ] 6.2.4 Check that scenes fit in 6 GB, or route them to a rented GPU

**Done when:** the Janus close-up renders at each tier from parameters alone, and shared materials match Three.js calibrations.

### 6.3 Blender adapter — L — needs 6.1, 6.2, 4.1
- [ ] 6.3.1 `hero_object_closeup` validate, estimate and plan
- [ ] 6.3.2 Single validated bake job for stateful simulation
- [ ] 6.3.3 60-frame chunks, with reuse by chunk
- [ ] 6.3.4 Container with no network, a read-only root and resource limits
- [ ] 6.3.5 Frame checks: count, size, black or NaN, brightness jumps
- [ ] 6.3.6 FFV1 chunk upload, concatenation and scene QA on CPU
- [ ] 6.3.7 Low-sample mid-shot still for the storyboard, without running the full bake

**Done when:** killing a node mid-render loses at most one chunk, and the render then completes.

### 6.4 Trajectories and Three.js capture — M — needs 1.9, 4.2 (moved ahead of 6.3, owner 2026-11-12)
- [ ] 6.4.1 Canonical trajectory export to NPZ
- [ ] 6.4.2 Three.js `lab_replay` template using `window.__seek(t)`
- [ ] 6.4.3 `swarm_field` only if a scene needs it
- [ ] 6.4.4 Test GLB export per template and align Three.js PBR materials with Blender Cycles shaders (after 6.3)
- [ ] 6.4.5 Three.js video scene template for illustrated 3D (e.g. `microbot_3d@1`: rolled Ti/Fe/Pt tube, bubbles, straight/circular/helical paths, magnetic steering, cargo pickup), captured frame by frame in headless Chromium on CPU in the existing sandbox, no GPU pool needed
- [ ] 6.4.6 Frame checks shared with 6.3.5 (count, size, black frames, brightness jumps)

**Done when:** the microbots Figure 1 scene renders as a Three.js 3D animation on CPU through the real queue, labelled illustration. Once 6.3 exists, Blender and Three.js shots of the same result use identical trajectory hashes and aligned materials.

**Why moved (2026-11-12):** simple 3D shapes (tubes, spheres, bubbles, paths) do not need Blender or a GPU pool, and the lab already uses Three.js for 3D. Blender stays for heavy, realistic scenes.

### 6.5 Full T0 video — S — needs 6.3, 5.3
- [ ] 6.5.1 Change scene 4 to the Blender template through a storyboard edit
- [ ] 6.5.2 Produce the 6-scene, 125-second candidate
- [ ] 6.5.3 Compare measured GPU cost with the estimate

**Done when:** the candidate passes every check, with GPU cost recorded.

---

## Phase 7 — Example simulator (slice 6)

### 7.1 Port the science — L — needs 4.7, 0.1 — COMPLETE (local)
- [x] 7.1.1 Separate the example lab's reusable shell from its science module
- [x] 7.1.2 Port the core to reviewed TypeScript, as a pure seeded model
- [x] 7.1.3 Run it in a built Web Worker
- [x] 7.1.4 Run the same core in Node on the CPU pool

**Done when:** the browser and Node give matching results within declared tolerance.

**Verified locally (2026-11-11):** `packages/lab-science` (Codex lane) is a pure seeded TypeScript port of the example lab's model (no DOM, no `Math.random`, bounded inputs) with a built lab Web Worker and a Node runner; worker and Node outputs match within `1e-9 + 1e-10·|expected|` and repeated Node runs are byte-identical. Free-motion MSD(τ_R) = 492.743 µm² (reference 492.7). Wiring into a lab template is 7.3; formal reference cases and tolerances are 7.2. See [Local_Lab_Science.md](subsystems/Local_Lab_Science.md).

### 7.2 Reference cases — M — needs 7.1 — PARTIAL (provisional tolerances)
- [x] 7.2.1 Closed-form cases for free motion, including MSD(τ_R) = 492.7 µm²
- [x] 7.2.2 Compare with the example's published summary values: G(0) ≈ 0.45 and its half-decays
- [ ] 7.2.3 Obtain the proposal's reported values, if the proposal may be used
- [x] 7.2.4 Mark the example's embedded arrays as self-consistency data only
- [ ] 7.2.5 Domain reviewer sets the tolerances

**Done when:** every default reproduces its reference within tolerance, and each reference states where it came from.

**Partial (2026-11-11):** 14 seeded reference checks with derivations and provenance, a runner and `make lab-reference-long` (Codex lane). Free-motion MSD(τ_R) = 492.743 µm² (reference 492.7) and G(0) = 0.44524 ± 0.00729 SE (published ≈ 0.45) pass. Every tolerance is provisional in one reviewable file, awaiting the domain reviewer (7.2.5); the efference-copy half-decay differs from the example's summary and needs review; the proposal's values (7.2.3) are not available. The example's embedded arrays are labelled self-consistency data only. See [Local_Reference_Cases.md](subsystems/Local_Reference_Cases.md).

### 7.3 Reviewed lab — M — needs 7.2
- [x] 7.3.1 `feedback_delay_lab` template in `reviewed_simulation` mode
- [x] 7.3.2 Sliders, presets, chapters, charts and assumptions panel
- [x] 7.3.3 Bounds and limits on trial count and runtime
- [x] 7.3.4 Fallback for browsers without WebGL or Workers
- [x] 7.3.5 Chapter thumbnails from a seeded simulation run at each chapter's preset

**Done when:** the lab passes its reference cases and works with the fallback active.

**Implemented locally (2026-11-11), done-when blocked on 7.2:** `feedback_delay_lab@1` runs `information-horizon-gaussian@1` from a saved `LabSpec`, with bounded trials/runtime, a seeded main-thread fallback and per-chapter thumbnails at each preset (128-trial deterministic profile). `make reviewed-lab-browser-check` passed on the live stack (worker path plus no-Workers and no-WebGL fallbacks). Before this, the target silently printed `SKIP: Playwright unavailable` and exited 0; it now runs with Playwright 1.56.0. The `reviewed_model_available` gate stays false, and the reference cases are provisional until a domain reviewer closes 7.2 (tolerances, authorised proposal, efference-copy half-decay discrepancy). See [Local_Reviewed_Lab.md](subsystems/Local_Reviewed_Lab.md).

### 7.4 Video and lab consistency — S — needs 7.3, 6.4
- [ ] 7.4.1 Render model scenes from the shared core's results
- [ ] 7.4.2 Check that the video and lab share a model version and parameters

**Done when:** a mismatch between them blocks publication.

### 7.5 Declarative mechanisms and simulation (stretch) — L — needs 7.2, 6.4
- [ ] 7.5.1 Allowlisted mathematical expression parser with no `eval` for ODEs/SDEs
- [ ] 7.5.2 `CompoundRigSpec`: typed declarative 3D schema for mechanisms (pendulum, mass-spring, joints, parts, and materials)
- [ ] 7.5.3 Python compiler: generates Blender scene geometry, binds Geometry Nodes, and maps shared PBR materials
- [ ] 7.5.4 TypeScript compiler: generates Three.js scene geometry, binds WebGL PBR materials, and connects Web Worker simulation
- [ ] 7.5.5 Automated verification sandbox: 1-second headless test renders in both Blender and Three.js
- [ ] 7.5.6 Catalog registration and versioning: saves newly validated declarative templates to `kits/templates/` for future project reuse

**Done when:** a declarative pendulum/spring mechanism renders in Blender, runs interactively in Three.js, passes the test sandbox, and registers in the template catalog.

### 7.6 Lab interactions beyond sliders — M — needs 4.7, 6.4, 7.3
- [ ] 7.6.1 Interactive UI components beyond sliders: buttons, toggles, menus and presets, declared in `LabSpec` with units and bounds
- [ ] 7.6.2 3D camera controls: orbit, zoom and pan with limits and a reset view
- [ ] 7.6.3 Direct interaction with scene objects (click, select, drag), mapped to declared, bounded parameters, never to arbitrary state
- [ ] 7.6.4 Keyboard-operable equivalents, reduced motion, and the static fallback for every interaction
- [ ] 7.6.5 Thumbnails and reference checks still run at each chapter's preset, whatever the interaction state
- [ ] 7.6.6 2D or 3D per chapter, not per lab (owner, 2026-11-12). The author never picks a technology: the instructions form offers a "Lab style" (let us choose per chapter, the default; charts and controls; include a 3D scene), the planner proposes 2D or 3D for each chapter (controls, charts and number comparisons are 2D; rotating, moving through or dragging things in space is 3D), and each round-1 chapter card has a 2D/3D switch. One lab may mix both
- [ ] 7.6.7 2D chapters use React + SVG (the existing `apps/studio/lab/Chart.tsx` approach, so plotted values stay exactly checkable) and Canvas 2D for animations with many moving particles; 3D chapters use Three.js. No new chart or 2D library

**Done when:** a lab mixing a 2D chapter and a 3D chapter passes review with a chapter switched from 2D to 3D in round 1, a 3D lab chapter can be orbited and an object dragged within bounds, every interaction has a keyboard equivalent, and the reference cases still pass.

---

## Phase 8 — Pilot acceptance

### 8.1 Full failure suite — M — needs 6.5, 7.4
- [ ] 8.1.1 Re-run the §14 failure tests against staging
- [ ] 8.1.2 Re-run T1–T13 on the final build
- [ ] 8.1.3 Fix or formally accept each failure

**Done when:** all pass, or each exception is signed off.

### 8.2 Security and accessibility review — M — needs 8.1
- [ ] 8.2.1 Independent review of ingest, sandboxing, the localhost boundary and publication
- [ ] 8.2.2 Penetration test of the lab origin and private artifact URLs
- [ ] 8.2.3 Accessibility pass on the Studio, page and lab

**Done when:** no critical or high finding remains open.

### 8.3 Operations — M — needs 5.4, 6.1
- [ ] 8.3.1 Metrics and alerts for queue depth, failures and spend
- [ ] 8.3.2 Database and object backup, with a tested restore
- [ ] 8.3.3 Runbooks for stuck jobs, runaway GPUs and takedown
- [ ] 8.3.4 Documented, repeatable pilot setup on one local machine

**Done when:** a restore has been tested and a spending alarm has fired in a drill.

### 8.4 End-to-end acceptance — S — needs 8.1
- [ ] 8.4.1 Run the §14 script on T0 three times: upload, submit changes, approve, recover, review, publish to staging, download, new draft
- [ ] 8.4.2 Compare cost and turnaround with targets

**Done when:** all three runs pass.

### 8.5 First real project — M — needs 8.2, 8.3, 8.4, D3
- [ ] 8.5.1 Choose a real project with an author willing to review it
- [ ] 8.5.2 Author completes the full flow on the local machine, in person or with a team member operating it
- [ ] 8.5.3 Check each requirements success criterion against the result
- [ ] 8.5.4 Author decides whether to publish; editorial handling stays separate
- [ ] 8.5.5 Write the pilot report: results, cost, failures and next scope

**Done when:** the author signs off the video, and every pilot success criterion has recorded evidence.

---

## Main risks

| Risk | Early signal | Response |
|---|---|---|
| Docling is weak on real equations | Task 1.7 | Use page images for equations; flag unverified quotes |
| Blender is slower or costlier than assumed | Task 1.10 | Shorten hero shots; change engine if S1 allows |
| 6 GB GPU cannot render the kit | Task 6.2 | Remeasure representative scenes and reduce complexity locally; rented work stays deferred |
| `recorded_data` path lacks real data | Task 1.3 (T11) | Confirm with a real dataset in 8.5 |
| The example simulator cannot be recovered | Task 0.1 | Rebuild from the proposal, or drop `reviewed_simulation` from V1 |
| No real-paper/scientific reviewer is assigned | Tasks 1.6 and 7.2 | Real-paper scoring and simulator acceptance remain pending; assign a reviewer |
