import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { paths } from "../routes.ts";
import { request } from "../api.ts";
import type { Draft } from "../../workspace/logic.ts";
import { LiveStatus } from "../../workspace/components/LiveStatus.tsx";
import {
  ProjectBar,
  StudioNav,
} from "../../workspace/components/StudioNav.tsx";
import { useProduction } from "../../workspace/use-production.ts";
import {
  OUTDATED_TEXT,
  renderOutdated,
  runSummary,
  sceneState,
  SCENE_TEXT,
} from "../../workspace/production-status.ts";
import { isValidProjectId } from "./check-logic.ts";
import "./upload.css";
import "./render.css";

export function RenderPage() {
  const { projectId = "" } = useParams();
  return isValidProjectId(projectId) ? (
    <RenderProgress project={projectId} />
  ) : (
    <main className="page">
      <h1>Render unavailable</h1>
      <Link to={paths.projects}>Back to projects</Link>
    </main>
  );
}

function RenderProgress({ project }: { project: string }) {
  const { root, production, error, refresh } = useProduction(project);
  const navigate = useNavigate();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);
  const [warning, setWarning] = useState("");
  useEffect(() => {
    let active = true;
    void request<Draft>(`${root}/draft`)
      .then((value) => {
        if (active) setDraft(value);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [root]);
  const run = production?.runs[0];
  const summary = run
    ? runSummary(run.scenes, run.composition_job, run.status)
    : null;
  const titles = Object.fromEntries(
    (draft?.document.storyboard.scenes ?? []).map((scene, i) => [
      scene.id,
      `${i + 1}. ${scene.title}`,
    ]),
  );
  const activeScene =
    run?.status === "running" &&
    Object.entries(run.scenes).find(
      ([, jobs]) => sceneState(jobs) === "rendering",
    );
  const outdated = renderOutdated(production?.project_status, run?.status);
  const text =
    error ||
    warning ||
    (outdated ? OUTDATED_TEXT : "") ||
    (activeScene
      ? `Rendering ${titles[activeScene[0]] ?? activeScene[0]} · ${summary?.done} of ${summary?.total} scenes ready`
      : summary?.text) ||
    (production
      ? production.project_status === "generating"
        ? "Preparing your render…"
        : "No render has started. Open the storyboard and press Render."
      : "Loading render progress…");
  const running = run?.status === "running";
  // "Cancel operation" pauses a render; discarding it returns to the storyboard so the
  // author can change settings (such as quality) and render again.
  const paused =
    run?.status === "cancelled" && production?.project_status === "generating";
  async function discard() {
    if (!run || busy) return;
    setBusy(true);
    setWarning("");
    try {
      await request(`${root}/production/${run.id}/cancel`, "POST");
      void navigate(paths.storyboard(project));
    } catch (reason) {
      setWarning(
        reason instanceof Error
          ? reason.message
          : "Could not discard this render.",
      );
      setBusy(false);
    }
  }
  async function action(path: string) {
    if (busy) return;
    setBusy(true);
    setWarning("");
    try {
      await request(`${root}${path}`, "POST");
      refresh();
    } catch (reason) {
      setWarning(
        reason instanceof Error
          ? reason.message
          : "Could not update this render.",
      );
    } finally {
      setBusy(false);
    }
  }
  const candidate =
    production?.project_status === "final_review"
      ? production.candidates[0]
      : undefined;
  return (
    <div className="render-screen studio-screen">
      <StudioNav active="render" projectId={project} />
      <ProjectBar
        title={draft?.document.page.title || "Video render"}
        meta="Render your video"
        projectId={project}
        activeSection="render"
      />
      <main className="page">
        <section className="upload-page render-page stack">
          <p className="eyebrow">Final video</p>
          <h1>Render</h1>
          <p className="intro">
            Your approved storyboard becomes a video. Progress updates
            automatically.
          </p>
          <LiveStatus
            id="render-status"
            text={text}
            busy={Boolean(running) && !error && !warning}
            error={Boolean(error || warning)}
          />
          {summary && (
            <progress
              max={summary.total || 1}
              value={summary.done}
              aria-label="Scenes ready"
            />
          )}
          <ul className="stack" aria-label="Scene render progress">
            {run &&
              Object.entries(run.scenes).map(([id, jobs]) => {
                const state = sceneState(jobs);
                const done = jobs.filter(
                  (job) => !job || job.status === "succeeded",
                ).length;
                return (
                  <li className="stack" key={id}>
                    <strong>{titles[id] ?? id}</strong>
                    <progress
                      max={jobs.length || 1}
                      value={state === "done" ? jobs.length || 1 : done}
                      aria-label={`${titles[id] ?? id} render progress`}
                    />
                    <p className="status">{SCENE_TEXT[state]}</p>
                    {running && state === "failed" && (
                      <button
                        disabled={busy}
                        onClick={() =>
                          void action(
                            `/production/${run.id}/retry/${encodeURIComponent(id)}`,
                          )
                        }
                      >
                        Retry {titles[id] ?? id}
                      </button>
                    )}
                  </li>
                );
              })}
          </ul>
          {running &&
            run.composition_job &&
            ["failed", "cancelled", "expired"].includes(
              run.composition_job.status,
            ) &&
            Object.keys(run.scenes)[0] && (
              <button
                disabled={busy}
                onClick={() =>
                  void action(
                    `/production/${run.id}/retry/${encodeURIComponent(Object.keys(run.scenes)[0]!)}`,
                  )
                }
              >
                Retry final video
              </button>
            )}
          {candidate && (
            <video
              controls
              preload="metadata"
              src={`${root}/candidates/${candidate.id}/video.mp4`}
              aria-label="Rendered video"
            />
          )}
          {paused && (
            <p role="status">
              This render is paused. Resume it from the top bar, or discard it
              to change the storyboard or render settings.{" "}
              <button disabled={busy} onClick={() => void discard()}>
                Discard render and edit storyboard
              </button>
            </p>
          )}
          <footer className="render-actions">
            <Link to={paths.storyboard(project)}>
              {outdated
                ? "Open storyboard to render again"
                : "Back to storyboard"}
            </Link>
            {(candidate || production?.project_status === "final_review") && (
              <Link className="render-review-link" to={paths.review(project)}>
                Review finished video →
              </Link>
            )}
          </footer>
        </section>
      </main>
    </div>
  );
}
