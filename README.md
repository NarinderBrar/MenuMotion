# MenuMotion

MenuMotion will turn a research manuscript and supporting data into a reviewable video, research page and interactive lab. V1 runs locally for one user.

The repository contains the implementation plan, synthetic evaluation fixture, monorepo foundation and a local infrastructure stack. The Studio provides a persistent reviewer profile; the API exposes profile, project metadata, deletion and health endpoints, and the pipeline sweeps expired jobs. A local HTTP worker runs a fixed synthetic probe with leases, retries and cancellation. A synthetic-data upload screen supports private ZIP/file transfer, checksum verification and retry. An offline gVisor ingest worker now checks archives, content and malware and freezes accepted inputs. A separate CPU parser extracts PDF text/page anchors, CSV profiles and draft audio transcripts, with private caching and search. Local intake now links issues to correction fields and freezes a private planning handoff when clear. Semantic triage, planner execution, production rendering adapters, review workflows and publication remain pending.

## User workflow

From uploaded data to the final video, with the main tools used at each stage. The researcher reviews and approves every step; nothing is approved automatically. ↺ marks a stage the researcher can edit and resend.

```mermaid
flowchart LR
    subgraph IN["① Input"]
        direction TB
        A["📤 <b>Upload</b><br/>paper, data, figures, instructions<br/><i>React Studio · SeaweedFS · PostgreSQL</i>"]
        B["🛡️ <b>Safe ingest</b><br/>malware scan, frozen snapshot<br/><i>gVisor · ClamAV</i>"]
        C["🔎 <b>Read and check</b><br/>fix gaps on one screen<br/><i>Docling · Poppler · DuckDB · faster-whisper</i>"]
        A --> B --> C
    end

    subgraph REV["② Plan and review"]
        direction TB
        F["🎨 <b>Style per figure</b><br/>3D, data graph or 2D diagram<br/><i>Claude Code · OpenCode · Codex</i>"]
        G["📝 <b>R1 Written storyboard</b><br/>↺ edit and submit changes<br/><i>Claude Code · OpenCode · Codex</i>"]
        H["🖼️ <b>R2 Rough storyboard</b><br/>↺ sketch per scene with timing<br/><i>Animatic · FFmpeg</i>"]
        I["🎞️ <b>R3 Animation preview</b><br/>↺ approve each scene<br/><i>Matplotlib · Manim · Blender · Three.js</i>"]
        F --> G --> H --> I
    end

    subgraph OUT["③ Output"]
        direction TB
        K["⚙️ <b>Produce</b><br/>final render per scene<br/><i>Blender · Manim · Kokoro TTS · FFmpeg</i>"]
        L["✅ <b>Final review</b><br/>redo one scene if needed<br/><i>React Studio</i>"]
        M["🎬 <b>Video</b><br/>MP4 with captions"]
        K --> L --> M
    end

    IN -- "inputs clear" --> REV
    REV -- "all scenes approved" --> OUT
```

## Setup

Install Git, Make, Node.js 24, pnpm 12.15.0, Python 3.12 and uv 0.11.7 or newer (CI/container builds pin 0.13.7). From the repository root:

```sh
make setup
make check
make stack-up
```

`make setup` installs the locked Node and Python workspace dependencies. `make check` runs formatting, TypeScript and Python checks, plus API boundary tests. `make stack-up` starts the localhost-only API, PostgreSQL, private S3-compatible object store and pipeline lifecycle process. See [local stack instructions](infra/README.md) for addresses, integration checks, migrations, reset and CPU/gVisor setup. `make dev` runs the TypeScript watcher; the profile page is served by the local stack. `make format` applies formatters.

After stack startup, open [the local Studio](http://127.0.0.1:8000/) to set your
reviewer name. The bootstrap page shares the API origin and needs no frontend
build. The full workspace UI remains later work. See [local identity and access
checks](docs/subsystems/Local_Access_Boundary.md); `make studio-browser-check` exercises the
form and foreign-page rejection when local Chrome/Chromium is available.

Project persistence, state constraints, private content-addressed artifacts and
retryable deletion are described in [the core data model](docs/Core_Data_Model.md).
D3 remains undecided; use synthetic data while confidentiality and retention
policy are pending. The [project dashboard](http://127.0.0.1:8000/projects) provides stage cards,
resume links and persisted activity with streaming and polling fallback. See
[local dashboard details](docs/subsystems/Local_Dashboard.md).

The [local job system](docs/subsystems/Local_Job_System.md) includes `make jobs-smoke` for
synthetic worker verification. GitHub Actions is disabled at the user’s request;
run checks locally.

Open [the local upload screen](http://127.0.0.1:8000/upload) for synthetic
ZIPs or individual files. See [local uploads](docs/subsystems/Local_Uploads.md) for limits,
retry behavior and verification; use `make upload-browser-check` for the real
browser flow. Files are stored privately; choose Check inputs to start safe ingest and parsing.

The [safe ingest worker](docs/Safe_Ingest.md) handles verified synthetic uploads
with offline archive checks, antivirus scanning and immutable input snapshots.
Use `make ingest-build`, `make ingest-check` and `make ingest-smoke` to verify it.
The [offline parser](docs/subsystems/Local_Parsing.md) now adds PDF/CSV/audio reports and
anchored search. The [local intake flow](docs/subsystems/Local_Intake.md) adds automatic checks,
field-linked corrections and an immutable planning handoff. Semantic triage,
T0 automatic acceptance, planner execution and scientific approval remain pending.

The [local LLM gateway](docs/subsystems/Local_LLM_Gateway.md) now exercises structured
output, refusal handling, caching and transactional budget reservations using
fixed synthetic responses. `make llm-smoke` makes no model or external provider
calls. Real inference, provider selection and scientific quality checks remain
pending; D8's cap is provisional.

The [local evidence preview](docs/subsystems/Local_Evidence_Pack.md) adds page-specific quote
checks, stable evidence IDs and immutable source-backed preview bundles. Task
3.2 remains partial: semantic extraction, scientific acceptance and complete
media integration are pending. No scientific claims are inferred by the local
extractive provider.

## Layout

- `apps/`: Studio and publication Worker.
- `packages/`: [shared contracts and generated types](packages/spec-types/README.md), research page, lab runtime and UI.
- `services/`: Python API, pipeline and worker agent, managed as a uv workspace.
- `adapters/`: Matplotlib, Manim, Three.js, Blender and compositor integration points.
- `kits/`, `prompts/`, `infra/`: reviewed assets, prompts and infrastructure configuration.
- `evals/`: synthetic fixtures and future evaluation tooling. Existing fixture generators use their own environment; see their README.

Most directories reserve the architecture's boundaries. The API and pipeline contain the initial infrastructure implementation, and `packages/spec-types` contains the shared contract models and generated types. The remaining application and adapter modules are placeholders.

## Project documents

- [Requirements and workflow](MenuMotion_Requirements.md)
- [Final architecture](docs/MenuMotion_Final_Architecture.md)
- [Implementation plan and progress](docs/Implementation_Plan.md)
- [Test manuscript plan](docs/Test_Manuscript_Plan.md)
- [Fixture rebuild instructions](evals/fixtures/janus-feedback/README.md)

## Outstanding dependencies

`example/` is local reference material and is intentionally ignored by Git. The lab, saved article and five screenshots are retained on this workstation; a fresh clone does not include them. The simulator port and scientific validation remain pending. Decision round 0.2 and the remaining foundation tasks are tracked in the implementation plan.

ZIP files and Python bytecode already tracked in the initial commit are retained for now; `.gitignore` prevents new generated copies from being added. Fixture packaging corrections belong to task 1.1. Keep credentials in ignored `.env` files; never commit keys or unpublished manuscripts.

Security commands, scan policy and open enforcement dependencies are documented in [CI security checks](infra/security.md).
