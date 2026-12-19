# Workspace API Map and Component Split Proposal

## 1. API Calls

| File:line | Method | Path | Request body (key fields) | Used for |
|---|---|---|---|---|
| `apps/studio/workspace/logic.ts:275` | `PATCH` | `${url}/draft` (`/v1/projects/:id/draft`) | `base_revision`, `expected_version`, `patch` | Autosave document mutations (storyboard, lab, page) |
| `apps/studio/workspace/logic.ts:305` | `GET` | `${url}/draft` (`/v1/projects/:id/draft`) | None | Fetch latest draft after stale conflict or post-freeze |
| `apps/studio/workspace/logic.ts:335` | `POST` | `${url}/revisions` (`/v1/projects/:id/revisions`) | `base_revision`, `expected_version` | Freeze current draft as a new immutable revision |
| `apps/studio/workspace/scene-previews.ts:90` | `POST` | `/v1/projects/:projectId/previews` | `draft_version` | Schedule preview generation for saved draft version |
| `apps/studio/workspace/scene-previews.ts:90` | `GET` | `/v1/projects/:projectId/previews?draft_version=:version` | None | Fetch scene preview rendering statuses and timeline clips |
| `apps/studio/workspace/lab-results.ts:19` | `GET` | `${projectUrl}/results` (`/v1/projects/:id/results`) | None | Fetch canonical results map linking dataset IDs to SHA-256 hashes |
| `apps/studio/workspace/lab-results.ts:51` | `GET` | `${projectUrl}/results/:sha256` | None | Download raw lab result binary artifact by SHA-256 hash |
| `apps/studio/workspace/ProductionPanel.tsx:41` | `POST` | `/v1/projects/:id/production-estimate` | `base_revision`, `expected_version` | Request render time, microusd price, and composition estimate |
| `apps/studio/workspace/ProductionPanel.tsx:62` | `GET` | `/v1/projects/:id/production` | None | Fetch production run progress, composition/scene jobs, candidates |
| `apps/studio/workspace/ProductionPanel.tsx:91` (via :117) | `POST` | `/v1/projects/:id/approve` | `base_revision`, `expected_version`, `dirty_unsaved` | Approve project and initiate a full production render run |
| `apps/studio/workspace/ProductionPanel.tsx:91` (via :139) | `POST` | `/v1/projects/:id/production/:runId/retry/:sceneId` | `{}` | Retry a failed scene render job within an active run |
| `apps/studio/workspace/ProductionPanel.tsx:91` (via :151) | `POST` | `/v1/projects/:id/production/:runId/cancel` | `{}` | Cancel an active in-progress production run |
| `apps/studio/workspace/StoryboardPage.tsx:275` | `GET` | `${editor.url}/plan` (`/v1/projects/:id/plan`) | None | Load plan checks, blocking issues, and simulation readiness |
| `apps/studio/workspace/StoryboardPage.tsx:877` | `GET` | `/v1/projects/:projectId/draft` | None | Initial project draft load on workspace page mount |
| `apps/studio/workspace/AttachResults.tsx:32` | `POST` | `/v1/projects/:id/draft/attach-results` | `base_revision`, `expected_version` | Bind existing canonical results to chart scenes (no LLM call) |
| `apps/studio/workspace/ChangeRequests.tsx:42` | `GET` | `/v1/projects/:id/change-requests` | None | Load the author's written change requests |
| `apps/studio/workspace/ChangeRequests.tsx:43` | `GET` | `/v1/projects/:id/change-batches` | None | Load submitted change batches and their AI proposals |
| `apps/studio/workspace/ChangeRequests.tsx:96` | `PUT` | `/v1/projects/:id/change-requests` | `base_revision`, `expected_version`, `requests_version`, `requests` | Save written change requests |
| `apps/studio/workspace/ChangeRequests.tsx:152` | `POST` | `/v1/projects/:id/change-batches` | `base_revision`, `expected_version`, `requests_version` | Submit changes (sends the saved requests to the AI) |
| `apps/studio/workspace/ChangeRequests.tsx:226` | `POST` | `/v1/projects/:id/change-batches/:batchId/decisions` | `base_revision`, `expected_version`, `accepted` (proposal indexes) | Accept or reject each AI proposal |
| `apps/studio/workspace/LabThumbnails.tsx:45` | `POST` | `/v1/projects/:id/lab-previews` | `{}` | Schedule lab chapter thumbnails (debounced after autosaves); live updates via `subscribeProjectEvents` with `LAB_PREVIEW_EVENT` |

Note: `scene-previews.ts:90` is one `request()` call that POSTs `{ draft_version }` when scheduling and GETs `?draft_version=` otherwise. `LabPreview.tsx:115` loads the lab in an iframe from `LAB_ORIGIN` (separate origin, D10), not through the API. All rows except the iframe go through `request()` in `logic.ts:155`.

---

## 2. Live Updates

### Server-Sent Events (SSE)
- **Base Event Stream**:
  - **URL**: `/v1/projects/:projectId/events/stream?after=:after` (`project-events.ts:55`)
  - **Mechanism**: SSE stream via `EventSource`. Listens for `"activity"` events carrying payload `{ id, type, payload, created_at }`. Consumers subscribe via `subscribeProjectEvents()` and filter by event `type`.
- **Scene Previews Subscription**:
  - **URL**: `/v1/projects/:projectId/events/stream?after=0` (`scene-previews.ts:109`)
  - **Event names handled**: `scene_preview_ready`
  - **State updated**: Triggers `refresh()`, updating `data` (`Previews` containing scene statuses, artifact URLs, and timeline clip timings) and resetting `error`.
- **Production Panel Subscription**:
  - **URL**: `/v1/projects/:projectId/events/stream?after=0` (`ProductionPanel.tsx:69`)
  - **Event names handled**: `production_progress`, `job.changed`, `job_progress`, `scene_complete`, `candidate_ready`, `job_failed`
  - **State updated**: Triggers `load()`, fetching `/v1/projects/:id/production` and updating `production` (`Production` containing run status, composition job, scene jobs, and candidate video manifests).

### Polling Loops
- **Scene Previews Polling Fallback**:
  - **URL**: `/v1/projects/:projectId/previews?draft_version=:version` (`scene-previews.ts:115`)
  - **Interval**: 3,000 ms (`window.setInterval`)
  - **State updated**: Invokes `refresh()` to recover missed SSE events or expose failures; updates `data` (`Previews | null`) and `error`.
- **Production Status Polling Fallback**:
  - **URL**: `/v1/projects/:id/production` (`ProductionPanel.tsx:81`)
  - **Interval**: 3,000 ms (`setInterval`)
  - **State updated**: Invokes `load()` to poll background run progression; updates `production` (`Production | null`).
- **Autosave Debounce & Drain Loop**:
  - **URL**: `PATCH ${url}/draft` (`logic.ts:243–298`)
  - **Interval**: 800 ms debounce (`setTimeout`) after edits, followed by an asynchronous while-loop draining in-flight patches.
  - **State updated**: Updates `draft` (`Draft`), `document` (`ProjectSpec`), `status` (`"saving"` -> `"saved"` or `"conflict"` / `"error"`), `conflict`, and `error`.

---

## 3. main.tsx Structure & Split Proposal

### Top-Level Components and Hooks in main.tsx

- `Badge` (lines 44–50): Renders an evidence label badge (`recorded_data`, `model_output`, `illustration`, `ai_illustration`) for a scene.
- `Issues` (lines 51–67): Renders a list of unresolved issues with severity badges and target field paths, or a fallback empty state message.
- `TextField` (lines 68–101): Accessible labeled text input or multi-line textarea control bound to an auto-generated HTML id.
- `Duration` (lines 102–138): Accessible numeric duration input field with local text state, numeric validation, and minimum duration validation.
- `JsonParameter` (lines 139–186): Validated JSON text input field ensuring valid syntax and finite safe numbers for lab parameter editing.
- `Evidence` (lines 187–239): Displays evidence source cards, dataset/page anchors, quote verification, and attached unresolved issues in the evidence sidebar.
- `Workspace` (lines 241–855): Core workspace shell managing tabs (`Video`, `Lab`, `Page`), panel navigation (`Items`, `Inspector`, `Evidence`), timeline playback, plan checks, and scene/chapter/section editing forms.
- `App` (lines 857–914): Root application component that reads `project` from query parameters, fetches initial draft state, manages `DraftEditor` lifecycle, and displays error/loading/workspace screens.

*Note on hooks*: No custom hooks are declared in `main.tsx`. `Workspace` consumes the imported custom hook `useScenePreviews` (line 260) alongside standard React hooks (`useState`, `useEffect`, `useId`).

### Proposed Component Split (~150–250 lines each)

Proposal only; does not alter existing codebase files.

| New File | What moves into it | Line ranges (current main.tsx) |
|---|---|---|
| `apps/studio/workspace/components/FormControls.tsx` | Common UI form primitives and labels: `labels` map, `Badge`, `Issues`, `TextField`, `Duration`, `JsonParameter`, and `Evidence` inspector panel | Lines 38–239 (~202 lines) |
| `apps/studio/workspace/components/WorkspaceHeader.tsx` | Workspace top navigation, status badges, conflict alert, tab selector (`Video`, `Lab`, `Page`), and preview stage switcher (`AnimaticPlayer`, `ScenePreview`, `LabPreview`, `PagePreview`, `ProductionPanel`) | Lines 356–500 (~145 lines) |
| `apps/studio/workspace/components/VideoTab.tsx` | Video tab items list (scene cards, reordering, adding scene) and Video scene inspector (title, evidence label, narration script, overlays) | Lines 512–634, 696–787 (~215 lines) |
| `apps/studio/workspace/components/LabPageTabs.tsx` | Lab items rail & chapter inspector, Page items rail & section inspector, plus section add/update helper logic | Lines 328–337, 635–690, 788–840 (~180 lines) |
| `apps/studio/workspace/StoryboardPage.tsx` | App shell: root imports, workspace tab/panel state orchestrator, plan fetch effect, beforeunload handler, routed `StoryboardPage` with project parameter loading, keyed session lifecycle and navigation save guard | Lines 1–37, 241–355, 501–511, 691–695, 841–916 (~174 lines) |
