import { Link } from "react-router";
import { paths } from "../../app/routes.ts";
import { useEffect, useState } from "react";
import type { IntakeView } from "../../app/pages/check-logic.ts";
import {
  storyboardProgress,
  storyboardTimeEstimate,
} from "../storyboard-progress.ts";
import { LiveStatus } from "./LiveStatus.tsx";
import { ProgressTimeline } from "./ProgressTimeline.tsx";
import { StudioScreen } from "../../app/StudioScreen.tsx";
import { WorkflowHeader, WorkflowPage } from "../../app/WorkflowLayout.tsx";
import { ProjectBar } from "./StudioNav.tsx";
import { request } from "../logic.ts";
import "./storyboard-progress.css";

function useProjectTitle(project: string | null): string {
  const [title, setTitle] = useState("Storyboard");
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

export function StoryboardProgress({
  project,
  view,
  error,
  onRetry,
}: {
  project: string;
  view: IntakeView | null;
  error: string;
  onRetry: () => Promise<void>;
}) {
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState("");
  const projectTitle = useProjectTitle(project);

  async function retry() {
    if (retrying) return;
    setRetrying(true);
    setRetryError("");
    try {
      await onRetry();
    } catch (reason) {
      setRetryError(
        reason instanceof Error
          ? reason.message
          : "Could not queue the retry. Reload and try again.",
      );
    } finally {
      setRetrying(false);
    }
  }

  const failure = view?.planning_request?.failure;
  const progress = storyboardProgress(view?.planning_request);

  return (
    <StudioScreen active="storyboard" projectId={project}>
      <ProjectBar
        title={projectTitle}
        meta={
          progress.failed
            ? "Storyboard workspace · Creation stopped"
            : "Storyboard workspace · Creating draft"
        }
        projectId={project}
        activeSection="storyboard"
      />
      <WorkflowPage className="storyboard-progress-page">
        <WorkflowHeader
          title={
            progress.failed
              ? "Storyboard creation stopped"
              : "Creating your storyboard"
          }
          subtitle={
            progress.failed
              ? "Planning could not be completed. Review the diagnostics below to return to the Prompt page or retry."
              : "We read your files and are generating a draft storyboard based on your inputs."
          }
          failed={progress.failed}
        >
          {/* Horizontal Pipeline Stepper */}
          <ProgressTimeline steps={progress.steps} />

          <LiveStatus
            className="check-intake-status storyboard-progress-status"
            text={retryError || error || progress.message}
            busy={
              !error &&
              !progress.failed &&
              view?.planning_request?.status !== "succeeded"
            }
            error={Boolean(retryError || error) || progress.failed}
          />
          {progress.percentage !== null && (
            <div className="storyboard-overall-progress">
              <div className="storyboard-progress-summary">
                <span>Overall progress</span>
                <strong>{progress.percentage}%</strong>
              </div>
              <progress
                value={progress.percentage}
                max={100}
                aria-label="Overall storyboard progress"
                aria-describedby="storyboard-progress-note"
              />
              {!progress.failed && (
                <span className="storyboard-time-estimate">
                  {storyboardTimeEstimate(view?.planning_request)}
                </span>
              )}
              <small id="storyboard-progress-note">
                Progress follows completed stages and evidence batches.
                {!progress.failed &&
                  (view?.planning_request?.progress?.basis === "recent_runs"
                    ? " Timing uses recent runs and can vary."
                    : " Timing is an initial estimate and can vary.")}
              </small>
            </div>
          )}
          {progress.batches && (
            <div className="evidence-batch-progress">
              <progress
                value={progress.batches.completed}
                max={progress.batches.total}
                aria-label="Evidence batches reviewed"
              />
              <span>
                {progress.batches.completed} of {progress.batches.total} batches
                reviewed (
                {Math.floor(
                  (100 * progress.batches.completed) / progress.batches.total,
                )}
                %) · {progress.batches.total - progress.batches.completed} left
              </span>
            </div>
          )}
        </WorkflowHeader>

        {/* Details / Diagnostics Card */}
        <div className="compact-card storyboard-card">
          <div className="storyboard-card-header">
            <span className="card-header-icon" aria-hidden="true">
              {progress.failed ? "⚠️" : "🎬"}
            </span>
            <h3>
              {progress.failed
                ? "Planning Diagnostics & Next Steps"
                : "Draft Generation in Progress"}
            </h3>
          </div>

          <p className="storyboard-card-desc">
            {progress.failed
              ? retryError || error || progress.message
              : "Your storyboard scenes, visual templates, and narration timings are currently being created. Once drafting finishes, this screen will automatically open your storyboard editor."}
          </p>

          {failure?.issues?.length ? (
            <details className="planning-failure-details">
              <summary>What needs fixing ({failure.issues.length})</summary>
              <ul>
                {failure.issues.map((issue, index) => {
                  const scene = issue.path.match(/\/scenes\/(\d+)/);
                  return (
                    <li key={index}>
                      {scene
                        ? `Scene ${Number(scene[1]) + 1}: `
                        : "Generated output: "}
                      {issue.hint}
                    </li>
                  );
                })}
              </ul>
            </details>
          ) : null}

          {progress.failed &&
            (view?.planning_request?.retry_count ?? 0) >= 3 && (
              <p className="storyboard-retry-limit-note">
                The retry limit has been reached. Review the failure before
                trying again from the host.
              </p>
            )}

          <div className="storyboard-card-actions">
            {view?.planning_request?.can_retry && (
              <button
                type="button"
                className="planning-retry-button"
                disabled={retrying}
                onClick={() => void retry()}
              >
                {retrying ? "Queuing retry…" : "Retry failed stage"}
              </button>
            )}

            {(error ||
              progress.failed ||
              (view && view.status !== "frozen")) && (
              <Link
                className="start-round-btn open-round-btn"
                to={paths.check(project)}
              >
                <span>← Back to Prompt</span>
              </Link>
            )}
          </div>
        </div>
      </WorkflowPage>
    </StudioScreen>
  );
}
