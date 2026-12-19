# MenuMotion — Final Architecture (V1)

**Status:** Design and implementation in progress; local foundation, profile/access boundary and S1/S2/S4/S5 evidence recorded through 2026-11-09. Main project/ingest/render/publication flows remain unimplemented. The [Task 1.11 rebaseline](Implementation_Plan.md) is a draft with dates, capacity, assignees and team acceptance still open.
**Related:** `../MenuMotion_Requirements.md` (section 15 lists differences) · `Review_and_Decisions.md` (why each choice was made) · `MenuMotion_Final_Architecture.drawio` (diagram)

**Product flow:** upload a ZIP with instructions → the instructions choose the outputs (any of video, lab and page; the page is optional and selected by default) → the author presses Start round 1 → the author reviews in three rounds (written storyboard → rough storyboard → animation preview), submitting changes in each → author approves → system produces the final video, lab and page → author signs off → stable public link, plus a dashboard for downloads. The product-level description is in [the requirements](../MenuMotion_Requirements.md).

---

## 1. V1 scope

| In V1 | Starting value |
|---|---|
| Inputs | Anything the author has: PDF manuscript, CSV data, optional PNG/JPEG figures, optional WAV/MP3/M4A voiceover, optional model code (stored, not run). A TXT/Markdown instructions file is required and names the requested outputs; intake asks for it when missing |
| Project size | One manuscript, one language, 3–6 scenes |
| Video | When requested: 60–180 seconds (pilot 180 s) with captions. Narrated when a voiceover is supplied, otherwise silent with on-screen text |
| Lab | When requested: one per project, from supported templates, with controls, 3D camera and bounded direct interaction (Task 7.6) |
| Output | An optional research page (a high-level placeholder when requested without details), one stable URL, one owner download package |
| Domain | Micro/nano-motors, active matter |

**Not in V1:** arbitrary AI-generated render code or JavaScript, executing uploaded scripts, user-supplied `.blend` files, multiple languages, Kubernetes, a separate vector database.

---

## 2. Decisions that shape everything

| # | Decision | Why |
|---|---|---|
| 1 | **The LLM writes typed specs, never render code.** Trusted adapters execute `SceneSpec`, `LabSpec` and `PageSpec`. | Safer, reproducible, cheap to revise; direct edits use no tokens. |
| 2 | **One internal render contract, four adapters** (Matplotlib, Manim, Three.js, Blender) plus an ffmpeg compositor. | One queue, cache, provenance and UI. No per-tool web services. |
| 3 | **Compute science once, then visualize it.** Renderers consume canonical results; they never invent their own physics. | The video and lab cannot disagree. |
| 4 | **The voiceover is the timeline** when one is supplied. | Keeps visuals in sync, and exposes narration edits that would break it. |
| 5 | **Review in three cheap rounds, render finals once:** written storyboard → rough storyboard (stills + animatic) → low-quality animation preview. | Most decisions happen while changes cost cents and seconds, not GPU hours. |
| 6 | **Text and evidence labels are overlays**, stamped by the compositor from the scene's evidence status. | A typo fix is an ffmpeg pass, and a label can't be forgotten or misworded by a model. |
| 7 | **GPU workers run only reviewed code.** No untrusted code ever gets a GPU. | Avoids the hardest sandboxing problem. |
| 8 | **Storyboard approval permits production. Only final sign-off permits publication.** | No one publishes unseen output. |
| 9 | **A release is immutable; publishing swaps a pointer** only after every required object and check exists. | Atomic publish, instant rollback and unpublish; no partial release. |
| 10 | **Code-controlled workflow, not an autonomous agent.** LLM calls have no tools. | Known inputs and outputs, cheap retries, and a smaller prompt-injection surface. |
| 11 | **PostgreSQL is both workflow truth and job queue.** | A job is created in the same transaction as the state change, so nothing to reconcile between two systems. |

**Cost shape (estimates):** about **$1.15 of LLM per project** against **$1–14 of GPU** when a quarter of the video is Blender. The largest cost lever is Blender shot length.

---

## 3. What the supplied examples establish

**`example/Information Horizon Lab.html`** is about 146 KB, with 124 KB of hand-written JS on Three.js r128.

| Reusable shell → lab runtime | Bespoke science → stays a reviewed module |
|---|---|
| 6-chapter guided tour; play, pause, step, new trial | Janus particle model with delayed-feedback steering |
| Sliders, presets, keyboard shortcuts | Monte Carlo calibration of the estimator |
| Web Worker batch runner, seeded RNG, WebGL and Worker fallbacks | Tracking-patch and loop-stage visuals |
| Survival, advantage and convergence charts | Custom 3D bench and micro views |
| Parameter table, assumptions panel, "Simulation · not experimental data" banner | Embedded reference sweep |

- **V1 will not auto-generate a lab this bespoke.** It generates labs in this shell from templates; the example's science is ported by hand as a reviewed module (section 9).
- **The embedded reference arrays were "computed offline with this page's engine".** They are self-consistency data, not independent evidence, and need provenance before reuse.
- Its Worker is built from a Blob, and Three.js r128 comes from a CDN. Published labs should pin and bundle dependencies and use a built worker file.

**`example/Active Matter…MenuMotion.html`** is a saved Wix article with an externally hosted MP4 and a link out to a lab on `*.workers.dev`. Use it as a content reference: status banner, type and collection, authors, abstract, video, lab. Its runtime is not a starter.

**Video screenshots** (8 minutes) show three visual families. No source project was supplied, so the original renderer is unknown; these are the tool mappings we choose:

| Visual family | V1 tool |
|---|---|
| Kinetic titles, flow chains ("fuel → reaction → bubbles → speed") | Manim |
| Swarms with a target ring | Three.js capture, or Blender for hero quality |
| Refractive close-ups of tube and bubbles | Blender Cycles |

---

## 4. System overview

```mermaid
flowchart LR
  subgraph Browser
    S[Author Studio]
    V[Public research page]
    L[Lab iframe on separate domain]
    V --> L
  end
  subgraph Edge[Cloudflare]
    PW[Publish Worker]
    R2[(R2 object storage)]
    PW --> R2
  end
  subgraph Core[Application host]
    API[FastAPI]
    PG[(PostgreSQL: state, jobs, events)]
    ORCH[Pipeline worker]
    API --> PG
    ORCH --> PG
  end
  subgraph Pools[Workers: HTTP lease only]
    ING[Ingest pool: gVisor, no GPU]
    CPU[CPU pool: Matplotlib, Manim, ffmpeg, Chromium]
    GPU[GPU pool: Blender]
  end
  S -->|REST and SSE| API
  S -->|presigned upload| R2
  V --> PW
  ORCH -->|LLM gateway| CL[Model provider]
  ING & CPU & GPU -->|lease, heartbeat, result| API
  ING & CPU & GPU -->|presigned get and put| R2
```

| Layer | Choice | Reason |
|---|---|---|
| Studio UI | React, TypeScript, Vite, TanStack Query | Private interactive app; SSR adds nothing |
| Published page | Same React components rendered to static HTML | Preview matches publication exactly |
| API | FastAPI, Pydantic, SQLAlchemy, Alembic | Pydantic generates LLM schemas and TypeScript types |
| State and queue | PostgreSQL with `FOR UPDATE SKIP LOCKED` | One datastore at pilot scale |
| Objects | Cloudflare R2, content-addressed; local S3-compatible store in development | No egress fees, which matters for video |
| Delivery | Cloudflare Worker + R2; MP4 with faststart | Consider Cloudflare Stream if buffering becomes a real complaint |
| PDF parsing | Docling | MIT licensed; PyMuPDF is AGPL or commercial |
| CSV profiling | DuckDB | Units, ranges and nulls without an LLM |
| Audio | faster-whisper with word timestamps; ffmpeg | Local, no LLM tokens |
| Auth | None in V1: one local user, Studio bound to localhost. Hosted OIDC and ownership checks before any hosted deployment | Decided 2026-11-09; V1 is built and run locally |
| Deployment | Docker Compose in development. Pilot: one application host, managed PostgreSQL, R2, on-demand GPU | No Kubernetes until load demands it |

**Workers hold no database or LLM credentials.** They call `/internal/*` with short-lived job-scoped tokens and move files through presigned URLs. Renderer processes get local paths only.

---

## 5. User journey and approvals

```mermaid
stateDiagram-v2
  [*] --> Ingesting: ZIP uploaded and verified
  Ingesting --> NeedsInput: missing or unconfirmed
  NeedsInput --> Ingesting: author responds
  Ingesting --> Planning: no blocking issues
  Planning --> StoryboardReview: video and lab storyboards ready
  StoryboardReview --> StoryboardReview: author submits changes
  StoryboardReview --> Generating: author approves frozen revision
  Generating --> FinalReview: complete candidate and checks
  Generating --> StoryboardReview: unrecoverable failure
  FinalReview --> StoryboardReview: changes needed
  FinalReview --> Live: author publishes exact candidate
  Live --> StoryboardReview: new draft, release stays live
```

| Stage | What runs | LLM | Output |
|---|---|---|---|
| **Upload** | Signed upload, checksum on completion | None | Stored archive |
| **Ingest** | Safe unpack, malware scan, hash files, Docling, DuckDB, voiceover transcription | Only for ambiguous file roles | Immutable input snapshot |
| **Intake check** | Checks instructions, file roles, metadata, units, data type, target length and transcript. The author resolves only the listed issues, then presses Start round 1 (no automatic start, owner 2026-11-12) | None | Frozen intake |
| **Round 1: written storyboard** | Evidence Pack, then a quick low-token proposal for the requested outputs: scenes and lab chapters in words, plus the page | Yes | Revision 1 |
| **Round 2: rough storyboard** | Representative still per video shot, animatic with narration timing, thumbnail per lab chapter, real page render | None | Preview set |
| **Round 3: animation preview** | Fast low-quality render of each scene's real animation ("playblast"); the working lab to try out | None | Animation preview set |
| **Review loop (every round)** | Author edits video scenes and lab chapters directly or writes change requests, then chooses **Submit changes**. Each request changes only its target, and the new revision is shown as a diff. An earlier-round edit voids later rounds for the affected items only | Only for written requests | Revision N |
| **Approve (after round 3)** | Freeze storyboard, lab, page, input hashes and narration choice; record costs as they are billed (no estimate shown, no cap) | None | Production snapshot |
| **Generate** | Render changed scenes, build lab, composite, captions, checks | Checks only | Candidate manifest |
| **Final review** | Author views actual outputs and accepts each scene | None | Approval bound to candidate hash |
| **Publish** | Build release, swap pointer, build export | None | Stable URL, downloads |

**Approval rules:**
- Every approval references a content hash. Changing narration, data or visuals voids exactly the affected approval, and any downstream final approval.
- Final review lists every scene with its evidence label, checks and an accept control. Publish stays disabled until all scenes are accepted and no critical warning is open.
- AI output is never auto-approved.
- Project state and release state are separate. A published project can have a new draft in progress while its release stays live.

**Voiceover cases:**

| Case | Behavior |
|---|---|
| Recording supplied | The approved transcript is the narration and its timestamps set scene durations. Wording edits are flagged because the audio no longer matches: re-upload that segment or keep the audio. |
| No recording | No TTS in V1 (D9). The video is silent, with on-screen text and captions; timing comes from the storyboard durations. |

**A CSV does not imply a simulator.** If equations, parameter definitions, units or validated model code are missing, the plan proposes a data explorer or a labelled illustration and lists what would be needed for a simulation.

**Instructions choose and shape the outputs, within limits.** The required instructions file names the requested outputs (video, lab or both) and describes each; only the sections for requested outputs are required (Task 3.10). The planner follows them for audience, emphasis, length, style, which results to show and what the lab should let viewers do. They cannot change evidence labels, approval gates or policy, and cannot introduce a claim without a source. A request no template can build appears in the storyboard as unsupported, with the nearest available alternative.

---

## 6. Core data contracts

Pydantic is the source of truth; JSON Schema and TypeScript types are generated from it. A `ProjectSpec` revision holds:

| Part | Contents |
|---|---|
| `ResearchBrief` | Problem, method, supported findings, limitations, unresolved questions |
| `EvidencePack` | Claims, figures, equations, datasets, each with a stable ID, page and verbatim quote, or dataset hash and columns |
| `StoryboardSpec` | Video storyboard: ordered `SceneSpec` records |
| `LabSpec` | Lab storyboard (ordered `LabChapterSpec` records), mode, template, model version, bounds, assumptions, reference cases |
| `PageSpec` | Metadata, typed sections, citations, licenses, public file selection |

The [local evidence slice](subsystems/Local_Evidence_Pack.md) verifies source/page quotes,
stores immutable packs and builds source-grounded briefs. Three independent
installed-model T0 runs passed 100% exact claim recall and quote matching after
owner-confirmed intake metadata. A ready frozen intake and complete supported
brief allow `planning_ready: true` for draft planning; `approved` remains false
and author review is still required. Real-paper calibration remains open.
Private gVisor crop/page jobs and the installed vision-model path are connected
and tested locally. No external provider or paid call is configured.

```jsonc
// SceneSpec
{
  "id": "s03",
  "title": "Bubble recoil drives the motor",
  "evidence_label": "illustration",  // recorded_data | model_output | illustration | ai_illustration
  "narration": { "source": "voiceover", "start": 41.20, "end": 58.75, "text": "…" },
  "sources": [{ "evidence_id": "c12", "page": 4, "quote": "…" }],
  "visual": {
    "adapter": "blender",
    "template": "hero_object_closeup@2",
    "params": { "object": "tube_motor", "camera": "dolly_in", "bubbles": 0.7 },
    "results_ref": null
  },
  "overlays": [{ "kind": "flow_chain", "items": ["fuel", "reaction", "bubbles", "speed"], "at": 2.0 }],
  "unresolved": [],
  "content_hash": "sha256:…"
}
```

```jsonc
// LabSpec, using the example's parameters
{
  "mode": "reviewed_simulation",     // data_explorer | reviewed_simulation | declarative_simulation | precomputed_sweep
  "template": "feedback_delay_lab@1",
  "model_version": "active-matter-core@1.0.0",
  "evidence_label": "model_output",
  "params": [
    { "id": "dp", "label": "Position age", "min": 0, "max": 100, "default": 0, "source": "c07" },
    { "id": "nz", "label": "Measurement noise", "unit": "deg", "min": 5, "max": 35, "default": 10, "source": null }
  ],
  "constants": { "tauR": 2.58, "v": 10, "L": 30 },
  "seed": 42,
  "chapters": [], "charts": [], "assumptions": [],
  "reference_cases": [{ "params": {}, "metric": "G", "expected": 0.0, "tolerance": 0.0, "source": "author_supplied" }]
}
```

`LabSpec.chapters` is the lab storyboard. The author reviews its chapters the same way as video scenes.

```jsonc
// LabChapterSpec
{
  "id": "l02",
  "title": "Age the position estimate",
  "viewer_goal": "See how steering loses value as the position measurement ages",
  "preset": { "dp": 50, "nz": 10 },
  "visible_controls": ["dp", "nz"],
  "chart": "value_vs_delay",
  "takeaway": "…",
  "evidence_label": "model_output",
  "sources": [{ "evidence_id": "c07", "page": 9, "quote": "…" }],
  "unresolved": [],
  "content_hash": "sha256:…"
}
```

**Canonical results** are a versioned artifact (Parquet or NPZ) with units, model version, parameters, seed and reference checks. A scene refers to them through `results_ref`, and the lab reads the same model version.

---

## 7. Render API

Build one job contract and one small adapter SDK. These tools already have programming interfaces, so they do not need four exposed services.

```python
class Adapter(Protocol):
    def catalog(self) -> list[TemplateInfo]: ...          # name, JSON Schema, one-line description, preview frame
    def validate(self, spec: RenderSpec) -> list[Issue]: ...
    def estimate(self, spec: RenderSpec) -> Estimate: ... # seconds, frames, pool, cost
    def plan(self, spec: RenderSpec) -> list[Chunk]: ...
    def render(self, chunk: Chunk, inputs: Path, out: Path, on_progress) -> RenderResult: ...
    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]: ...
```

```jsonc
// Job envelope, identical for every adapter
{
  "job_id": "…", "attempt_id": "…", "project_id": "…", "revision": 7,
  "adapter": "blender", "adapter_version": "<exact Blender build>+kit-0.3",
  "template": "swarm_field@3", "params": {},
  "inputs": [{ "name": "trajectories", "sha256": "…" }],
  "timing": { "fps": 30, "frames": 540 },
  "quality": "still | preview | final",
  "resolution": [1920, 1080], "alpha": false, "seed": 42
}
```

`catalog()` generates the template list placed in prompts, so prompts cannot drift from what adapters accept.

| Adapter | Use for | Pool | First templates | Later |
|---|---|---|---|---|
| **Matplotlib** | Anything showing real data | CPU | `line_reveal`, `scatter_fit` | `bar_compare`, `heatmap_evolve` |
| **Manim** | Equations, diagrams, titles, figure callouts | CPU | `title_card`, `flow_chain`, `figure_callout`, `equation_build` | `loop_diagram` |
| **Three.js capture** | Particle fields, lab replays | CPU or GPU | `lab_replay` | `particle_field` |
| **Blender** | Hero shots needing real light and glass | GPU | `hero_object_closeup` | `swarm_field` |
| **Compositor** (ffmpeg) | Plates, overlays, badges, audio, captions | CPU | Always last | |

- **Recorded data** only goes through Matplotlib or a chart template, and a deterministic check compares plotted values with source rows.
- **No template fits?** Use `figure_callout` on the author's figure, or leave a clearly marked placeholder with an unresolved flag. V1 does not generate code as a fallback.
- **Every template declares its most representative frame** for review stills, because a literal first frame is often empty: a finished title or equation, a fully drawn chart using real CSV values, or a mid-shot view for Three.js and Blender. Stills carry the scene's evidence label, appear as they finish, and re-render only when the shot's content hash changes.
- **Three.js has two roles from one codebase:** the browser lab runtime, and headless Chromium stepped through `window.__seek(t)` for video shots.

---

## 8. Blender server-side rendering

```mermaid
flowchart TD
  A[Frozen scene spec] --> B{Chunk hashes already stored?}
  B -- all --> Z[Reuse]
  B -- some or none --> C[Planner]
  R[Canonical results] --> D
  C --> D[Bake job: one validated cache]
  D --> E[Split missing frames into 60-frame chunks]
  E --> F[(jobs table, pool = gpu)]
  G[GPU manager: queue depth] -->|start or stop| H[Rented GPU node]
  H -->|lease chunk| F
  H --> I[Worker agent: startup GPU self-test]
  I --> J[Blender container: no network]
  J --> K[Validate frames, upload lossless chunk]
  K --> L[Concat and scene QA on CPU]
  L --> M[Compositor]
```

**Template kit.** Versioned `.blend` files, each with one entry script, materials, lighting rigs and camera paths. Domain kits are required because Blender cannot invent a credible research object from text. V1 kit: tube, Janus sphere, bubbles, substrate, target ring.

```bash
blender --background --factory-startup --disable-autoexec \
  --python-exit-code 1 template.blend \
  --python /kit/entry.py -- --job /job/chunk.json
```

Install the official pinned Blender build, not a distribution package. Blender reads arguments in order, so keep this order and confirm the command on the chosen build. Data arrives as NPZ or CSV and drives Geometry Nodes instancing.

| Quality tier | Output | Used for | Rough cost |
|---|---|---|---|
| Still | 960×540 representative mid-shot frame, low samples | Storyboard card | Seconds; unmeasured until spike S2 |
| Animatic | Stills, slow motion, voiceover | Storyboard playback | No extra render |
| Motion preview | 480p, 12–15 fps, on request per shot | Checking camera motion | Minutes |
| Final | 1080p, 30 fps | After approval only | GPU hours |

Engine, samples, resolution, color management and denoising are all part of the cache key. These profiles are starting points to benchmark, not turnaround promises.

**Rules that prevent expensive bugs:**
- **Bake once.** A stateful simulation runs in one job and all chunks read that cache, or chunks diverge and seams show.
- **Reuse by chunk.** The cache key covers template, parameters, inputs, quality and frame range. A lost node costs at most one 60-frame chunk.
- **Verify the GPU at startup.** Render one test frame and assert the expected device; host availability does not select it.
- **Validate before upload.** Check frame count, dimensions, black or NaN frames and sudden brightness jumps. Then encode one lossless FFV1 segment per chunk.
- **Record cost as billed.** `estimate()` stays internal for scheduling and recording charges; the author sees no estimate and there is no project cap (owner, 2026-11-12).
- **Never publish partial output.** A final failure preserves logs and valid chunks, and leaves any existing release untouched.

**Compute.**
- Development: the RTX 3060 Laptop GPU (6 GB) on this machine. S1/S2 now runs checksum-pinned official Blender 4.5.15 LTS in a local container; ffmpeg is available in the CPU image. The small synthetic tube/bubbles benchmark fits, but heavy-scene capacity and peak GPU memory remain unmeasured. The local spike passes GPU device nodes, driver libraries and OptiX denoiser data explicitly; it does not install a host GPU runtime or configure providers.
- Pilot: on-demand 24 GB-class pods, one job per GPU, self-terminating after 3 idle minutes, behind a `GpuProvider` interface. Leases make interruptible GPUs usable.

**Isolation.**

| Workload | Isolation |
|---|---|
| Blender with reviewed templates and validated params | Dedicated GPU host. Non-root container, read-only root and inputs, bounded output, no network, no host sockets, resource limits. The agent handles transfers outside the container |
| User-supplied `.blend` | Not accepted in V1; these files can embed Python |
| PDF, audio, image, GLB parsing | Ingest pool: CPU only, gVisor, no network, no credentials |

A shared Docker daemon is not a tenant boundary, and `--disable-autoexec` does not make explicit arbitrary Python safe. gVisor's GPU documentation covers CUDA workloads on selected GPUs and drivers; I found no confirmation for OptiX, which decision 7 makes unnecessary.

**Engine.** Keep **Cycles with OptiX** for refractive hero shots. S1 verified native headless EEVEE on Blender 4.5.15 LTS with the local RTX 3060/NVIDIA OpenGL driver, without Xvfb or host display sockets; it is a fast local preview option, subject to per-template visual/material review. This does not establish another GPU/driver's compatibility or visual parity with Cycles. S2 verified local OptiX rendering and denoising with CPU devices disabled; the installed driver's `nvoptix.bin` needs a read-only mount alongside its libraries. Reproduction and engine evidence are in `evals/spikes/s1-s2-blender/`.

**GLB for labs.** Geometry and basic materials can be exported for Three.js. Blender shaders, physics and compositing do not carry over automatically, so export is tested per template.

---

## 9. Science and interactive labs

**Science → canonical results → visualization.** For a browser simulation, the reviewed TypeScript core runs in the lab's Web Worker, and the same core runs in Node on the CPU pool to export trajectories for Blender and video. This avoids a second physics implementation. Reference cases are checked within declared tolerances; a shared seed alone does not guarantee identical results across devices.

| Lab mode | What it is | Requires | Release |
|---|---|---|---|
| `data_explorer` | CSV-driven charts, filters, comparisons. No simulation claim | A clean dataset | V1 first |
| `reviewed_simulation` | Hand-ported, reviewed model in the lab shell | Reference cases | V1, active-matter port |
| `declarative_simulation` | ODE/SDE as math expressions, parsed by an allowlisted evaluator with no `eval`; declarative 3D mechanisms (`CompoundRigSpec`) compiled to Blender and Three.js | Equations, parameters, units, reference values, geometry parts | V1 stretch |
| `precomputed_sweep` | Interpolates stored outputs; shows the valid range and approximation | A completed sweep | After V1 core |
| AI-written kernel | Pure `step(state, params, rng)` in a Worker | Golden tests, stronger sandbox | Later |

**Automated 3D Mechanism Synthesis (`CompoundRigSpec`):**
When no existing template in `kits/` matches an author's physical system (e.g., coupled pendulums, spring-mass dampers), the planner generates a typed declarative structure describing parts, dimensions, joints, materials, and motion ODEs.
1. **Separation of Rig vs. Rendering Environment:** The LLM defines only the physical parts and connections. Pre-built rendering templates provide broadcast-quality studio lighting (calibrated HDR dome, shadow-catcher ground) and a shared PBR Material Dictionary (`polished_brass`, `matte_steel`, `amber_glass`).
2. **Dual Engine Compilation:** Python compiles the JSON spec into Blender Geometry Nodes for ray-traced Cycles video rendering; TypeScript compiles the exact same JSON spec into Three.js primitives and WebGL PBR materials for the interactive browser lab.
3. **Quarantine & Verification Sandbox:** Newly synthesized templates run a 1-second headless test render in both engines. Once validated, they are saved into `kits/templates/` with versioning and added to the template catalog for future project reuse.

**Published use requires no server and no LLM.** Blender is never called from a slider.

**Lab chapter previews.** Each chapter in the lab storyboard gets a thumbnail from the real lab code, and clicking it opens the working chapter. A data explorer shows its real chart at the chapter's preset. A simulation runs seeded in headless Chromium for the time its template declares, then captures the frame. A request no template can build gets a clear placeholder and the suggested alternative. Thumbnails carry the evidence label, appear as they finish, re-render only when the chapter's content hash changes, and add no LLM calls. They depend on spike S4, and WebGL capture may be slow or need a GPU.

**Isolation (tested in Chrome, 2026-11-08):**

| iframe sandbox | Built worker file | Blob worker |
|---|---|---|
| `allow-scripts` only | **SecurityError** | Works |
| `allow-scripts allow-same-origin` | Works | Works |

- **D10 (owner, 2026-11-12): one site, with the lab on a subdomain** (for example `lab.<site>`). The lab keeps a separate origin, so the policy below still applies. Because the subdomain shares the site, cookies must be host-only (`__Host-` prefix, never `Domain=` the parent), and CSRF protection must not rely on SameSite.
- **V1:** serve labs from **their own origin (the lab subdomain)** with `sandbox="allow-scripts allow-same-origin"`, no cookies and a built worker file. This is safe only because the lab's origin differs from both the Studio and the public page; never use it on the application origin. V1 lab code is also all reviewed.
- **When AI-written kernels arrive:** use `allow-scripts` alone with a Blob worker, and design asset CORS for an opaque origin.
- **CSP:** `default-src 'none'`, with `script-src`, `worker-src`, `connect-src`, `img-src` and `style-src` limited to `'self'` and what the built bundle needs, plus `frame-ancestors` for the known page origins.
- Validate `postMessage` origin, exact source window and schema. S5 passed locally in Chrome, Firefox and supplemental Linux WebKit; actual Safari/macOS verification remains open.

**Lab requirements:** defaults reproduce reference values within tolerance; every parameter has units and a source, or a visible "assumed" flag; bounds are enforced; trial counts and runtime are limited; the evidence banner cannot be removed. Interaction goes beyond sliders: buttons, menus and presets, 3D camera orbit/zoom/pan with limits, and direct click/drag on scene objects mapped only to declared, bounded parameters (Task 7.6). Provide labelled keyboard-operable equivalents, reduced motion, pause and reset, and a static fallback. An unsupported simulator is shown as unavailable with an alternative, never as a fake working control.

---

## 10. LLM strategy

The [local gateway slice](subsystems/Local_LLM_Gateway.md) now verifies this interface using
fixed synthetic responses, strict schemas, refusal handling, memoization and
transactional simulated budgets. It does not configure any provider or enable
real inference; D8 remains provisional. The routing and commercial assumptions
below remain design inputs pending provider evaluation.

All calls are server-side through a narrow gateway keyed by stage. They use structured output against the Pydantic schema, carry no tools, and are built from current project state rather than chat history. Model and effort are configuration.

| Stage | Model | Effort | Mode | Context sent |
|---|---|---|---|---|
| Archive, PDF text, CSV profile | None | | | Deterministic parsers |
| Ambiguous file roles | Haiku 5.5 | low | Sync | File list, CSV headers |
| Evidence Pack | Sonnet 5.5 | medium | Sync | Parsed text, figure crops |
| Combined plan | **Opus 5.5** | high | Sync | Evidence Pack, author instructions, transcript, catalog |
| Scene parameters | Sonnet 5.5 | medium | Sync | Scene, needed evidence, one template schema |
| LabSpec | **Opus 5.5** | high | Sync | Equations, parameters, template schema |
| PageSpec | Sonnet 5.5 | medium | Sync | Brief and evidence summary |
| Scoped revision | Sonnet 5.5; Opus when meaning or model changes | medium | Sync | One scene, the request, cached context |
| Claim checks | Haiku 5.5 | medium | Batch after approval | Claim and cited passage pairs |
| Visual QA | Sonnet 5.5 | low | Batch after approval | Contact sheets and expected spec |

Model IDs: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`.

**Provider selection.** Claude is the starting default, and the gateway keeps the provider replaceable. Before locking routing, run the same 5–10 representative papers through the candidates, including Opus at lower effort on the Sonnet stages. Score source-reference accuracy, unsupported-claim rate, narration fidelity, valid template selection, edit acceptance, render success, latency and cost per accepted release. Quality should decide, since total LLM spend is small.

**Token optimization, largest savings first:**
1. **Parse once**, cached by file hash and parser version, keeping page anchors. The Evidence Pack (about 7k tokens) replaces the manuscript downstream.
2. **Retrieve when the pack isn't enough.** It is lossy, so a revision needing other material pulls targeted sections using PostgreSQL full-text search. Add embeddings only if measured recall requires them.
3. **Profile CSVs in code.** Send schema, units, summary statistics and a few sample rows, never the file.
4. **Selective vision:** figure crops, plus page images only where equations failed to parse.
5. **Patch, don't regenerate.** Revisions change one scene. Direct edits use no tokens.
6. **Send only the chosen template's schema**, with a one-line catalog for the rest.
7. **Stable prefix caching:** system → catalog and few-shot examples → Evidence Pack → volatile scene. Author pauses often exceed 5 minutes, so revisions use the 1-hour TTL, which pays off from the third request. Verify from `cache_read_input_tokens`.
8. **Batch at 50%** only for post-approval work. Scene parameters are needed for storyboard previews, so they run synchronously.
9. **Memoize** on input hash and prompt version.
10. **Budgets:** per-request and per-project ceilings, reserved transactionally before concurrent calls and reconciled afterwards, with bounded retries and revision rounds.

**Estimated cost.** Assumes a 12-page paper, 8 figures, 6 scenes, 1 lab, 5 revision rounds. Token counts are planning estimates; thinking tokens are included in output; retries are not.

| Stage | Cost |
|---|---|
| Evidence Pack | $0.12 |
| Combined plan | $0.33 |
| 5 revision rounds | $0.21 |
| Scene parameters | $0.19 |
| LabSpec | $0.20 |
| Page, claim checks, visual QA, triage | $0.09 |
| **Total** | **about $1.15** |

Sending the full PDF and CSV to Opus on 20 calls would cost about **$7.30**. Instead of a fixed cap, authors pay per use with visible billing of what has been charged so far, with no estimates beforehand and no spending limit (D8, Task 5.6). Prices per MTok input/output: Opus 5.5 $4/$20, Sonnet 5.5 $2/$10, Haiku 5.5 $0.10/$0.50 under 100K-token prompts. Cached 2026-10-06; check before budgeting.

**Rented Blender GPU cost scenarios**, assuming 25% of frames at $0.69/h. These frame rates and billing figures remain assumptions until the rented-GPU portion of spike S2.

**Local S2 measurements (2026-11-09):** Blender 4.5.15 LTS, RTX 3060 Laptop GPU 6 GB, driver 595.99.02, synthetic tube/bubbles illustration. Three sampled frames per tier at the same absolute times; per-frame time includes rendering and PNG saving. The warm mean averages the two frames after first-frame initialization. Cycles uses OptiX rendering/denoising, fixed samples, seed 42 and AgX. These are local small-scene measurements, not rented-GPU estimates or a production quality gate.

| Engine / tier | Resolution / samples | First frame | Warm mean |
|---|---|---|---|
| EEVEE still | 960×540 / 16 | 13.280 s | 0.124 s/frame |
| Cycles still | 960×540 / 16 | 1.158 s | 0.267 s/frame |
| Cycles motion preview | 854×480 / 16 | 1.103 s | 0.212 s/frame |
| Cycles final | 1920×1080 / 64 | 4.266 s | 3.392 s/frame |

Evidence: `evals/spikes/s1-s2-blender/results/20261109T141505718483Z.json`. The rented 24 GB comparison is deferred under the local-only constraint. The table below retains **unvalidated rented-GPU cost scenarios**; do not apply the local timings to that hourly rate or claim Task 1.10 fully complete.

| Video length | 4 s/frame | 8 s/frame | 20 s/frame |
|---|---|---|---|
| 150 s (1,125 frames) | $0.86 | $1.72 | $4.31 |
| 8 min (3,600 frames) | $2.76 | $5.52 | $13.80 |

**Claude API behaviors to design around:**
- **Citations can't combine with structured outputs** (400). The Evidence Pack returns a page and verbatim quote, and code verifies each quote against the parsed text. Unmatched claims are flagged.
- **Forced `tool_choice` returns 400** on Opus 5.5 and Sonnet 5.5. Use `output_config.format`.
- **Opus 5.5 thinking can't be disabled** and effort defaults to `medium`. Set effort explicitly.
- **Refusals are real for science content.** Classifiers include `bio` and `cyber`, so biology or chemistry papers can false-positive. Check `stop_reason`, enable server-side `fallbacks` on Opus and Sonnet, and show the author a clear message. Haiku has no server-side fallback.

---

## 11. UI architecture

| Route | Screen | Main content |
|---|---|---|
| `/projects` | Dashboard | Project cards, stage, thumbnail, resume, published link, downloads |
| `/projects/new` | Upload | Drop ZIP or add files individually, progress, preferences |
| `/projects/:id/intake` | Intake issues, shown only when something blocks planning | File roles, data preview, units, metadata, transcript, missing inputs |
| `/projects/:id/storyboard` | Planning workspace | Video scenes, lab chapters, page, evidence, change requests, Submit changes, Approve |
| `/projects/:id/production` | Generation | Per-scene progress, queue, retry and cancel, cost |
| `/projects/:id/review` | Final review | Full video, real lab, page, per-scene accept, publish |
| `/projects/:id/versions` | History | Compare revisions and clips, roll back |
| `/projects/:id/downloads` | Owner artifacts | Originals, data, video, lab, reproducibility package, delete |
| `/r/:slug` | Published page | Current release |
| `/r/:slug/v/:release` | Fixed release | Citable version, never silently updated |

**Storyboard workspace:**

```text
┌ Project title v7  ● saved  Est. $4.10 / 12 min [Submit changes] [Approve ▸] ┐
│  [ Video ]  [ Lab ]  [ Page ]                                               │
├───────────────┬─────────────────────────────────┬───────────────────────────┤
│ SCENES        │  Preview: still / animatic      │ INSPECTOR: Scene 03       │
│ ▣ 01 Title    │  ┌───────────────────────────┐  │ Evidence: [Illustration▾] │
│ ▣ 02 Problem  │  │ keyframe + badge overlay  │  │ Template: [Hero close-up▾]│
│ ▶ 03 Recoil ⚠ │  └───────────────────────────┘  │ Camera, bubbles, palette  │
│ ▣ 04 Data     │  ▶ ───●────────── 0:41 / 2:30   │ ───────────────────────── │
│ ▣ 05 Result   │  Voiceover waveform, splits     │ Narration (from voiceover)│
│ ▣ 06 Close    │                                 │ Sources: p.4 "…"  ✓ match │
│ + add scene   │                                 │ Checks: ⚠ 1 unit missing  │
│               │                                 │ Ask AI to change this…    │
└───────────────┴─────────────────────────────────┴───────────────────────────┘
```

**Upload, public page, dashboard:**

```text
UPLOAD                         PUBLIC PAGE                     DASHBOARD
┌───────────────────────┐      ┌───────────────────────┐       ┌───────────────────────┐
│  Drop ZIP or browse   │      │ PRELIMINARY · NOT     │       │ My projects     [+New]│
│ ─ or add individually │      │ PEER REVIEWED         │       │ Active Matter…        │
│ Manuscript  ✓ a.pdf   │      │ Title, authors        │       │ ✓ Live  v2  2:30      │
│ Data        ✓ b.csv   │      │ ┌ Video ┐ PDF         │       │ Link  View  Edit      │
│ Instructions  ✓ c.md  │      │ └───────┘ Lab  Data   │       │ Download package      │
│ Voiceover     optional│      │ Abstract              │       │ Knudsen…              │
│ Length, aspect ratio  │      │ Interactive lab       │       │ ⏳ Scene 2/4  47%      │
│ [Analyze ▸]           │      │ Sources · Citation    │       │ View progress         │
└───────────────────────┘      └───────────────────────┘       └───────────────────────┘
```

| Concern | Approach |
|---|---|
| Video, Lab, Page | One revision covers all three, so they can't get out of step |
| Direct edit | Autosave as a patch with optimistic concurrency, no LLM, debounced still re-render |
| Submit changes | Sends direct edits and written requests together as one new revision. Each AI change is limited to its scene, lab chapter or page section; the diff allows reject per change |
| Reordering | By voiceover segment; otherwise offer re-alignment |
| Live updates | SSE with persisted event IDs and `Last-Event-ID`; polling fallback |
| Blocking warnings | Disable Approve or Publish and link to the exact field |
| Layout | Desktop first; panels stack under tabs on mobile |
| Public page | Article content first; lazy-load video and lab; captions always available |

**Component areas:** `upload/` (ZipDropzone, FileRoles) · `storyboard/` (SceneRail, ScenePreview, Inspector, VoiceoverTimeline, EvidencePanel, AiChangeDiff) · `lab/` (LabFrame, ChapterRail, ChapterInspector, ControlsTable) · `page/` (shared article components) · `review/` (SceneAccept, CompareClips) · `dashboard/` (ProjectCard, RenderProgress, DownloadPanel).

---

## 12. Backend

```text
POST  /v1/projects                                 GET  /v1/projects
POST  /v1/projects/:id/uploads                     POST /v1/uploads/:id/complete
GET   /v1/projects/:id/intake                      PATCH /v1/projects/:id/intake
GET   /v1/projects/:id/revisions/:rev              PATCH /v1/projects/:id/draft
POST  /v1/projects/:id/change-proposals            POST /v1/change-proposals/:id/{accept,reject}
POST  /v1/projects/:id/scenes/:sid/previews        GET  /v1/catalog/templates
POST  /v1/projects/:id/lab/chapters/:cid/previews
POST  /v1/projects/:id/change-sets                 POST /v1/projects/:id/storyboard-approval
GET   /v1/projects/:id/jobs                        POST /v1/jobs/:id/{cancel,retry}
GET   /v1/projects/:id/events                      (bounded polling)
GET   /v1/projects/:id/events/stream               (SSE; Last-Event-ID)
GET   /v1/projects/:id/candidates/:cid             POST /v1/projects/:id/candidates/:cid/approve
POST  /v1/projects/:id/candidates/:cid/scenes/:sid/approve
POST  /v1/projects/:id/publications                DELETE /v1/projects/:id/publications/current
POST  /v1/artifacts/:id/download-url               DELETE /v1/projects/:id

POST  /internal/jobs/lease                         POST /internal/jobs/:id/heartbeat
POST  /internal/jobs/:id/complete                  POST /internal/jobs/:id/fail
```

The local dashboard currently streams persisted `project.created`, `project.changed`,
`upload.changed`, `job.changed` and intake events inside `activity` frames, with
project-scoped replay cursors and polling fallback. See [Local_Dashboard.md](subsystems/Local_Dashboard.md).
The production event types below remain planned.

SSE event types: `job_progress`, `scene_preview_ready`, `lab_chapter_preview_ready`, `scene_complete`, `check_result`, `candidate_ready`, `job_failed`.

**Reliability.** Long operations return `202` and a durable ID.
- The state change and its job row commit in one transaction.
- Workers lease jobs with `FOR UPDATE SKIP LOCKED`, heartbeat, and use bounded retries with backoff and deadlines. A periodic sweep requeues expired leases.
- **Fencing:** completion is accepted only if `attempt_id`, lease and target revision still match, so a stale or duplicate worker can't overwrite newer work.
- Artifacts are content-addressed and written to attempt-specific staging paths, which makes retries idempotent.
- Workers record artifact metadata before dependents are scheduled. Object presence alone never advances a workflow.
- Cancellation stops the process group and prevents dependent scheduling; valid completed work stays reusable.
- Mutations require `Host` and `Origin` checks, idempotency keys and revision preconditions. Stale edits get `409` with a diff.

**Core tables:**

```text
users · projects · uploads · input_snapshots · source_items · evidence_items
project_revisions (doc JSONB, hash, parent) · scene_revisions (content_hash, spec, status)
change_proposals · generation_runs · candidates (manifest, hash)
jobs (pool, type, spec, status, lease_until, deadline) · job_attempts
artifacts (sha256, r2_key, mime, size, classification, producer, tool_versions, parents)
checks (target_hash, name, severity, evidence)
approvals (reviewer, scope, target_hash, created_at)
publication_releases (slug, version, manifest, is_current)
llm_calls (stage, model, prompt_ver, tokens in/out/cached/written, cost, request_id)
budget_ledger · project_events
```

**Local implementation (2026-11-09):** migration `003_core_model.sql` adds these
core table foundations with local S3 `object_key` storage, project/release state
guards and retryable project cleanup. Owner-scoped project metadata APIs are
available. The [local job system](subsystems/Local_Job_System.md) now runs a fixed synthetic
probe with leases, retries and fencing. [Local uploads](subsystems/Local_Uploads.md) now
verify synthetic ZIP/file bytes with retryable signed transfers. The
[safe-ingest handler](Safe_Ingest.md) now checks them offline under gVisor and
freezes accepted source snapshots. The [offline parser](subsystems/Local_Parsing.md) now
provides PDF/page, CSV/unit and draft word-timestamp reports with scoped cache
and anchored full-text search; real-paper calibration remains pending. The
[local intake slice](subsystems/Local_Intake.md) now chains ingest/parsing, links blockers
to correction fields and freezes a private planning handoff. Semantic triage,
T0 automatic acceptance and planner execution remain pending. Production adapters, revision mutation
protocols, approval and publication services remain later work; the schema alone does not enforce those complete
workflows. D3 remains undecided and testing uses synthetic data only. See
[Core_Data_Model.md](Core_Data_Model.md).

**Provenance is a by-product:** the hash chain from input to spec to artifact to approval is already stored.

```text
r2://releases/{project}/{release}/
  index.html  page.json  video-1080.mp4  video-720.mp4  captions.vtt  poster.jpg
  lab/{index.html, lab.json, worker.js, assets/}  provenance.json

menumotion-export.zip (owner only) = originals + approved data + video + captions
  + storyboard, scene and lab specs + tool and container versions
  + verification_report.json + approvals.json + offline page + lab
```

**Repository layout:**

```text
apps/studio        apps/publish-worker
packages/{spec-types, page, lab-runtime, ui}
services/{api, pipeline, agent}
adapters/{matplotlib, manim, threejs, blender, compositor}
kits/micro-motors   prompts/   evals/   infra/
```

---

## 13. Security and publication rules

**Archive.** Stream extraction with limits. Reject traversal, absolute paths, symlinks, nested archives, encrypted entries and unsupported types. Validate content, not extensions. Suggested starting caps, to be measured: ZIP ≤250 MB, expanded ≤1 GB, ≤200 files, CSV ≤50 MB, manuscript ≤100 pages, plus a compression-ratio limit.

**Prompt injection.** Manuscripts and instructions are data inside delimited blocks. With no tools and schema-only output, a hostile PDF cannot trigger an action, and every field is validated against catalogs. Instructions cannot change gates or policy.

**Access.** V1 has one local user and no sign-in, so the API, Studio, database and object store accept localhost connections only, and requests with an unexpected `Host` or `Origin` are refused. Workers still use job-scoped tokens. Signed URLs are scoped to exact keys with short validity. Before any hosted deployment, add sign-in, ownership checks on every private object, job and revision request, and authorization or expiring review tokens for private candidate links.

Task 2.1 implements the local boundary: Studio bootstrap and profile API share
port 8000; PostgreSQL stores the fixed user and editable reviewer setting, and
projects have an owner foreign key. Mutations require the public
`X-MenuMotion-Local-Request: 1` marker in addition to origin/host checks; it is not an
authentication token. Fetch Metadata also rejects origin-less foreign navigation.
Later approvals must snapshot the current local profile rather than accepting a
reviewer identity from the request body. The initial profile UI uses native local
assets; the larger React workspace and worker-token/signed-URL flows remain later
tasks. Exact rules and local evidence: [Local_Access_Boundary.md](subsystems/Local_Access_Boundary.md).

**Content.** Sanitize manuscript text, SVG and HTML. Publication copy uses sanitized text and trusted blocks, never generated HTML. No remote asset fetches or runtime package installation. Record licenses and consent for publication and narration.

**Publication.**
- Every artifact is classified public or private, and owner-only files never enter the public manifest. Originals stay private even when derived charts are public.
- Unpublish removes public routing and purges controlled caches. Copies already downloaded can't be recalled, and the UI should say so.

---

## 14. Build order

**Spikes first.**

| Spike | Question | Pass condition |
|---|---|---|
| **S1** | Does EEVEE run headless in Docker on the pinned Blender? | Correct GPU frames, or stay Cycles-only |
| **S2** | Real seconds per frame for the tube-and-bubbles shot | Replaces section 10 assumptions |
| **S3** | Does Docling handle equations in a real paper? | Quotes verify at a usable rate |
| **S4** | Is Three.js capture deterministic? | Two runs give matching frames |
| **S5** | Does the lab iframe policy work in Firefox and Safari? | Worker, assets and CSP pass |
| **S6** | Which provider and effort per stage? | 5–10 paper evaluation, section 10 |

**Slices.** Dates should be set after the spikes.

| Slice | Delivers | Accepted when |
|---|---|---|
| **1. Workspace and intake** | Local access boundary, projects, ZIP storage, parsing, intake checks, dashboard | Studio unreachable from other machines; malicious archives rejected |
| **2. Reviewable plan** | Evidence Pack, combined proposal, editor, history | Every claim has a verified source or an unresolved flag; a stale edit can't overwrite a newer one |
| **3. Vertical path** | Plot and Manim scenes, captions and audio, data explorer, page | Approved inputs yield a complete private candidate |
| **4. Revision and publication** | One-scene regeneration, final review, release URL, exports | Unchanged clips reused; edits void the right approvals; no partial release |
| **5. Constrained 3D** | One Blender template, canonical trajectories, Three.js capture | Render resumes after a node is killed; frame validation passes |
| **6. Example simulator** | Ported active-matter core, worker, controls | Reference cases pass; video and lab use consistent parameters; fallback works |

Publication comes before Blender so the product works end to end without a GPU, and the render contract exists from slice 3, so Blender needs no redesign.

**Failure tests:** job redelivery, expired lease, cancellation, worker termination, duplicate publication, stale candidate completion, requests from a foreign origin.

**End-to-end acceptance:** upload → submit a change to one scene → approve → recover one interrupted render → review real outputs → publish → download → start a new draft while the old release stays live.

---

## 15. Differences from the requirements document

| Requirements say | This design | Status |
|---|---|---|
| Blender deferred; lab is a later phase | Both in V1, sequenced last | Decided (D1) |
| Video 60–180 s | Kept; pilot is 180 s | Decided (D7) |
| Scene approval after render | Kept, inside one final review screen | Aligned |
| Author approval before publication | Kept; the requested four-step flow did not list it | Aligned |
| Model code as input | Stored, not executed in V1 | Decided (D6) |
| Scripts generated from templates | LLM fills parameters only; no generated scripts in V1 | Stricter |
| Narration generated | Voiceover can be supplied and drives timing | Follows request |
| Author accepts intake | Automatic when nothing blocks planning; the author resolves only listed issues | Follows request; confirm |

## 16. Open decisions

Decided by the owner on 2026-11-11 (details in the implementation plan's decision table):

1. **Pilot video length:** 180 seconds (D7).
2. **TTS:** none in V1; supplied voiceover or a silent video (D9).
3. **First domain:** micro/nano-motors (D4).
4. **Confidentiality:** cloud LLMs only under no-training, no-retention terms; no region restriction (D3).
5. **Domains:** one site, with the lab on a subdomain (D10; see §9).
6. **Cost:** pay per use with visible billing instead of a fixed cap; the author sees what has been billed so far, in money, with no estimates and no safety limit, and more revisions cost more (D8, revised 2026-11-12; Task 5.6). Turnaround is measured before setting a target.
7. **Author sign-in:** none in V1, which runs locally for one user (D5).

---

## Sources

Rates and platform behavior checked 2026-11-08; verify before committing budget.

- [gVisor GPU support](https://gvisor.dev/docs/user_guide/gpu)
- [Blender headless EEVEE discussion](https://devtalk.blender.org/t/blender-2-8-unable-to-open-a-display-by-the-rendering-on-the-background-eevee/1436) (older thread; current status is spike S1)
- [RunPod pricing](https://www.runpod.io/gpu-cloud/pricing)
- [Cloudflare rates](https://www.cloudflare.com/en-in/rates/)
- [Mozilla bug on workers in sandboxed iframes](https://bugzilla.mozilla.org/show_bug.cgi?id=1260388), [WebKit bug 170075](https://bugs.webkit.org/show_bug.cgi?id=170075)
- [Three.js GLTFLoader](https://threejs.org/docs/pages/GLTFLoader.html)
- [Celery task delivery](https://docs.celeryq.dev/en/stable/userguide/tasks.html)
