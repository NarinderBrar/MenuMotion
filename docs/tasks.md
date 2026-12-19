# MenuMotion V1 — Task Catalog and Explanations

This document provides a comprehensive guide for all 65 tasks across Phases 0 through 8 from [Implementation_Plan.md](./Implementation_Plan.md). Each entry includes both its **technical implementation scope** and a **plain-English explanation linked to the user workflow**.

---

## User Workflow Overview

```mermaid
flowchart LR
  U[1. Upload ZIP/PDF] --> I[2. Intake & Checks]
  I --> P[3. Plan & Storyboard]
  P --> R[4. Review & Revisions]
  R --> A[5. Approve & Render]
  A --> F[6. Final Review]
  F --> PUB[7. Publish & Export]
```

1. **Upload:** Researcher uploads paper (PDF), experimental datasets (CSV), and optional voiceover.
2. **Intake & Checks:** System verifies completeness, extractable text, and column units.
3. **Plan & Storyboard:** AI extracts verifiable claims into an Evidence Pack and drafts scene-by-scene video and lab blueprints.
4. **Review & Revisions:** Researcher reorders scenes, edits text (at $0 cost), or requests AI refinements with before-and-after diffs.
5. **Approve & Render:** Researcher freezes the plan; background workers render charts, Manim animations, and 3D Blender shots.
6. **Final Review:** Researcher watches the final cut, tests the interactive simulator, and approves each scene individually.
7. **Publish & Export:** System deploys the research video and interactive lab to a permanent public link and generates an offline reproducibility bundle.

---

## Phase 0 — Foundations

### 0.1 Project housekeeping
- **Effort:** S · **Prerequisites:** None
- **What it is & User Workflow Link:** *Foundation cleanup.* Sets up a clean project workspace and restores historical reference code and sample outputs. For the user, this guarantees that baseline assets, sample simulation data, and setup guides are ready so developers can build and run the Studio on any machine without missing dependencies.
- **Technical Scope:** Initializes git repository hygiene with `.gitignore` rules for renders, bytecode, and secrets. Restores historical assets (lab HTML, article, and reference screenshots) to `example/`. Reconciles stale relative paths across architecture and test documents, and adds a root onboarding README.
- **Done when:** A fresh clone builds cleanly and contains all documentation, fixtures, and reference assets with zero broken relative links.

### 0.2 Decision round
- **Effort:** S · **Prerequisites:** None
- **What it is & User Workflow Link:** *Product boundary lock.* Aligns core leadership decisions (D1–D10) on scope, single-user auth, and feature boundaries. For the user, this prevents mid-project surprises by guaranteeing clear rules: single-user local privacy, bounded video durations (60–180s), and strict author-only publication sign-offs.
- **Technical Scope:** Reviews decisions D1–D10 with project stakeholders. Formally records binding outcomes in `Review_and_Decisions.md` regarding Blender inclusion, interactive lab scope, single-user auth, and confidentiality. Updates downstream implementation phases if optional slices are deferred.
- **Done when:** Decision D1 is settled and all other items (D2–D10) have explicit recorded answers or accepted defaults.

### 0.3 Monorepo scaffold
- **Effort:** S · **Prerequisites:** 0.1
- **What it is & User Workflow Link:** *Codebase skeleton.* Organizes all frontend, backend, worker, and adapter packages into a single unified repository. For the user, this ensures that the web interface, rendering engines, and data processors always stay synchronized and share the exact same definitions.
- **Technical Scope:** Creates monorepo directory layout (`apps/`, `packages/`, `services/`, `adapters/`, `kits/`, `prompts/`, `evals/`, `infra/`). Configures pnpm and uv package workspaces with committed lockfiles and pinned toolchains (Node 24, Python 3.12). Integrates unified linting, formatting, type-checking, and dev startup scripts.
- **Done when:** A single CLI command executes linting, type-checking, and test passes cleanly across the entire empty skeleton.

### 0.4 Local development stack
- **Effort:** M · **Prerequisites:** 0.3
- **What it is & User Workflow Link:** *Local runtime engine.* Runs the local database, file storage, and render workers inside isolated containers. For the user, this means the entire Studio runs locally on their machine without requiring cloud accounts, keeping unpublished manuscripts 100% private.
- **Technical Scope:** Builds Docker Compose configuration running PostgreSQL, S3-compatible object storage (MinIO), FastAPI, and pipeline workers. Builds pinned CPU container images with ffmpeg, Manim, Matplotlib, and Chromium. Configures gVisor as a secure Docker runtime for untrusted code execution. Adds database migration and reset scripts.
- **Done when:** A clean machine boots the full stack with one command, and untrusted test containers execute safely under gVisor.

### 0.5 Shared contracts
- **Effort:** M · **Prerequisites:** 0.3
- **What it is & User Workflow Link:** *Universal data blueprint.* Defines the exact structure of video storyboards, interactive labs, and research briefs. For the user, this ensures that edits made in the web UI never get corrupted or misunderstood by the backend rendering engines.
- **Technical Scope:** Implements authoritative Pydantic models for `ResearchBrief`, `EvidencePack`, `SceneSpec`, `StoryboardSpec`, `LabSpec`, and `ProjectSpec`. Generates synchronized JSON Schemas and TypeScript types into `packages/spec-types`. Provides cross-language canonical JSON serialization and SHA-256 content-hash helpers.
- **Done when:** CI detects and blocks generated type drift, and Python and TypeScript produce identical hashes for shared test vectors.

### 0.6 Continuous integration
- **Effort:** S · **Prerequisites:** 0.3
- **What it is & User Workflow Link:** *Automated safety guard.* Runs automated tests on every code update. For the user, this guarantees that newly added features or bug fixes never break the file upload, rendering, or storyboard editing workflows.
- **Technical Scope:** Configures automated GitHub Actions workflows running linting, formatting, and type checks on every push. Runs integration tests against disposable PostgreSQL and object storage services. Integrates automated secret scanning and vulnerability checks for external dependencies and container images.
- **Done when:** Any failing test, type regression, or committed credential blocks PR merging.

### 0.7 External accounts
- **Effort:** S · **Prerequisites:** 0.2
- **What it is & User Workflow Link:** *Cloud service credentials.* Sets up cloud accounts with hard spending limits. For the user, this protects against surprise credit card bills when the system calls AI language models or cloud GPUs for 3D rendering.
- **Technical Scope:** Provisions external cloud accounts with hard spending caps: LLM provider keys, Cloudflare R2 storage buckets for private assets and public releases, and cloud GPU accounts. Documents secret storage and credential rotation protocols.
- **Done when:** All staging services authenticate successfully to cloud providers using least-privilege credentials and billing alerts.

---

## Phase 1 — Test Fixture and Spikes

### 1.1 Correct the golden package
- **Effort:** S · **Prerequisites:** 0.1
- **What it is & User Workflow Link:** *Unbiased test manuscript.* Prepares a realistic test package of a research paper, data tables, and schematics stripped of pre-baked answers. For the user, this ensures that the AI is rigorously tested on realistic, messy research papers rather than cheating on pre-prepared scripts.
- **Technical Scope:** Removes answer-bearing artifacts (`storyboard.json`, `voiceover_script.*`, `manifest.json`, `manuscript.md`) from the fixture ZIP. Enforces strict input validation rules ensuring only valid unparsed V1 input files are present. Adds schematic diagrams for the motor and control loop, and structures `instructions.md`.
- **Done when:** `verify.py` passes and the upload ZIP contains no answer-bearing artifacts or unsupported file types.

### 1.2 Complete the answer key
- **Effort:** M · **Prerequisites:** 1.1, D2
- **What it is & User Workflow Link:** *Ground-truth grading rubric.* A domain scientist writes down the exact claims, citations, and data columns that the system should extract. For the user, this acts as the quality benchmark that guarantees the AI will correctly identify key scientific findings without inventing false claims.
- **Technical Scope:** Expands `truth/claims.json` to ~25 granular claims with page citations, verbatim quotes, classifications, and expected labels. Catalogs forbidden/unsupported claims and drafts `expected_intake.json` covering expected columns, units, and ranges. Generates `expected_storyboard.json` specifying permissible templates and sources.
- **Done when:** The domain expert signs off on the ground truth key, and quotes automatically match manuscript text.

### 1.3 Build the variants
- **Effort:** M · **Prerequisites:** 1.1
- **What it is & User Workflow Link:** *Adversarial edge-case generator.* Automatically creates 13 challenging test packages (e.g. zip bombs, corrupt CSVs, scanned PDFs, prompt injections). For the user, this ensures that if you upload a corrupt spreadsheet or ambiguous PDF, the system gives a helpful warning instead of crashing.
- **Technical Scope:** Develops `src/mutate.py` to deterministically derive adversarial test fixtures T1–T13 from the golden package. Generates security attack archives alongside dirty CSVs, conflicting claims, prompt injections, and missing instructions. Writes paired expected-result JSON assertions for each variant package.
- **Done when:** A single script reproduces all 13 test variants deterministically, with each differing only by its declared delta.

### 1.4 Build the scorer
- **Effort:** M · **Prerequisites:** 1.2, 0.5
- **What it is & User Workflow Link:** *Automated exam grader.* Automatically tests and scores pipeline accuracy against the answer key. For the user, this guarantees that every update to the AI prompt or extraction logic is scientifically measured to prevent hallucinations.
- **Technical Scope:** Constructs an automated evaluation engine to benchmark pipeline outputs against the answer key. Measures claim extraction recall, exact quote accuracy, and evidence label validity while flagging forbidden claim leakage. Verifies that generated storyboard values and templates conform strictly to ground truth specifications.
- **Done when:** Hand-crafted valid outputs achieve 100% scores, and intentionally faulty test outputs are caught.

### 1.5 Record the voiceover
- **Effort:** S · **Prerequisites:** 1.1
- **What it is & User Workflow Link:** *Benchmark voice track.* Records a ~125-second audio narration for the test paper. For the user, this ensures that when you supply your own spoken narration, the video scenes will automatically align their durations to your speech rhythm.
- **Technical Scope:** Finalizes a standard ~125-second narration voiceover script derived from verified research paper claims. Secures professional voice talent with written consent or licenses an appropriate voice asset. Packages the resulting master audio WAV and word-aligned transcript into test fixture package T10.
- **Done when:** Fixture T10 contains master audio whose automated transcript matches the signed voiceover script.

### 1.6 Real-paper corpus
- **Effort:** S · **Prerequisites:** D3
- **What it is & User Workflow Link:** *Multi-disciplinary testing library.* Gathers 5–10 real published scientific papers across biology, physics, and chemistry. For the user, this proves that the system handles a wide variety of journal layouts, font sizes, complex equations, and multi-column formats.
- **Technical Scope:** Curates a diverse evaluation corpus of 5–10 real published scientific manuscripts across target disciplines. Catalogs copyright licenses, figures, equations, and tables for each document while keeping proprietary material out of public git tracking. Assigns a designated domain reviewer to oversee evaluation scoring.
- **Done when:** The corpus contains diverse layout typologies and every paper has documented usage rights.

### 1.7 Spike S3: PDF parsing
- **Effort:** S · **Prerequisites:** 1.6
- **What it is & User Workflow Link:** *Equation and text extraction test.* Tests Docling parser on real papers to see how well it reads equations and extracts figures. For the user, this guarantees that complex mathematical symbols and formulas in your paper won't get garbled when converted into video slides.
- **Technical Scope:** Evaluates Docling on both the synthetic fixture and the real-paper corpus to assess extraction fidelity. Benchmarks the extraction accuracy of page anchors, mathematical equations, data tables, and cropped figures. Measures how reliably exact claim strings match parsed text and designs a fallback mechanism for complex formulas.
- **Done when:** Exact quote matching accuracy is proven viable, or the ingestion parser architecture is appropriately revised.

### 1.8 Spike S5: lab iframe policy
- **Effort:** S · **Prerequisites:** 0.3
- **What it is & User Workflow Link:** *Cross-browser interactive lab security.* Tests that interactive browser simulations run smoothly and securely in Chrome, Firefox, and Safari. For the user, this ensures that readers who visit your published research page can play with interactive sliders without browser security warnings.
- **Technical Scope:** Audits interactive lab embeds running inside sandboxed iframes across Chrome, Firefox, and Safari. Verifies that Web Workers and bundled scripts execute securely when hosted on isolated subdomains. Confirms strict Content Security Policy (CSP) headers that isolate user simulation code from parent window credentials.
- **Done when:** Worker execution, asset bundling, and CSP isolation pass across all target browsers without console errors.

### 1.9 Spike S4: Three.js capture
- **Effort:** S · **Prerequisites:** 0.4
- **What it is & User Workflow Link:** *Browser 3D video recorder.* Tests whether 3D web animations can be recorded frame-by-frame without stutter or visual glitching. For the user, this allows interactive 3D simulations to be converted into video cuts with guaranteed smooth playback.
- **Technical Scope:** Implements a deterministic Three.js visualization scene controlled via a programmatic `window.__seek(t)` timeline hook. Captures canvas frames in headless Chromium across repeated runs to verify bit-level frame determinism. Benchmarks CPU versus GPU render throughput and evaluates chapter thumbnail generation speeds.
- **Done when:** Consecutive render runs match within tight visual tolerances, verifying headless canvas reproducibility.

### 1.10 Spikes S1 and S2: Blender
- **Effort:** M · **Prerequisites:** 0.4, D4
- **What it is & User Workflow Link:** *3D rendering speed and cost benchmark.* Tests Blender rendering inside cloud containers and measures exact seconds per frame. For the user, this ensures that the system provides accurate render time and cost estimates before launching expensive 3D video jobs.
- **Technical Scope:** Sets up official pinned Blender binaries in a GPU-accelerated container and tests headless EEVEE rendering (S1). Builds a test tube-and-bubble simulation scene to benchmark rendering latency across local and cloud GPUs (S2). Measures seconds per frame across draft, preview, and final quality tiers to validate pipeline cost models.
- **Done when:** Measured frame render timings replace preliminary planning estimates, and engine compatibility is documented.

### 1.11 Rebaseline
- **Effort:** S · **Prerequisites:** 1.7, 1.8, 1.9, 1.10
- **What it is & User Workflow Link:** *Realistic project calibration.* Adjusts timelines, cost models, and engineering tasks based on actual benchmark results. For the user, this turns rough planning guesses into reliable delivery schedules and predictable budgets.
- **Technical Scope:** Synthesizes findings from spikes S1–S5 to adjust architectural designs, performance models, and budget estimates. Re-evaluates engineering task estimates, resource allocations, and critical path milestones based on empirical data. Establishes finalized phase completion deadlines in consultation with project leadership.
- **Done when:** The team signs off on revised milestone dates, updated cost budgets, and final pilot scope.

---

## Phase 2 — Workspace and Intake (Slice 1)

### 2.1 Local user and access boundary
- **Effort:** S · **Prerequisites:** 0.4
- **What it is & User Workflow Link:** *Air-gapped privacy protection.* Locks down the Studio web application so it only communicates with your local computer. For the user, this guarantees that unpublished manuscripts, proprietary datasets, and draft videos can never be accessed over the network by external parties.
- **Technical Scope:** Configures a single default local user while retaining explicit `owner_id` relationships in data models for future multi-tenant auth. Binds all HTTP endpoints, database listeners, and object stores strictly to `localhost` (127.0.0.1). Rejects incoming HTTP requests carrying unauthorized or foreign `Host` or `Origin` headers.
- **Done when:** Studio endpoints refuse remote network connections and block cross-origin requests from external web pages.

### 2.2 Core data model
- **Effort:** M · **Prerequisites:** 0.5, D3
- **What it is & User Workflow Link:** *Project history and state tracking.* Establishes database tables for tracking projects, uploads, video revisions, and render jobs. For the user, this ensures that your project progress is never lost—you can pause, return later, and see a complete history of every change.
- **Technical Scope:** Constructs Alembic database migrations establishing foundational tables for projects, assets, jobs, and revisions. Enforces strict state-machine transition invariants for intake, storyboard planning, production, and release stages. Creates content-addressed artifact tables with metadata distinguishing private workspace files from public release assets.
- **Done when:** Invalid project state transitions fail with database integrity errors, and project deletion wipes private objects.

### 2.3 Job system
- **Effort:** L · **Prerequisites:** 2.2
- **What it is & User Workflow Link:** *Background task engine.* Manages background tasks (unpacking, analyzing data, rendering video frames). For the user, this keeps the web interface snappy—file uploads and rendering happen smoothly in the background without freezing your browser.
- **Technical Scope:** Builds a persistent transactional job queue using PostgreSQL `FOR UPDATE SKIP LOCKED` for lease-based task dispatching. Implements worker heartbeats, automated zombie lease recovery, retry limits, and dead-letter queues. Protects worker actions with lease fencing tokens, short-lived API credentials, and process-group cancellation handlers.
- **Done when:** Redelivery, expired-lease recovery, cancellation signals, and stale-worker fence checks pass unit tests.

### 2.4 Upload
- **Effort:** M · **Prerequisites:** 2.1, 2.2
- **What it is & User Workflow Link:** *Resumable file drag-and-drop.* The initial screen where you drop in your research ZIP archive or individual PDF, CSV, and audio files. For the user, it provides clear progress bars, verifies file health, and allows you to resume without re-uploading if your connection drops.
- **Technical Scope:** Implements presigned upload URL endpoints supporting both comprehensive project ZIP archives and individual asset files. Verifies uploaded byte counts and SHA-256 checksums at an ingestion completion endpoint to prevent partial writes. Builds an upload UI with progress indicators, retry mechanisms, and idempotency key enforcement.
- **Done when:** Network drops during large file uploads can be resumed cleanly without duplicating backend project records.

### 2.5 Safe ingest
- **Effort:** L · **Prerequisites:** 2.3, 2.4, D6
- **What it is & User Workflow Link:** *Malware scan and secure unpacking.* Unpacks uploaded archives inside a locked-down virtual container with no network access. For the user, this ensures that corrupted archives or accidental security threats are safely quarantined before touching your system.
- **Technical Scope:** Spins up a sandboxed ingestion worker under gVisor stripped of network access, host file mounts, and external credentials. Performs streaming archive unpacking with strict quotas on uncompressed file count, total volume, and nesting depth. Validates file MIME types by magic bytes, runs malware scans, hashes inputs, and saves uploaded code without execution.
- **Done when:** Adversarial archives (T1) and hidden executable payloads (T9) are safely quarantined and rejected.

### 2.6 Parsing and profiling
- **Effort:** M · **Prerequisites:** 2.5, 1.7
- **What it is & User Workflow Link:** *Automated paper and data reader.* Reads the text from your PDF, inspects columns and units in your spreadsheets, and transcribes your audio. For the user, this extracts all the raw materials needed for video scenes and data charts without you having to retype anything.
- **Technical Scope:** Runs Docling parsing jobs cached by content hash to extract manuscript sections, layout anchors, and figure crops. Uses DuckDB to profile CSV datasets, infer schemas, detect statistical ranges, and parse column units. Employs faster-whisper to generate word-level timestamped transcripts, indexing extracted text into PostgreSQL.
- **Done when:** Scanned PDFs (T2), missing units (T3), and malformed CSVs (T4) produce exact diagnostic reports.

### 2.7 Intake checks and exceptions
- **Effort:** M · **Prerequisites:** 2.6
- **What it is & User Workflow Link:** *Intake correction assistant.* The screen that flags any missing information (e.g. unlabelled data columns, missing units, or unclear files). For the user, if your upload is clean, you bypass this instantly; if something is missing, you get an easy checklist to resolve only those specific items.
- **Technical Scope:** Provides an intake API that uses LLM triage to resolve ambiguous file classifications against author instructions. Pauses automated pipeline progression when critical data types, column units, or file roles are missing or conflicting. Delivers an interactive exception resolution UI where users resolve unmapped fields before freezing inputs.
- **Done when:** Golden package T0 advances to planning automatically, while corrupted fixtures (T3, T13) prompt for user correction.

### 2.8 Dashboard and live updates
- **Effort:** M · **Prerequisites:** 2.3, 2.4
- **What it is & User Workflow Link:** *Real-time project hub.* The main dashboard displaying all your research projects with real-time progress indicators. For the user, as the background engine processes your files, the dashboard updates dynamically via live streams without requiring manual browser refreshes.
- **Technical Scope:** Builds the Studio project dashboard displaying project cards, stage indicators, and resume actions. Implements a Server-Sent Events (SSE) stream delivering real-time pipeline status updates with `Last-Event-ID` message replay. Provides polling fallbacks to ensure client resilience during temporary network disconnects.
- **Done when:** A disconnected dashboard client reconnects and resumes live event processing without dropping updates.

---

## Phase 3 — Reviewable Plan (Slice 2)

### 3.1 LLM gateway
- **Effort:** M · **Prerequisites:** 2.2, D8
- **What it is & User Workflow Link:** *Cost-capped AI controller.* Handles all AI communication through a secure, budget-monitored gateway. For the user, this guarantees that AI reasoning is structured and cost-controlled, ensuring the project never exceeds its spending budget (e.g. capped at $3.00).
- **Technical Scope:** Implements an abstraction gateway for LLM interactions with stage-specific model parameters and temperature controls. Enforces structured JSON output parsing against Pydantic schemas without relying on function calling tools. Manages token usage limits, cost calculation, transactional budget reservation, prompt versioning, and call logging.
- **Done when:** Simulated provider refusals display clean user messages, and concurrent requests cannot exceed project budgets.

### 3.2 Evidence Pack
- **Effort:** M · **Prerequisites:** 3.1, 2.7, 1.4
- **What it is & User Workflow Link:** *Verified claim citation bank.* Extracts core research claims and pairs every single claim with an exact verbatim quote and page citation from your PDF. For the user, this ensures complete scientific integrity—every assertion made in the video can be traced directly back to its source text.
- **Technical Scope:** Constructs an immutable Evidence Pack binding manuscript claims to exact page images and verbatim text quotes. Programmatically validates every extracted quote against Docling text output on the cited page to prevent model hallucinations. Flags unverified or low-confidence claims as unresolved and compiles a structured `ResearchBrief`.
- **Done when:** Fixture T0 achieves ≥90% claim recall with ≥95% quote accuracy across three runs, with unverified claims flagged.

### 3.3 Combined planner
- **Effort:** L · **Prerequisites:** 3.2, D7
- **What it is & User Workflow Link:** *AI storyboard architect.* Follows your author instructions to draft the complete multi-media plan: video scenes, interactive lab chapters, and research summary page. For the user, this creates your initial draft video outline and interactive simulator blueprint in one cohesive step.
- **Technical Scope:** Generates a synchronized video storyboard, interactive lab specification, and web page plan from author instructions. Validates proposed visual templates, data sources, and claims against strict evidence rules (e.g. experimental data only in charts). Ensures scientific fidelity by enforcing that raw data files do not fabricate unverified simulation models.
- **Done when:** T0 produces 100% compliant scene mappings with zero forbidden claims, and variants T6, T7, and T8 are handled.

### 3.4 Revisions and concurrency
- **Effort:** M · **Prerequisites:** 2.2
- **What it is & User Workflow Link:** *Autosaving undo/redo tree.* Tracks every modification to your storyboard across an immutable history tree. For the user, this means your edits are automatically saved as you type, and you can freely compare past revisions or roll back unwanted changes at any time.
- **Technical Scope:** Builds an immutable versioning tree for project storyboard revisions with parent-pointer lineage tracking. Supports client autosave with optimistic concurrency control, returning HTTP `409 Conflict` and diffs on colliding updates. Provides revision rollback and branch comparison utilities to safeguard author changes.
- **Done when:** Stale concurrent edits are rejected with clear visual diffs rather than silently overwriting work.

### 3.5 Storyboard workspace
- **Effort:** L · **Prerequisites:** 3.3, 3.4
- **What it is & User Workflow Link:** *The visual storyboard studio.* The primary interactive screen where you view and organize your video scenes, lab chapters, and web layout. For the user, you can drag and drop to reorder scenes, edit narration text, adjust visual sliders, and inspect source citations with zero AI token cost.
- **Technical Scope:** Builds a rich web interface featuring a scene sequence rail with drag-and-drop reordering, deletion, and insertion. Incorporates a scene inspector showing evidence labels, backing citations, template settings, and parameter inputs. Provides synchronized tabs for Video, Lab, and Page views with clear separation between saving edits and approving production.
- **Done when:** An author can edit scene order, text, and visual parameters completely without triggering LLM calls.

### 3.6 Submit changes
- **Effort:** M · **Prerequisites:** 3.5
- **What it is & User Workflow Link:** *Targeted AI revision with visual diffs.* Allows you to type written change requests (e.g. *"Emphasize the velocity spike in scene 2"*) alongside your manual edits. For the user, the AI only modifies the specific scene you requested, showing a side-by-side diff so you can accept or reject the proposal.
- **Technical Scope:** Allows authors to combine manual direct edits with natural language instructions in a single revision submission. Scopes AI-assisted modifications strictly to targeted scenes while preserving untouched storyboard elements. Renders before-and-after visual diffs allowing authors to selectively accept or reject individual AI proposals.
- **Done when:** Submitting targeted instructions alters only the specified scenes, leaving non-targeted scenes untouched.

### 3.7 T5 number conflict
- **Effort:** S · **Prerequisites:** 3.2
- **What it is & User Workflow Link:** *Discrepancy alarm.* Checks if numbers written in your paper narrative disagree with the actual numbers in your uploaded data tables. For the user, this catches embarrassing data discrepancies before video production, preventing peer-review scrutiny.
- **Technical Scope:** Compares numeric assertions in manuscript narrative claims against corresponding calculated values in uploaded CSVs. Raises blocking critical warnings in the UI when paper text conflicts with underlying data tables. Disables the production approval gate until the author resolves or acknowledges the numeric discrepancy.
- **Done when:** Variant T5 triggers an immediate critical conflict warning during planning and prevents premature production.

### 3.8 Spike S6: provider and effort
- **Effort:** M · **Prerequisites:** 3.3, 1.6
- **What it is & User Workflow Link:** *Model quality benchmark.* Tests Claude, GPT, and Gemini on real scientific papers to see which model makes fewer mistakes. For the user, this guarantees that the underlying AI is selected based on measured scientific accuracy rather than vendor hype.
- **Technical Scope:** Runs the real-paper corpus and fixture packages through candidate frontier LLM providers (Claude, GPT, Gemini). Scores models on quote fidelity, hallucination resistance, template validity, response latency, and inference cost. Benchmarks human reviewer evaluations across the papers to establish the final production model routing matrix.
- **Done when:** Production LLM routing and reasoning effort tiers are finalized based on empirical benchmark results.

### 3.9 Lab storyboard
- **Effort:** M · **Prerequisites:** 3.3, 3.6
- **What it is & User Workflow Link:** *Interactive lab chapter designer.* The editor for structuring the interactive simulation that readers will use on your published page. For the user, you can set up interactive chapters, define slider ranges (e.g. temperature, motor speed), and link charts to show experimental results.
- **Technical Scope:** Delivers a dedicated lab planning editor for authoring interactive simulator chapters, presets, and control parameters. Configures chapter viewer objectives, visible sliders, chart bindings, and associated takeaway statements. Explicitly marks unsupported simulation requests as unavailable and suggests supported alternative visualizations.
- **Done when:** Authors can customize interactive lab chapters, and variant T12 correctly flags unsupported simulator models.

### 3.10 Outputs chosen by the instructions
- **Effort:** M · **Prerequisites:** 2.7, 3.3, 4.9
- **What it is & User Workflow Link:** *Make only what was asked for.* The author's instructions decide the outputs: a video, a lab and/or a research page (the page is ticked by default and optional). Missing instructions are typed on the check screen instead of re-uploading. Without a recorded voiceover the video is silent with on-screen text.
- **Technical Scope:** Typed outputs, video length and instructions on the intake (frozen like an uploaded file), Start round 1 only on the author's click, silent-video planning, a placeholder research page, and every later step (planner, workspace, Approve, production, downloads) limited to the requested outputs.
- **Done when:** Each variant (video-only, silent video, lab-only, video + lab, each with or without the page) reaches Approve with exactly its requested outputs.

### 3.11 Three review rounds
- **Effort:** L · **Prerequisites:** 3.10, 4.5, 3.9
- **What it is & User Workflow Link:** *Cheap changes first.* Round 1 is a written storyboard, round 2 a rough sketch per scene with narration timing, round 3 a low-quality animation preview. Each round is quicker to change than the next; the author approves each scene in round 3.
- **Technical Scope:** Round states and UI with video and lab side by side, per-scene Approve/Unapprove bound to content hashes, and re-rendering only what changed.
- **Done when:** A project passes all three rounds, an early change re-renders only the affected later items, and the final render matches the approved timing.

### 3.12 Visual style per figure
- **Effort:** M · **Prerequisites:** 3.10, 3.3, 3.2
- **What it is & User Workflow Link:** *The right tool for each figure.* The agent looks at each figure and the author's instructions and suggests 3D, chart, 2D diagram or a mix; the author's words win. Scenes whose 3D tool is not built yet show a labelled concept sketch (done 2026-11-12) until Blender or Three.js exists.
- **Technical Scope:** A typed style per figure from the agent route, the planner bound to the confirmed style, mixed figures as two consecutive scenes, a Manim stage-by-stage template, and a style switch in round 1.
- **Done when:** On the microbots paper Figure 1 is 3D, Figure 2 a chart, Figure 3 a stage diagram and Figures 4–5 an animation followed by a chart, and the author can switch any of them.

### 3.13 AI reading of uploaded data
- **Effort:** M · **Prerequisites:** 2.6, 2.7, 3.1 · **Status:** done (local, 2026-11-13)
- **What it is & User Workflow Link:** *Any data, no form-filling.* Authors may upload any table. An agent reads each file once and decides what it holds (recorded data, model output, or both, split by a column that marks row kinds), fills missing units, and explains each decision in plain words. The author only answers what the agent is unsure about.
- **Technical Scope:** Distinct text values in the CSV profile; one agent call per upload; every proposal checked against the parsed file before use; decisions shown as changeable assumptions; an optional row filter on the shared dataset contract so a split file becomes one labelled dataset per row kind, with results and checks reading only the matching rows.
- **Done when:** The microbots folder, uploaded unchanged, reaches Start round 1 with no questions and its charts plot only the measured points.

---

## Phase 4 — Vertical Path (Slice 3)

### 4.1 Adapter SDK
- **Effort:** M · **Prerequisites:** 2.3, 0.5
- **What it is & User Workflow Link:** *Rendering plug-in framework.* The standardized engine interface that runs graphic generators (Matplotlib, Manim, Three.js, Blender). For the user, this guarantees that if a video clip has already been rendered, it is instantly reused without wasting time or compute.
- **Technical Scope:** Implements the core `Adapter` interface providing standard hooks for spec validation, rendering, and asset caching. Computes deterministic cache keys from template code, parameter payloads, quality tiers, and source data hashes. Executes render jobs inside isolated CPU containers with resource limits, execution timeouts, and read-only inputs.
- **Done when:** A reference adapter renders through the real queue, and a second identical request returns cached outputs.

### 4.2 Canonical results
- **Effort:** S · **Prerequisites:** 4.1
- **What it is & User Workflow Link:** *Single source of mathematical truth.* Stores numerical simulation calculations in a shared, standardized format. For the user, this guarantees that the video animation and the interactive browser lab show identical scientific data curves without discrepancies.
- **Technical Scope:** Defines standard Parquet and NPZ data formats capturing numerical simulation runs, parameter values, and random seeds. Ingests cleaned CSV datasets and generates content-addressed canonical result objects in shared storage. Exposes uniform `results_ref` identifiers ensuring video renderers and interactive labs consume identical data.
- **Done when:** Video rendering adapters and interactive lab components consume identical data arrays via content hash.

### 4.3 Matplotlib adapter
- **Effort:** M · **Prerequisites:** 4.2
- **What it is & User Workflow Link:** *Animated scientific chart generator.* Automatically generates animated 2D data plots (like line graphs revealing over time or scatter plot curves). For the user, this turns static spreadsheet numbers into dynamic, broadcast-quality video charts.
- **Technical Scope:** Implements video renderers for scientific data plots including `line_reveal` and `scatter_fit` animated templates. Supports multi-tier rendering across still contact frames, draft previews, and full-resolution video plates. Validates rendered curves deterministically against source CSV rows to guarantee plotting fidelity.
- **Done when:** Fixture T11 renders accurate chart plates, and intentional data row tampering trips validation alarms.

### 4.4 Manim adapter
- **Effort:** M · **Prerequisites:** 4.1
- **What it is & User Workflow Link:** *Mathematical equation and flowchart animator.* Uses the Manim animation library to animate title cards, process flowcharts, and mathematical formulas. For the user, this provides elegant 3Blue1Brown-style vector animations that visually walk viewers through complex equations.
- **Technical Scope:** Builds animated mathematical and diagram templates for `title_card`, `flow_chain`, `figure_callout`, and `equation_build`. Implements automated layout validation to detect text overflow, label clipping, and illegible equation sizing. Renders smooth vector animations conforming to project style sheets and timing specifications.
- **Done when:** All four Manim templates render cleanly from fixture specs at draft and final production quality.

### 4.5 Previews
- **Effort:** M · **Prerequisites:** 4.3, 4.4
- **What it is & User Workflow Link:** *Fast snapshot viewer.* Renders quick, cheap still images for every scene in your storyboard as you edit. For the user, when you tweak a parameter or change a label, you see an updated preview frame in seconds without waiting for a full video render.
- **Technical Scope:** Generates still preview frames at template-defined timestamps and produces quick animatics matching narration timing. Debounces parameter change events in the UI, re-rendering only the specific still frames affected by the edit. Automatically watermarks preview stills with the scene’s scientific evidence label and citation badge.
- **Done when:** Every storyboard scene displays a labelled preview frame, updating incrementally after parameter changes.

### 4.6 Compositor, audio, and captions
- **Effort:** M · **Prerequisites:** 4.5, D9
- **What it is & User Workflow Link:** *Video, sound, and subtitle assembler.* Uses ffmpeg to stitch video plates, narration audio, timed subtitles, and non-removable evidence badges into a cohesive MP4 video. For the user, this turns separate audio and graphic files into a polished video ready for review.
- **Technical Scope:** Uses ffmpeg to composite graphic plates, animations, video overlays, and evidence badges into MP4 video with `faststart`. Normalizes voiceover audio tracks, aligns scene durations to speech segments, and generates timed subtitles. Flags scenes where manual narration edits no longer match the recorded voiceover audio.
- **Done when:** Variant T10 composites successfully into a synchronized MP4 where every frame carries its evidence watermark.

### 4.7 Lab shell and data explorer
- **Effort:** L · **Prerequisites:** 4.2, 1.8, 1.9
- **What it is & User Workflow Link:** *The interactive browser simulator.* The web runtime that displays interactive sliders, real-time charts, and permanent evidence banners. For the user, you can click through interactive chapters directly within the Studio to test how your readers will interact with your simulation.
- **Technical Scope:** Develops `packages/lab-runtime` providing UI controls, canvas viewports, and permanent non-removable evidence banners. Implements the `data_explorer` template driven by `LabSpec` and executing within an isolated cross-domain iframe. Generates interactive live previews and thumbnail images for each lab chapter in the Studio workspace.
- **Done when:** The interactive explorer operates from `LabSpec`, and the evidence banner cannot be hidden via user specs.

### 4.8 Research page
- **Effort:** M · **Prerequisites:** 4.7
- **What it is & User Workflow Link:** *Public research article preview.* Displays the full scientific web page layout incorporating the video player, interactive lab embed, paper abstract, and citations. For the user, this lets you preview the exact public web page that will be published to the world.
- **Technical Scope:** Constructs reusable web publishing components in `packages/page` that mirror the Studio preview layout exactly. Renders static HTML and CSS from `PageSpec` while sanitizing manuscript text to neutralize injected markup. Integrates research citations, data licensing metadata, laboratory embeds, and download links.
- **Done when:** Published static pages visually match Studio previews, and adversarial script tags are fully sanitized.

### 4.9 Approve and generate
- **Effort:** M · **Prerequisites:** 4.6, 4.7, 4.8
- **What it is & User Workflow Link:** *Production render trigger.* The step where you click "Approve" to kick off full-resolution video rendering. For the user, it displays an exact cost and time estimate, freezes your storyboard revision, and renders only the scenes that have changed.
- **Technical Scope:** Freezes the storyboard revision into an immutable production snapshot, calculating cost estimates and budget reserves. Dispatches a directed acyclic graph of rendering tasks across the CPU queue, processing only changed scenes. Assembles rendered assets into a complete candidate release package identified by a cryptographic digest.
- **Done when:** Golden package T0 produces a validated 3-scene private candidate video and web page on CPU alone.

### 4.10 Tailwind CSS styling
- **Effort:** M · **Prerequisites:** 3.5, 4.7, 4.8
- **What it is & User Workflow Link:** *One consistent look.* Moves the Studio, the interactive lab and the research page from hand-written stylesheets to Tailwind CSS with one shared theme. For the user, every screen and the published page look and behave consistently (colours, spacing, focus outlines, evidence-label colours), and new screens are faster to build.
- **Technical Scope:** Adds an exactly pinned Tailwind CSS build step (Vite plugin) for the workspace, lab and page builds. CSS is compiled at build time and served as static files, so the strict `style-src 'self'` policies stay unchanged and no CDN or runtime script is used. The research page's inline export CSS and the Studio's scoped preview stylesheet are generated from the same build, so preview and export match.
- **Done when:** No hand-written CSS remains outside generated files, security policies are unchanged, and all browser checks pass on desktop and mobile.

---

## Phase 5 — Revision and Publication (Slice 4)

### 5.1 One-scene regeneration
- **Effort:** M · **Prerequisites:** 4.9
- **What it is & User Workflow Link:** *Surgical re-rendering.* If you spot a small typo or want to adjust colors in scene 3, only scene 3 is re-rendered. For the user, you don't wait for or pay to re-render the whole video—unchanged scenes are instantly reused, saving time and money.
- **Technical Scope:** Inspects scene-level content hashes to restrict rendering strictly to modified scenes when changes occur. Reuses previously rendered video clips for untouched scenes and executes caption/badge updates as overlay passes. Provides a comparison viewer displaying old and new scene renders side-by-side for author verification.
- **Done when:** Editing parameters in a single scene re-renders only that scene's clip, reusing all other footage.

### 5.2 Approvals
- **Effort:** M · **Prerequisites:** 5.1
- **What it is & User Workflow Link:** *Tamper-proof scene sign-offs.* Binds review approvals cryptographically to the exact video clip files. For the user, if you modify a scene, only that modified scene's sign-off is reset, ensuring you never accidentally publish an uninspected change.
- **Technical Scope:** Binds review sign-offs cryptographically to the content hash of individual scene clips and lab chapters. Invalidate and voids scene approval and downstream project sign-off whenever an underlying asset is modified. Captures an immutable audit log recording the reviewer’s identity, timestamp, and optional comments.
- **Done when:** Modifying a scene voids its sign-off and the overall publication approval while preserving other scene sign-offs.

### 5.3 Final review and checks
- **Effort:** M · **Prerequisites:** 5.2
- **What it is & User Workflow Link:** *The final review gate.* The pre-publication screen where you watch the final cut, test the interactive simulator, and accept each scene individually. For the user, the "Publish" button remains disabled until you have accepted every scene and cleared any open warnings.
- **Technical Scope:** Performs automated batch verification checking that all claims in the final cut have verified citations. Generates contact sheets for rapid visual QA across all scenes, video cuts, and interactive lab states. Locks the publication workflow until every scene has been accepted and all critical warnings are cleared.
- **Done when:** Candidate T5 cannot be published due to unverified claims, while T0 unlocks publication after sign-off.

### 5.4 Release and publish
- **Effort:** L · **Prerequisites:** 5.3, 0.7, D10
- **What it is & User Workflow Link:** *Instant public release.* Deploys your video, interactive lab, and research page to high-speed global delivery networks. For the user, clicking "Publish" immediately creates a permanent, citable public web link (e.g. `/r/janus-feedback`) that is ready to share with peers.
- **Technical Scope:** Builds an immutable public release bundle containing only assets explicitly classified as public in metadata. Deploys web assets to Cloudflare R2 and serves them via Cloudflare Workers at clean permanent URL slugs. Performs atomic pointer swaps during publication, supports rollbacks, and blocks test fixtures from production routes.
- **Done when:** Publication failure leaves previous live releases unharmed, and synthetic fixtures are blocked from release.

### 5.5 Downloads and history
- **Effort:** M · **Prerequisites:** 5.4
- **What it is & User Workflow Link:** *Reproducibility package download.* Provides a downloadable archive containing the master video, data spreadsheets, and code scripts. For the user, you can download the entire project bundle to archive on Zenodo or GitHub, and branch a new revision anytime while the published version stays live.
- **Technical Scope:** Generates a downloadable `menumotion-export.zip` package containing video plates, lab bundles, specs, and environment pins. Delivers presigned, time-limited download URLs for project owners and provides a release version history screen. Allows authors to branch a new draft revision while keeping the published version active.
- **Done when:** Export archives match reference checksums, and authoring a new draft does not disturb the live URL.

---

## Phase 6 — Constrained 3D (Slice 5)

### 6.1 GPU operations
- **Effort:** M · **Prerequisites:** 2.3, 0.7, 1.10
- **What it is & User Workflow Link:** *On-demand cloud GPU manager.* Automatically boots cloud GPU instances when heavy 3D rendering is required and turns them off after 3 minutes of idle time. For the user, this gives you access to powerful 3D rendering without needing an expensive gaming rig, while preventing runaway compute charges.
- **Technical Scope:** Implements a standardized `GpuProvider` driver to spin up and terminate on-demand cloud GPU render instances. Monitors queue depth to scale instances up automatically and terminates idle instances after three minutes. Enforces strict hardware identity validation at boot and shuts down nodes exceeding project budget caps.
- **Done when:** Idle GPU workers shut down automatically after three minutes, and unrecognized GPU models reject jobs.

### 6.2 Blender kit
- **Effort:** L · **Prerequisites:** 1.10
- **What it is & User Workflow Link:** *Pre-built 3D scientific asset library & lighting environment.* A library of pre-modeled 3D scientific assets (micro-motors, chemical reaction bubbles, glass tubes) paired with calibrated studio lighting and a shared PBR material dictionary (brass, steel, glass, fluid). For the user, this allows you to include photorealistic 3D animations in your video with guaranteed material and lighting consistency matching the interactive web lab.
- **Technical Scope:** Builds parametric `.blend` asset libraries for specialized scientific entities (nanotubes, Janus particles, microbubbles). Configures lighting rigs, camera trajectories, and PBR material shaders controlled through validated Python schemas. Establishes a shared PBR material dictionary and studio environment template matching Three.js calibrations. Optimizes geometry and simulation memory usage to ensure complete scenes render reliably within 6 GB VRAM.
- **Done when:** The hero Janus particle closeup renders cleanly across quality tiers using only parameter inputs, and materials match Three.js calibrations.

### 6.3 Blender adapter
- **Effort:** L · **Prerequisites:** 6.1, 6.2, 4.1
- **What it is & User Workflow Link:** *Chunked 3D video renderer.* Splits 3D scene rendering into bite-sized 60-frame chunks across cloud GPUs. For the user, if a cloud GPU disconnects mid-render, only that 2-second chunk is retried rather than losing the entire render, saving you time and money.
- **Technical Scope:** Implements the Blender rendering adapter for the `hero_object_closeup` template, splitting renders into 60-frame chunks. Runs rendering inside a hardened container with a read-only filesystem, resource caps, and no network access. Inspects completed video chunks for corrupted frames or color anomalies before reassembling on CPU.
- **Done when:** Terminating a render node mid-job loses at most one 60-frame chunk before completing successfully.

### 6.4 Trajectories and Three.js capture
- **Effort:** M · **Prerequisites:** 6.3, 1.9, 4.2
- **What it is & User Workflow Link:** *Synchronized 3D motion & materials.* Ensures that the motion and visual look of objects seen in the high-end 3D video cut match the interactive browser lab. For the user, readers who watch your video and then explore the interactive web simulation see the exact same physical trajectories and matching colors/reflections.
- **Technical Scope:** Exports physics simulation paths into standardized NPZ trajectory datasets used by both Blender and web viewers. Implements a Three.js `lab_replay` template that synchronizes 3D particle playback to video timelines via `window.__seek(t)`. Tests GLB export per template and aligns Three.js PBR materials with Blender Cycles shaders.
- **Done when:** Blender video clips and interactive Three.js scenes produce identical particle positions and aligned visual materials from the same data hash.

### 6.5 Full T0 video
- **Effort:** S · **Prerequisites:** 6.3, 5.3
- **What it is & User Workflow Link:** *Complete benchmark video generation.* Produces the complete 6-scene, 125-second scientific video abstract incorporating charts, 3D scenes, voiceover, and captions. For the user, this validates that the full pipeline delivers an end-to-end broadcast-ready scientific video from start to finish.
- **Technical Scope:** Updates the golden package storyboard to integrate the GPU-rendered Blender scene into the hero sequence. Executes full production of the 6-scene, 125-second scientific video combining 3D, 2D charts, and narration. Benchmarks actual GPU rendering expenditures and timings against initial planning estimates.
- **Done when:** The complete 6-scene T0 video renders successfully, passes all quality checks, and logs GPU costs.

---

## Phase 7 — Example Simulator (Slice 6)

### 7.1 Port the science
- **Effort:** L · **Prerequisites:** 4.7, 0.1
- **What it is & User Workflow Link:** *Pure mathematical simulation engine.* Translates the scientific simulation equations into fast, clean TypeScript that runs right inside web browsers. For the user, this means viewers can run your scientific simulation instantly in their browser on their laptop or phone without installing Python or libraries.
- **Technical Scope:** Decouples the historical example lab's user interface from its underlying scientific simulation equations. Ports the core mathematical model to pure, deterministic TypeScript executing with seeded pseudo-random numbers. Packages the engine to execute interchangeably inside browser Web Workers and server-side Node.js environments.
- **Done when:** Headless Node.js executions and browser Web Worker runs produce identical simulation results.

### 7.2 Reference cases
- **Effort:** M · **Prerequisites:** 7.1
- **What it is & User Workflow Link:** *Scientific equation verification.* Benchmarks simulator calculations against established mathematical equations and published reference data. For the user, this gives you confidence that the interactive simulator in your paper's web release is scientifically accurate and rigorously verified.
- **Technical Scope:** Establishes analytical reference benchmarks for free particle motion (e.g. MSD = 492.7 µm² at characteristic delay). Benchmarks simulator output against historical reference values (G(0) ≈ 0.45) across multiple parameter sweeps. Establishes formal error tolerance boundaries in consultation with the domain scientific reviewer.
- **Done when:** The simulation engine reproduces all benchmark cases within agreed scientific error margins.

### 7.3 Reviewed lab
- **Effort:** M · **Prerequisites:** 7.2
- **What it is & User Workflow Link:** *The fully interactive simulation lab.* The complete interactive experience embedded on your public page, featuring sliders, preset chapters, real-time charts, and physical assumptions. For the user, readers can freely explore parameter variations (e.g. testing different motor speeds or feedback delays) with full scientific safeguards.
- **Technical Scope:** Builds the `feedback_delay_lab` template running in `reviewed_simulation` mode with full interactive controls. Implements interactive sliders, presets, live charts, parameter limits, and assumptions panels. Provides graceful fallbacks and static figures for older browsers lacking WebGL or Web Worker support.
- **Done when:** The interactive lab passes scientific reference tests and displays functional fallbacks when WebGL is absent.

### 7.4 Video and lab consistency
- **Effort:** S · **Prerequisites:** 7.3, 6.4
- **What it is & User Workflow Link:** *Video and simulation harmony check.* Automatically checks that the parameters used in the video cut match the default parameters in the interactive simulation. For the user, this prevents embarrassing discrepancies where the video claims one result but the interactive simulation shows another.
- **Technical Scope:** Renders video simulation clips directly from the shared TypeScript simulation engine's trajectory outputs. Implements an automated consistency check verifying that the video cut and interactive lab share matching model versions and parameters. Blocks candidate publication if parameter discrepancies are detected between video and lab.
- **Done when:** Parameter mismatches between video footage and the interactive simulator automatically halt release.

### 7.5 Declarative mechanisms and simulation (stretch)
- **Effort:** L · **Prerequisites:** 7.2, 6.4
- **What it is & User Workflow Link:** *Automated 3D mechanism & template generator.* Enables the AI to automatically create new 3D mechanisms (like pendulums or mass-springs) when no pre-built template fits, and save them for future reuse. For the user, this turns arbitrary physics mechanisms from your paper into both a photorealistic video shot and an interactive browser simulation without manual 3D modeling.
- **Technical Scope:** Implements an allowlisted mathematical expression parser for ODEs/SDEs without `eval()`. Defines `CompoundRigSpec`, a typed declarative 3D schema for mechanisms (parts, dimensions, joints, materials, and physics). Implements Python compiler for Blender Geometry Nodes and TypeScript compiler for Three.js WebGL. Integrates an automated verification sandbox executing 1-second headless test renders, and registers validated templates into `kits/templates/` with versioning for future catalog reuse.
- **Done when:** A declarative pendulum/spring mechanism renders in Blender, runs interactively in Three.js, passes the test sandbox, and registers in the template catalog for future project reuse.

---

## Phase 8 — Pilot Acceptance

### 8.1 Full failure suite
- **Effort:** M · **Prerequisites:** 6.5, 7.4
- **What it is & User Workflow Link:** *Stress testing and edge-case trial.* Runs the system through all 13 challenging test packages to verify error handling. For the user, this guarantees that whether you upload a corrupted file, a huge archive, or ambiguous instructions, the system recovers gracefully and tells you how to fix it.
- **Technical Scope:** Re-executes the complete suite of failure scenarios and adversarial attacks against the integrated staging environment. Runs test fixtures T1 through T13 against the final system build to verify robust error handling. Formally logs and signs off on every identified edge-case failure before pilot deployment.
- **Done when:** All automated variant tests pass, and every accepted system exception has signed documentation.

### 8.2 Security and accessibility review
- **Effort:** M · **Prerequisites:** 8.1
- **What it is & User Workflow Link:** *Independent security and accessibility audit.* Verifies that unpublished research remains strictly confidential and that published research pages are accessible to all users (screen readers, keyboard navigation). For the user, this ensures your work is secure and meets university and journal accessibility requirements.
- **Technical Scope:** Conducts an independent security audit of archive ingestion, container isolation, localhost boundaries, and R2 bucket policies. Executes penetration testing against lab iframe origins, cross-window messaging, and presigned artifact URLs. Performs an accessibility audit (WCAG 2.1 AA) across Studio dashboards, research pages, and interactive labs.
- **Done when:** Zero critical or high-severity vulnerabilities remain, and accessibility standards are satisfied.

### 8.3 Operations
- **Effort:** M · **Prerequisites:** 5.4, 6.1
- **What it is & User Workflow Link:** *System monitoring and backup drill.* Sets up spending alarms, server health monitors, and automated database backups. For the user, this ensures that the Studio won't lose your work if your machine shuts down and guarantees that cloud GPU tasks never overrun their budgets.
- **Technical Scope:** Deploys monitoring metrics and alerting dashboards for queue latency, worker health, failure rates, and cloud spend. Validates database backup and disaster recovery procedures by executing a test restore from cold storage. Documents emergency runbooks for hung render tasks, runaway cloud GPUs, and rapid publication takedown.
- **Done when:** A database restore drill succeeds and simulated budget overage alerts fire promptly.

### 8.4 End-to-end acceptance
- **Effort:** S · **Prerequisites:** 8.1
- **What it is & User Workflow Link:** *Full production dress rehearsal.* Runs the entire workflow three times from start to finish (upload, storyboard editing, previewing, rendering, and publishing). For the user, this guarantees that every piece of the pipeline works together smoothly before onboarded scientists begin using the system.
- **Technical Scope:** Executes three consecutive end-to-end rehearsal runs on golden package T0 from upload through final publication. Exercises direct editing, AI revision submissions, approval invalidation, production rendering, and rollbacks. Measures total turnaround duration and compute expenditure against initial pilot targets.
- **Done when:** Three consecutive end-to-end rehearsal runs complete cleanly within budget and turnaround limits.

### 8.5 First real project
- **Effort:** M · **Prerequisites:** 8.2, 8.3, 8.4, D3
- **What it is & User Workflow Link:** *Live author pilot run.* An actual researcher uploads their unpublished paper, customizes their storyboard, tests their interactive lab, and generates their published video abstract. For the user, this is the milestone where the system proves itself on real scientific research in the wild.
- **Technical Scope:** Onboards a participating research author to process an authentic unpublished scientific manuscript on the local Studio setup. Guides the author through manuscript intake, evidence inspection, storyboard editing, and release candidate review. Evaluates pilot success criteria, records author feedback, and publishes a comprehensive pilot evaluation report.
- **Done when:** The author formally approves the generated research video and page, and pilot success criteria are met.
