# Current Pages Inventory

## 1. Index (`/` or `index.html`)

1. **Purpose**: Allows the user to view and update their workspace reviewer profile name attached to future reviews and approvals.
2. **API calls**:

| Method | Path | When it is called | What the page does with the response |
| --- | --- | --- | --- |
| `GET` | `/v1/profile` | On page load (`loadProfile()`) | Populates `#reviewer-name` with `profile.reviewer_name`, enables input and save button, and sets status to `"Your profile is ready."`. |
| `PUT` | `/v1/profile` | On submitting `#profile` form with a non-empty name | Updates `#reviewer-name` with returned `profile.reviewer_name`, re-enables save button, and sets status to `"Profile saved."`. |

3. **User actions**:
- Type in reviewer name input (`#reviewer-name`): Clears custom validation message.
- Submit `#profile` form (Save profile button): Validates name is not whitespace-only (triggers `"Enter a reviewer name."` if empty); disables button, displays `"Saving…"`, and sends `PUT /v1/profile`.
- Click header brand link (`MenuMotion`): Navigates to `/`.
- Click main navigation links: Navigates to `/dashboard.html` or `/upload.html`.

4. **States shown**:
- Loading: `"Loading your profile…"`, `"Saving…"`.
- Empty: Unclear (input receives backend value; client validation blocks empty submission).
- Error:
  - Load failure: `"Could not load your profile. Check that the local services are running, then reload this page."`
  - Client validation: `"Enter a reviewer name."`
  - 422 Unprocessable Entity: `"Enter a name of 1–120 characters without line breaks or control characters."`
  - Other HTTP save errors: `"Could not save your profile. Try again."`
  - Network save failure: `"Could not save your profile. Check your connection and try again."`
- Blocked: Input and button disabled while loading or saving; `<noscript>` text: `"Enable JavaScript to edit your reviewer profile."`.
- Success: `"Your profile is ready."`, `"Profile saved."`.

5. **Navigation**:
- Links to `/` (home), `/dashboard.html` (Projects), and `/upload.html` (Upload synthetic research files). No query parameters.

---

## 2. Upload (`/upload.html`)

1. **Purpose**: Enables users to create a synthetic project, configure video preferences, and upload and verify files with pause, retry, resume, and handoff to intake.
2. **API calls**:

| Method | Path | When it is called | What the page does with the response |
| --- | --- | --- | --- |
| `GET` | `/v1/projects/${projectId}` | On page load when `?project=` query param is present | Loads project title and status; verifies status is `created`, `ingesting`, or `needs_input`. |
| `GET` | `/v1/projects/${projectId}/uploads` | On page load when `?project=` query param is present | Restores uploaded file entries, preferences, progress messages, and "Check inputs" buttons. |
| `POST` | `/v1/synthetic-projects` | On form submit if project does not exist yet | Saves project ID in session, disables title input, and displays "Start another project" button. |
| `POST` | `/v1/projects/${session.project}/uploads` | During file upload run for a new file entry | Registers upload record, retrieves `ticket.upload.id` and `ticket.upload_url`. |
| `POST` | `/v1/uploads/${entry.id}/retry` | During file upload run for an existing file entry | Obtains a refreshed upload ticket and `ticket.upload_url`. |
| `PUT` | `${ticket.upload_url}` | During file upload via `XMLHttpRequest` | Streams raw binary payload with progress event tracking. |
| `POST` | `/v1/uploads/${entry.id}/complete` | Immediately after raw binary transfer succeeds | Verifies checksum and file size on backend. |
| `POST` | `/v1/projects/${session.project}/intake` | When clicking the "Check inputs" button on a completed file | Queues intake processing for the upload, then navigates to `/intake.html?project=${session.project}`. |

3. **User actions**:
- Select files (`#files`): Selects 1–200 files meeting size limits (<= 250 MiB each, CSV <= 50 MiB).
- Submit `#upload-form` ("Upload files"): Validates file counts/sizes; creates project if needed; locks title and preferences; sequentially hashes and uploads each file.
- Click "Pause ${file.name}": Aborts active `XMLHttpRequest` for that file.
- Click "Retry ${file.name}": Re-triggers hashing and upload for that specific file.
- Click "Check inputs": Triggers `POST /v1/projects/${session.project}/intake` and navigates to the intake page.
- Click "Start another project" (`#new-project`): Clears `sessionStorage` and reloads `/upload.html`.
- Header links: Navigates to `/dashboard.html` or `/`.

4. **States shown**:
- Loading / In-progress: `"Preparing your synthetic project…"`, `"Checking file…"`, `"Uploading…"`, `"Verifying checksum and size…"`, plus `<progress>` indicator (0–100%).
- Empty / Initial: `"Choose files to begin."`, `"Project restored. Choose synthetic files to upload."`.
- Error:
  - File validation error: `"Choose 1–200 nonempty files within the size limits."`
  - Project creation error: `error.message` or `"Could not create the project. Try again."`
  - Resume link errors: `"Invalid project link."`, `"This project is unavailable for uploads."`, `"Resume this project's intake from the dashboard."`
  - Transfer errors: `"File transfer failed. Retry to send the same file again."`, `"Transfer interrupted. Retry to send the same file again."`, `"Transfer paused. Retry to send the same file again."`, `"Could not upload. Try again."`
  - Intake trigger error: `error.message`.
- Blocked: Form controls disabled while upload or project resume is busy; `<noscript>` text: `"Enable JavaScript to upload files."`.
- Success:
  - Per-file: `"Verified and stored privately."`
  - Overall status: `"All files verified. Use Check inputs to start intake. Put related files in one ZIP."`, `"Retry any interrupted files below."`
  - Resume notice: `"Reselect your files to resume this project. Verified files will not be uploaded again."`, `"Project restored. Check verified inputs or reselect pending files to resume."`, `"Reselect this original file to resume its upload."`

5. **Navigation**:
- Header links: `/dashboard.html`, `/`.
- "Start another project" button: Redirects to `/upload.html` (no parameters).
- "Check inputs" button: Redirects to `/intake.html?project=${session.project}`.
- Query parameters handled: Accepts `?project=<uuid>` to resume an existing project.

---

## 3. Intake (`/intake.html`)

1. **Purpose**: Allows users to inspect parser issues, edit instruction text and column units, resolve role suggestions, and save intake corrections before planning is frozen.
2. **API calls**:

| Method | Path | When it is called | What the page does with the response |
| --- | --- | --- | --- |
| `GET` | `/v1/projects/${project}/intake` | On load (with valid `project` param), every 4s polling during parsing/planning, or clicking "Refresh status" | Populates issues list, video/lab instructions, source details, column unit fields, transcripts, diagnostics, and status text. |
| `PATCH` | `/v1/projects/${project}/intake` | On submitting `#intake-form` ("Save corrections") | Submits `{ revision, corrections }` payload and re-renders form and issues with the updated intake data. |

3. **User actions**:
- Click "Refresh status" button (`#refresh`): Fetches latest intake status (blocked if unsaved changes exist).
- Click issue link: Focuses and centers the corresponding form field or details section.
- Edit video or lab instruction textareas (`#video`, `#lab`): Updates corrections and marks form dirty.
- Select file role (`sources/${id}/role`): Assigns role for the file and marks form dirty.
- Click "Accept suggestion": Accepts suggested role, sets and disables role select, and marks form dirty.
- Click "Reject suggestion": Rejects suggestion, enables role select for manual input, and marks form dirty.
- Select evidence type (`sources/${id}/evidence_label`): Selects model output or illustration for dataset/figure files.
- Edit column unit input (`sources/${id}/units/${column}`): Updates unit for numeric DOUBLE columns.
- Edit transcript textarea (`sources/${id}/transcript`): Modifies transcript content.
- Toggle transcript reviewed checkbox: Sets `transcript_reviewed` boolean flag.
- Submit `#intake-form` ("Save corrections"): Disables save button and sends `PATCH` request.
- Header links: Navigates to `/dashboard.html` or `/upload.html`.

4. **States shown**:
- Loading / In-progress: `"Loading intake…"`, `"Files are being checked and parsed. Local workers must be running. You can refresh to check progress."`.
- Empty / Unconfigured: `"Open intake from a verified project upload."` (when `?project` query param is missing or invalid).
- Unsaved changes: `"You have unsaved corrections. Save them or reload the page to discard them."`.
- Error:
  - API errors: `error.message` or `"Check the input and try again."`
  - Worker failure: `"Processing stopped: ${failed.error || failed.status}. Check the upload and start a new project with corrected files."`
  - Missing instructions notice: `"An accepted instructions file is required. To supply a missing file, upload a corrected ZIP into a new project."`
  - Issue items: `"Required: ${issue.message}"`, `"Warning: ${issue.message}"`.
- Blocked: Fieldset disabled and save button hidden when intake status is `frozen`; `<noscript>` text: `"Enable JavaScript to review intake."`.
- Success / Ready:
  - Input needed: `"Review the issues below and save your corrections."`
  - Frozen state: `"Intake frozen. ${data.planning_request?.message || "Evidence and planning queued."}"`
  - Suggestion decisions: `"Suggestion accepted. Save corrections to confirm."`, `"Suggestion rejected. Choose a role and save corrections."`.

5. **Navigation**:
- Header links: `/dashboard.html`, `/upload.html`.
- Anchor links: Smooth-scrolls to `#sources/...` or `#instructions` via click handlers.
- Query parameters handled: Requires `?project=<uuid>`.

---

## 4. Dashboard (`/dashboard.html`)

1. **Purpose**: Displays a paginated list of synthetic projects with their lifecycle stages and active jobs, alongside a real-time event activity stream for the selected project.
2. **API calls**:

| Method | Path | When it is called | What the page does with the response |
| --- | --- | --- | --- |
| `GET` | `/v1/dashboard?limit=20&offset=${offset}` | On page load, every 5s polling, during pagination, and when live activity events arrive | Renders project cards (title, stage, upload counts, job attempts, resume link) and updates pagination buttons. |
| `GET` | `/v1/projects/${selected}/events/stream?after=${cursor}` | On selecting a project (via `EventSource` SSE stream) | Listens for SSE events (`activity`, `unavailable`, `retry`); appends up to 50 activity items and refreshes cards. |
| `GET` | `/v1/projects/${selected}/events?after=${cursor}` | Polled every 3s as fallback when SSE fails or is unsupported | Fetches paginated activity events, appends them to activity feed, and triggers card refresh. |

3. **User actions**:
- Click "New synthetic project" link: Navigates to `/upload.html`.
- Click "View activity" button on a project card: Selects project, clears prior feed, updates browser URL, and connects event stream.
- Click project resume link: Navigates to the project's next action step (using `project.resume.href`).
- Click "Previous" button (`#previous-page`): Decrements offset by 20 and fetches previous page of project cards.
- Click "Next" button (`#next-page`): Increments offset by 20 and fetches next page of project cards.
- Click "Retry live updates" button (`#retry-live`): Manually reconnects the SSE event stream for the selected project.
- Header links: Navigates to `/dashboard.html` or `/`.

4. **States shown**:
- Loading / Connecting: `"Loading projects…"`, `"Connecting to live activity…"`.
- Empty:
  - No projects overall: `"No projects yet. Upload a synthetic project to begin."`
  - Empty page: `"No projects on this page. Use Previous to return."`
  - No project selected: `"Select a project to view activity."`.
- Error:
  - Cards fetch failure: `"Could not refresh projects. Your last view is kept; checking again shortly."`
  - Stream / poll 404: `"This project is no longer available."`
  - Activity poll error: `"Activity could not be refreshed. Your last view is kept; retrying shortly."`
  - SSE connection error: `"Connection interrupted. Reconnecting from the last received event…"`.
- Blocked / Fallback:
  - Stream fallback: `"Live updates unavailable. Checking for activity every 3 seconds."`
  - Previous / Next buttons disabled when at pagination bounds; `<noscript>` text: `"Enable JavaScript to view projects and live activity."`.
- Success / Connected:
  - Cards status: `"Showing projects ${offset + 1}–${offset + page.projects.length}. Cards refresh every 5 seconds."`
  - Stream active: `"Live activity connected."`
  - Fallback poll up to date: `"Activity is up to date. Checking every 3 seconds."`
  - Card frozen note: `"Intake frozen. ${project.planning_message || "Evidence and planning queued."}"`.

5. **Navigation**:
- Header links: `/dashboard.html`, `/`.
- Action link: `/upload.html`.
- Resume link on card: `project.resume.href` (e.g. `/upload.html?project=${id}` or `/intake.html?project=${id}`).
- URL update: Updates browser address bar via `history.replaceState` to `/dashboard.html?project=${selected}`.
- Query parameters handled: Reads `?project=<uuid>` on load to select initial project.

---

## Shared helpers (studio.js)

`studio.js` does not export any functions or attach any functions to the global scope (`window` / `globalThis`); it functions strictly as the standalone module script for `index.html`. Its private functions are:
- `loadProfile()`: Fetches `/v1/profile` and populates the reviewer name input field on page load.
