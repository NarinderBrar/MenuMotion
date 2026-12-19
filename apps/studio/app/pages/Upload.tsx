import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { paths } from "../routes.ts";
import { StudioScreen } from "../StudioScreen.tsx";
import { ProjectBar } from "../../workspace/components/StudioNav.tsx";
import { storageKey } from "./upload-logic.ts";
import { useUpload } from "./use-upload.ts";
import "./upload.css";

export function UploadPage() {
  const [params] = useSearchParams();
  const projectId = params.get("project");
  const [reset, setReset] = useState(0);
  return (
    <StudioScreen active="projects">
      <ProjectBar title="Upload Paper" meta="New project · local preview" />
      <main className="page upload-main" id="main-content">
        <UploadForm
          key={`${projectId ?? "new"}:${reset}`}
          projectId={projectId}
          onReset={() => setReset((value) => value + 1)}
        />
      </main>
    </StudioScreen>
  );
}

/** The first card on the projects page: drop a ZIP to start a new project. */
export function NewProjectCard() {
  const [reset, setReset] = useState(0);
  return (
    <UploadForm
      key={reset}
      projectId={null}
      compact
      onReset={() => setReset((value) => value + 1)}
    />
  );
}

function UploadForm({
  projectId,
  onReset,
  compact = false,
}: {
  projectId: string | null;
  onReset: () => void;
  /** Card version for the projects page: no page heading or long hint. */
  compact?: boolean;
}) {
  const upload = useUpload(projectId);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  // Synthetic test data is for automated checks only (?source=synthetic). Any real
  // paper, published or not, is accepted locally (owner, 2026-11-12).
  const source =
    params.get("source") === "synthetic" ? "synthetic" : "published";
  const [dragging, setDragging] = useState(false);
  // Preferences (with figure choices and narration) come after ingestion, on the
  // project's Preferences step, so nothing is drafted before figures are chosen
  // (owner, 2026-11-20).
  const disabled = upload.busy || upload.resumeFailed;

  function start(files: File[]) {
    if (files.length === 0 || disabled) return;
    void upload.submit(
      files,
      upload.session.title ?? titleFrom(files),
      {
        audience: "specialist",
        duration_seconds: 300,
        include_lab: true,
        awaiting_video_preferences: true,
      },
      source,
    );
  }

  // Start ingestion; AI reading waits for the Preferences step.
  const autoChecked = useRef(false);
  const only = upload.rows.length === 1 ? upload.rows[0] : undefined;
  useEffect(() => {
    if (only?.done && !only.intakeBusy && !autoChecked.current) {
      autoChecked.current = true;
      void upload.intake(only);
    }
  });

  function startAnother() {
    if (!upload.canReset()) return;
    sessionStorage.removeItem(storageKey);
    if (!compact) navigate(paths.upload);
    // A fresh form is also needed when the address is already /upload.
    onReset();
  }

  return (
    <section
      className={
        compact ? "upload-page new-project-card stack" : "upload-page stack"
      }
      aria-label={compact ? "New project" : undefined}
    >
      {!compact && (
        <>
          <p className="eyebrow">New project · local preview</p>
          <h1>Upload research files</h1>
          <p className="intro">
            Drop your files. They stay on this computer. After ingestion you
            choose your video preferences and figures, then AI reads the paper
            and drafts the video and lab prompts from your choices.
          </p>
        </>
      )}
      <div id="upload-form" className="stack">
        <label
          htmlFor="files"
          className={[
            "dropzone",
            dragging ? "dragging" : "",
            disabled ? "disabled" : "",
          ].join(" ")}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            start(Array.from(event.dataTransfer.files));
          }}
        >
          <svg
            className="dropzone-icon"
            viewBox="0 0 24 24"
            aria-hidden="true"
            focusable="false"
          >
            <path d="M12 16V4m0 0-5 5m5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
          </svg>
          <strong>{compact ? "New project" : "Drop your ZIP here"}</strong>
          <span>
            {compact
              ? "Drop your ZIP here or click to upload"
              : "or click to choose files"}
          </span>
        </label>
        <input
          id="files"
          className="visually-hidden"
          type="file"
          multiple
          accept=".zip,.pdf,.md,.txt,.csv,.png,.jpg,.jpeg,.wav,.py"
          aria-label="ZIP package or individual file"
          aria-describedby="files-hint"
          disabled={disabled}
          onChange={(event) => {
            start(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
        <p id="files-hint" className={compact ? "visually-hidden" : "status"}>
          Put the paper (PDF), its data (CSV) and your instructions in one ZIP.
          Up to 200 files; 250 MiB each (CSV 50 MiB). Archives and code are
          never run.
        </p>
        <p
          id="upload-status"
          className={
            compact && !upload.rows.length && !upload.busy
              ? "visually-hidden"
              : "status"
          }
          role="status"
          aria-live="polite"
        >
          {upload.status}
        </p>
      </div>
      <ul
        id="file-progress"
        className="stack"
        aria-label="File upload progress"
      >
        {upload.rows.map((row, index) => (
          <li className="stack" key={index}>
            <strong>{row.name}</strong>
            <progress
              max={100}
              value={row.progress}
              aria-label={`${row.name} upload progress`}
            />
            <p className="status">{row.message}</p>
            {row.retry && (
              <button type="button" onClick={() => upload.retry(row)}>
                Retry {row.name}
              </button>
            )}
            {row.abort && (
              <button type="button" onClick={() => row.abort?.()}>
                Pause {row.name}
              </button>
            )}
            {row.done && (
              <button
                type="button"
                disabled={row.intakeBusy}
                onClick={() => void upload.intake(row)}
              >
                Ingest files
              </button>
            )}
          </li>
        ))}
      </ul>
      {(upload.session.project || upload.resumeFailed) && (
        <button id="new-project" type="button" onClick={startAnother}>
          Start another project
        </button>
      )}
      <noscript>
        <p>Enable JavaScript to upload files.</p>
      </noscript>
    </section>
  );
}

function titleFrom(files: File[]): string {
  const first = files[0]?.name ?? "";
  const name = first
    .replace(/\.[^.]+$/, "")
    .replace(/[-_]+/g, " ")
    .trim();
  return (name || "Untitled project").slice(0, 200);
}
