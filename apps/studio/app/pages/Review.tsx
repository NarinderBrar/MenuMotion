import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { StudioScreen } from "../StudioScreen.tsx";
import { ProjectBar } from "../../workspace/components/StudioNav.tsx";
import { ApiError, request } from "../api.ts";
import {
  canApprove,
  clock,
  reviewSummary,
  type FinalReview,
} from "./review-logic.ts";
import { ReleasePanel } from "./ReleasePanel.tsx";
import { ReviewOutputs } from "./ReviewOutputs.tsx";
import "./review.css";

const LABELS: Record<string, string> = {
  recorded_data: "Recorded data",
  model_output: "Model output",
  illustration: "Illustration",
  ai_illustration: "AI illustration",
};

/** Final review: watch the finished video, accept each scene, then approve. */
export function ReviewPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { projectId = "" } = useParams();
  const root = `/v1/projects/${encodeURIComponent(projectId)}`;
  const [review, setReview] = useState<FinalReview | null>(null);
  const [title, setTitle] = useState("");
  const [comments, setComments] = useState<Record<string, string>>({});
  const [redo, setRedo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const isPublish = location.hash === "#publish";
  const activeSection = isPublish ? "publish" : "review";

  useEffect(() => {
    if (location.hash === "#publish" && review) {
      const el = document.getElementById("publish");
      if (el) el.scrollIntoView({ behavior: "smooth" });
    }
  }, [location.hash, review]);

  useEffect(() => {
    void request<{ title: string }>(root)
      .then((project) => setTitle(project.title))
      .catch(() => undefined);
    void request<FinalReview>(`${root}/final-review`)
      .then(setReview)
      .catch((reason: unknown) =>
        setError(
          reason instanceof ApiError && typeof reason.detail === "string"
            ? reason.detail
            : "Could not load the final review.",
        ),
      );
  }, [root]);

  async function act(path: string, body: unknown = {}) {
    setBusy(true);
    setError("");
    try {
      setReview(await request<FinalReview>(`${root}${path}`, "POST", body));
    } catch (reason) {
      setError(
        reason instanceof ApiError && typeof reason.detail === "string"
          ? reason.detail
          : "That did not work. Try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function redoScene(sceneId: string) {
    setBusy(true);
    try {
      const result = await request<{ workspace_url: string }>(
        `${root}/final-review/scenes/${encodeURIComponent(sceneId)}/redo`,
        "POST",
        {},
      );
      void navigate(result.workspace_url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setBusy(false);
    }
  }

  if (error && !review)
    return (
      <StudioScreen active={activeSection} projectId={projectId}>
        <ProjectBar
          title={title || "Final review"}
          meta="Review your finished video"
          projectId={projectId}
          activeSection={activeSection}
        />
        <main className="page review-main">
          <section className="review-page stack">
            <div className="review-page-header">
              <p className="eyebrow">FINAL REVIEW</p>
              <h1>Final review</h1>
            </div>
            <p role="alert" className="review-alert">
              {error}
            </p>
          </section>
        </main>
      </StudioScreen>
    );

  if (!review)
    return (
      <StudioScreen active={activeSection} projectId={projectId}>
        <ProjectBar
          title={title || "Final review"}
          meta="Review your finished video"
          projectId={projectId}
          activeSection={activeSection}
        />
        <main className="page review-main">
          <section className="review-page stack">
            <div className="review-page-header">
              <p className="eyebrow">FINAL REVIEW</p>
              <h1>Loading the finished video…</h1>
            </div>
          </section>
        </main>
      </StudioScreen>
    );

  const locked = busy || review.project_status !== "final_review";
  return (
    <StudioScreen active={activeSection} projectId={projectId}>
      <ProjectBar
        title={title || "Your finished video"}
        meta={
          isPublish
            ? "Publish · Manage releases and live versions"
            : "Final review · Watch the video, accept scenes, and publish"
        }
        projectId={projectId}
        activeSection={activeSection}
      />
      <main className="page review-main">
        <section className="review-page stack">
          <div className="review-page-header">
            <p className="eyebrow">FINAL REVIEW</p>
            <h1>{title || "Your finished video"}</h1>
            <p className="intro">
              Watch the finished video, accept each scene, and publish the final
              version.
            </p>
          </div>
          <div className="review-player">
            <video
              controls
              preload="metadata"
              src={review.candidate.video_url}
            />
            {review.candidate.ai_voice && (
              <p className="muted">Narrated with an AI voice.</p>
            )}
          </div>
          <ReviewOutputs root={root} revision={review.candidate.revision} />
          <div className="review-summary-card">
            <p className="review-summary" role="status">
              {reviewSummary(review)}
            </p>
          </div>
          {error && (
            <p role="alert" className="review-alert">
              {error}
            </p>
          )}
          {review.blocking_issues.length > 0 && (
            <ul className="review-problems">
              {review.blocking_issues.map((issue) => (
                <li key={issue.code}>{issue.message}</li>
              ))}
            </ul>
          )}
          <h2 className="review-section-title">Scene approvals</h2>
          <ol className="review-scenes">
            {review.scenes.map((scene, index) => (
              <li
                key={scene.id}
                className={scene.accepted ? "accepted" : undefined}
              >
                <div className="review-scene-head">
                  <strong>
                    {index + 1}. {scene.title}
                  </strong>
                  <span className="muted">
                    {clock(scene.start)}–{clock(scene.end)} ·{" "}
                    {LABELS[scene.evidence_label] ?? scene.evidence_label}
                  </span>
                </div>
                <details>
                  <summary>Narration</summary>
                  <p>{scene.narration}</p>
                </details>
                {scene.accepted ? (
                  <p className="review-accepted">
                    ✓ Accepted by {scene.accepted_by}
                    {scene.comment ? ` · “${scene.comment}”` : ""}{" "}
                    <button
                      type="button"
                      className="link-like"
                      disabled={locked}
                      onClick={() =>
                        void act(
                          `/final-review/scenes/${encodeURIComponent(scene.id)}/unaccept`,
                        )
                      }
                    >
                      Undo
                    </button>
                  </p>
                ) : (
                  <div className="review-actions">
                    <input
                      aria-label={`Comment on scene ${index + 1} (optional)`}
                      placeholder="Comment (optional)"
                      maxLength={2000}
                      value={comments[scene.id] ?? ""}
                      disabled={locked}
                      onChange={(event) =>
                        setComments({
                          ...comments,
                          [scene.id]: event.target.value,
                        })
                      }
                    />
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() =>
                        void act(
                          `/final-review/scenes/${encodeURIComponent(scene.id)}/accept`,
                          { comment: comments[scene.id] ?? "" },
                        )
                      }
                    >
                      Accept
                    </button>
                    {redo === scene.id ? (
                      <span className="review-redo-confirm">
                        Change this scene in the storyboard? Only it is made
                        again.
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void redoScene(scene.id)}
                        >
                          Yes, redo
                        </button>
                        <button type="button" onClick={() => setRedo(null)}>
                          Cancel
                        </button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="link-like"
                        disabled={locked}
                        onClick={() => setRedo(scene.id)}
                      >
                        Redo this scene
                      </button>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ol>
          <div className="review-final">
            {review.candidate.quality === "preview" && review.scenes[0] && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void redoScene(review.scenes[0]!.id)}
              >
                Open storyboard for final render
              </button>
            )}
            <button
              type="submit"
              disabled={busy || !canApprove(review)}
              onClick={() => void act("/final-review/approve")}
            >
              Approve the final version
            </button>
          </div>
          <ReleasePanel root={root} approved={review.final_approval !== null} />
        </section>
      </main>
    </StudioScreen>
  );
}
