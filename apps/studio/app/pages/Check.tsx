import { useEffect, useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { ProjectBar } from "../../workspace/components/StudioNav.tsx";
import { WorkflowHeader, WorkflowPage } from "../WorkflowLayout.tsx";
import { StudioScreen } from "../StudioScreen.tsx";
import { LiveStatus } from "../../workspace/components/LiveStatus.tsx";
import { paths } from "../routes.ts";
import { request } from "../api.ts";
import {
  isPaperReadingActive,
  isOutputMissing,
  isValidProjectId,
  shouldPollIntake,
} from "./check-logic.ts";
import { InstructionsForm } from "./check/InstructionsForm.tsx";
import { IntakeProgress } from "./check/IntakeProgress.tsx";
import { IssuesList } from "./check/IssuesList.tsx";
import { ManuscriptSection } from "./check/ManuscriptSection.tsx";
import { FiguresSection } from "./check/FiguresSection.tsx";
import { PreferencesSummary } from "./check/PreferencesSummary.tsx";
import { ProjectSummary } from "./check/ProjectSummary.tsx";
import { SourcesSection } from "./check/SourcesSection.tsx";
import { useCheckIntake } from "./check/use-check-intake.ts";
import "./check.css";
import "./upload.css";

export function CheckPage() {
  const { projectId } = useParams();
  const [searchParams] = useSearchParams();
  const rawId = projectId || searchParams.get("project");
  const project = isValidProjectId(rawId) ? rawId : null;

  const {
    view,
    saving,
    frozen,
    displayStatus,
    statusOverride,
    form,
    handleFormChange,
    handleSourceChange,
    handleStartRound1,
    handleReopen,
    handleSmartPrompt,
    handleRetryReading,
    retryingReading,
    smartPromptBusy,
    draftedFields,
  } = useCheckIntake(project);

  const isVideoMissing = isOutputMissing(
    "video",
    form.outputs,
    view?.report,
    form.video,
  );
  const isLabMissing = isOutputMissing(
    "lab",
    form.outputs,
    view?.report,
    form.lab,
  );

  const projectTitle = useProjectTitle(project);
  const readingActive = isPaperReadingActive(view);
  const readingComplete = view?.paper_reading?.status === "succeeded";

  // Preferences come first (owner, 2026-11-20): nothing to review until they are saved.
  if (project && view?.video_preferences_pending)
    return <Navigate to={paths.preferences(project)} replace />;

  return (
    <StudioScreen active="check" projectId={project}>
      <ProjectBar
        title={projectTitle}
        meta={
          frozen
            ? "Prompt · Locked for the storyboard"
            : "Prompt · Review, then create the storyboard"
        }
        projectId={project}
        activeSection="check"
      />
      <WorkflowPage>
        <WorkflowHeader
          title="Prompt"
          subtitle={
            readingActive
              ? "Reading your paper and preparing its summary. Progress updates automatically."
              : "AI drafted these prompts from your paper and preferences. Edit them if you like, then create the storyboard."
          }
        >
          {/* Horizontal Pipeline Stepper */}
          <div className="check-intake-progress">
            <IntakeProgress view={view} />
          </div>
          {view?.status === "needs_input" &&
          view.paper_reading?.status === "failed" ? (
            <p className="check-intake-status" role="alert">
              {view.paper_reading.message || "Reading the paper failed."}{" "}
              <button
                type="button"
                onClick={() => void handleRetryReading()}
                disabled={retryingReading}
              >
                {retryingReading ? "Retrying…" : "Retry reading"}
              </button>
            </p>
          ) : null}

          {displayStatus ? (
            <LiveStatus
              id="intake-status"
              className="check-intake-status"
              text={displayStatus}
              busy={saving || (!statusOverride && shouldPollIntake(view))}
            />
          ) : null}
        </WorkflowHeader>

        {/* Validation Issues / Alerts */}
        {!readingActive && <IssuesList issues={view?.report?.issues} />}

        {!readingActive && view?.report?.files ? (
          <form
            id="intake-form"
            className="check-grid-layout"
            onSubmit={(e) => void handleStartRound1(e)}
          >
            {/* Main Left Column (65%) */}
            <div className="check-main-col">
              <fieldset
                id="intake-fields"
                className="compact-card required-inputs-card"
                disabled={frozen}
              >
                <div className="card-header">
                  <div className="card-icon-badge blue" aria-hidden="true">
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      width="20"
                      height="20"
                    >
                      <path d="M12 20h9" />
                      <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
                    </svg>
                  </div>
                  <div>
                    <h2>Required inputs</h2>
                    <p className="card-subtitle">
                      Tell us how to make your video, lab, and page. These
                      details are required to create your storyboard.
                    </p>
                  </div>
                </div>

                <div className="card-body">
                  <InstructionsForm
                    report={view.report}
                    form={
                      frozen && view.duration_resolution
                        ? {
                            ...form,
                            duration_s: view.duration_resolution.target_seconds,
                            video: view.duration_resolution.video_text,
                          }
                        : form
                    }
                    onChange={handleFormChange}
                    disabled={frozen}
                    draftedFields={draftedFields}
                    smartPromptBusy={smartPromptBusy}
                    onSmartPrompt={(kind) => void handleSmartPrompt(kind)}
                  />
                </div>
              </fieldset>

              {/* Collapsible Files Accordion */}
              {view.report.files.length ? (
                <details
                  id="files-details"
                  className="compact-accordion files-details"
                  open={(view.report.issues ?? []).some((issue) =>
                    issue.field.startsWith("sources"),
                  )}
                >
                  <summary className="accordion-summary">
                    <span className="summary-title">
                      <span className="clip-icon" aria-hidden="true">
                        📎
                      </span>
                      <span>Files ({view.report.files.length})</span>
                    </span>
                    <span className="chevron-icon" aria-hidden="true">
                      ∨
                    </span>
                  </summary>
                  <div className="accordion-body">
                    <SourcesSection
                      files={view.report.files}
                      sourcesCorrections={form.sources}
                      onChange={handleSourceChange}
                      issues={view.report.issues}
                      disabled={frozen}
                    />
                  </div>
                </details>
              ) : null}
            </div>

            {/* Right Sidebar Column (35%) */}
            <aside className="check-sidebar-col">
              <PreferencesSummary
                durationSeconds={view.duration_resolution?.target_seconds}
                preferences={view.preferences}
                project={project}
                editable={view.status === "needs_input" && !frozen}
              />

              <ProjectSummary
                report={view.report}
                form={
                  view.duration_resolution
                    ? {
                        ...form,
                        duration_s: view.duration_resolution.target_seconds,
                      }
                    : form
                }
              />

              <div className="sidebar-action-wrap">
                {view.planning_request?.status === "succeeded" && project ? (
                  <Link
                    className="start-round-btn open-round-btn primary-cta"
                    to={paths.storyboard(project)}
                  >
                    <span>Open storyboard →</span>
                  </Link>
                ) : view.can_reopen ? (
                  <button
                    type="button"
                    className="start-round-btn primary-cta"
                    disabled={saving}
                    onClick={() => void handleReopen()}
                  >
                    {saving ? "Opening inputs…" : "Edit inputs"}
                  </button>
                ) : frozen ? (
                  <button
                    type="button"
                    className="start-round-btn primary-cta loading-btn"
                    disabled
                  >
                    <span className="spinner-icon" aria-hidden="true" />
                    <span>
                      {view.planning_request?.status === "running"
                        ? "Creating storyboard…"
                        : "Storyboard queued…"}
                    </span>
                  </button>
                ) : saving ? (
                  <button
                    type="button"
                    className="start-round-btn primary-cta loading-btn"
                    disabled
                  >
                    <span className="spinner-icon" aria-hidden="true" />
                    <span>Saving answers...</span>
                  </button>
                ) : (
                  <button
                    type="submit"
                    className="start-round-btn primary-cta"
                    aria-describedby={
                      statusOverride ? "intake-action-status" : undefined
                    }
                    onClick={(e) => void handleStartRound1(e)}
                  >
                    <span className="btn-play-icon" aria-hidden="true">
                      ▷
                    </span>
                    <span>Create storyboard</span>
                  </button>
                )}

                {statusOverride && (
                  <p
                    id="intake-action-status"
                    className="start-helper-text missing-warning"
                  >
                    {statusOverride}
                  </p>
                )}

                {isVideoMissing || isLabMissing ? (
                  <p className="start-helper-text missing-warning">
                    ⚠️ Required:{" "}
                    {isVideoMissing && isLabMissing
                      ? "Enter Video and Lab instructions"
                      : isVideoMissing
                        ? "Enter Video instructions"
                        : "Enter Lab instructions (or untick the lab in Preferences)"}
                  </p>
                ) : (
                  <p className="start-helper-text">
                    We'll generate a draft storyboard based on your inputs.
                  </p>
                )}
              </div>
            </aside>
          </form>
        ) : null}

        {/* The AI's brief of the paper, read right after ingestion */}
        {readingComplete && project ? (
          <ManuscriptSection project={project} reading={view?.paper_reading} />
        ) : null}
        {project && view && ["needs_input", "frozen"].includes(view.status) ? (
          <FiguresSection
            project={project}
            figures={view.report.figures ?? []}
            choices={form.figures ?? {}}
            disabled
            frozen
            hint="Figure choices come from Preferences. Edit preferences to change them; the prompts are then redrafted."
            onChange={() => undefined}
          />
        ) : null}
      </WorkflowPage>
    </StudioScreen>
  );
}

/** The project's real title for the project bar; a neutral label until it loads. */
export function useProjectTitle(project: string | null): string {
  const [title, setTitle] = useState("Project");
  useEffect(() => {
    if (!project) return;
    let cancelled = false;
    request<{ title: string }>(`/v1/projects/${encodeURIComponent(project)}`)
      .then((data) => {
        if (!cancelled && data.title) setTitle(data.title);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [project]);
  return title;
}
