import { useEffect, useId, useState } from "react";
import type { DraftEditor, EditorState } from "./logic.ts";
import { request } from "./logic.ts";
import { regenerationProgress, targetKey } from "./change-requests.ts";
import {
  STYLE_LABELS,
  styleOf,
  styleRequest,
  type StyleId,
} from "./scene-style.ts";
import type { ChangeTarget } from "./change-requests.ts";
import type { SceneSpec } from "../../../packages/spec-types/src/generated.ts";
import { useChangeBatches } from "./ChangeBatchesContext.tsx";
import { LiveStatus } from "./components/LiveStatus.tsx";
import { ProgressTimeline } from "./components/ProgressTimeline.tsx";
import "./components/scene-inspector.css";

export function ChangeRequests({
  editor,
  state,
  target,
  embedded = false,
}: {
  editor: DraftEditor;
  state: EditorState;
  target: ChangeTarget | null;
  /** Inside the scene's edit card: no collapsible of its own (Video tab). */
  embedded?: boolean;
}) {
  const id = useId();
  const {
    activeBatch: active,
    pending,
    local,
    setLocal,
    busy,
    loaded,
    error,
    perform,
    saveWritten,
    submitChanges,
    stageRegenerate,
    detailed,
  } = useChangeBatches();
  const [accepted, setAccepted] = useState<Record<string, boolean>>({});
  const key = target ? targetKey(target) : "";
  const selectedScene =
    target?.surface === "video"
      ? state.document.storyboard.scenes.find((s) => s.id === target.item)
      : undefined;

  const currentRequest =
    local[key] ??
    pending.requests.find((item) => targetKey(item.target) === key);
  const text =
    local[key]?.text ??
    pending.requests.find((item) => targetKey(item.target) === key)?.text ??
    "";
  const locked =
    busy || !loaded || Boolean(state.conflict) || state.status === "freezing";
  const hasStagedChanges =
    Object.keys(local).length > 0 || pending.requests.length > 0;

  const needsAction = hasStagedChanges || Boolean(active);
  const [open, setOpen] = useState(needsAction);
  useEffect(() => {
    if (needsAction) setOpen(true);
  }, [needsAction]);
  const staged = Object.keys(local).length + pending.requests.length;

  const body = (
    <div className="change-requests-body">
      {target && (
        <div className="field">
          <label htmlFor={id} className="visually-hidden">
            Request for {target.surface} item {target.item}
          </label>
          <textarea
            id={id}
            rows={3}
            maxLength={4000}
            placeholder={
              target.surface === "video"
                ? "Describe what should change in this scene, then Regenerate…"
                : "Describe what should change…"
            }
            disabled={locked || Boolean(active)}
            value={text}
            onChange={(event) =>
              setLocal({
                ...local,
                [key]: {
                  target,
                  text: event.target.value,
                  ...(detailed && target.surface === "video"
                    ? { action: "regenerate" as const }
                    : currentRequest?.action
                      ? { action: currentRequest.action }
                      : {}),
                  ...(currentRequest?.presentation
                    ? { presentation: currentRequest.presentation }
                    : {}),
                },
              })
            }
          />
        </div>
      )}
      {target?.surface === "video" &&
        (() => {
          const scene = state.document.storyboard.scenes.find(
            (item) => item.id === target.item,
          );
          const current = styleOf(scene?.visual?.template);
          const isStaged = local[key]?.action === "regenerate";
          return (
            <div className="field style-switch">
              {/* The AI chooses each scene's renderer (owner, 2026-11-20); the author
                  regenerates, and may ask for a different look in words. */}
              {!detailed && (
                <span>
                  Style:{" "}
                  <strong>{current ? STYLE_LABELS[current] : "Other"}</strong>
                </span>
              )}
              {scene && (
                <button
                  type="button"
                  className={
                    isStaged ? "regen-staged-btn staged" : "regen-staged-btn"
                  }
                  disabled={locked || Boolean(active)}
                  onClick={() => stageRegenerate(target, undefined, text)}
                >
                  {isStaged ? "✓ Regeneration staged" : "Regenerate scene"}
                </button>
              )}
              {isStaged && (
                <p className="scene-muted" role="status">
                  Press <strong>Submit</strong> to send it.
                </p>
              )}
              {!detailed && (
                <label>
                  Change style to{" "}
                  <select
                    value=""
                    disabled={locked || Boolean(active)}
                    onChange={(event) => {
                      const style = event.target.value as StyleId;
                      if (style)
                        setLocal({
                          ...local,
                          [key]: { target, text: styleRequest(style) },
                        });
                    }}
                  >
                    <option value="">Choose…</option>
                    {(Object.keys(STYLE_LABELS) as StyleId[])
                      .filter((style) => style !== current)
                      .map((style) => (
                        <option key={style} value={style}>
                          {STYLE_LABELS[style]}
                        </option>
                      ))}
                  </select>
                </label>
              )}
            </div>
          );
        })()}
      <div className="change-requests-actions">
        <span className="scene-muted">
          {[
            staged > 0
              ? `${staged} ${staged === 1 ? "request" : "requests"}`
              : "",
            state.draft.dirty ? "edits not submitted" : "",
          ]
            .filter(Boolean)
            .join(" · ") || "Edits and requests submit together"}
        </span>
        <button
          type="button"
          className="compact-button"
          title="Save written requests without submitting"
          disabled={locked || Boolean(active)}
          onClick={() =>
            void perform(async () => {
              await saveWritten();
            })
          }
        >
          Save
        </button>
        <button
          type="button"
          className={
            hasStagedChanges ? "compact-button primary" : "compact-button"
          }
          title="Submit direct edits and written requests"
          disabled={locked || Boolean(active)}
          onClick={() => void submitChanges()}
        >
          Submit
        </button>
      </div>
      {/* With a batch open, the error shows under its review button instead. */}
      {error && !active && <p role="alert">{error}</p>}
      {active && (
        <div>
          <h3>Revision {active.frozen_revision} · Review AI changes</h3>
          <details>
            <summary>Submitted direct edits</summary>
            <pre>{JSON.stringify(active.direct_diff, null, 2)}</pre>
          </details>
          <p>
            Direct edits are frozen. Rejecting an AI suggestion keeps its item
            exactly as submitted.
          </p>
          {active.state === "pending" && (
            <div className="active-batch-progress-card" role="status">
              <div className="active-batch-header">
                <span className="active-batch-spinner" aria-hidden="true" />
                <div>
                  <h4 className="active-batch-title">
                    Revision {active.frozen_revision} · Regeneration in progress
                  </h4>
                  <p className="active-batch-subline">
                    {active.requests
                      .filter((r) => r.action === "regenerate")
                      .map((r) => `Scene ${r.target.item}`)
                      .join(", ") || "Batch changes in progress"}
                  </p>
                </div>
              </div>

              <ProgressTimeline steps={regenerationProgress(active).steps} />
              <LiveStatus
                className="check-intake-status active-batch-status"
                text={regenerationProgress(active).message}
                busy
              />
            </div>
          )}
          {active.proposals.map((proposal, index) => (
            <article key={index}>
              <h4>
                {proposal.target.surface} · {proposal.target.item}
              </h4>
              <p>{proposal.request}</p>
              {proposal.target.surface === "video" &&
                (proposal.after as unknown as SceneSpec | null)?.generation
                  ?.preview && (
                  <video
                    controls
                    playsInline
                    preload="metadata"
                    style={{ width: "100%" }}
                    aria-label="Proposed scene animation"
                    src={`${editor.url}/scene-review/by-hash/${encodeURIComponent((proposal.after as unknown as SceneSpec).generation!.preview!.sha256)}`}
                  />
                )}
              {proposal.target.surface === "video" &&
                (proposal.after as unknown as SceneSpec | null)?.generation
                  ?.review_status === "needs_review" && (
                  <p role="status">
                    This animation is available for your review with unresolved
                    QA findings. Review the video and findings before accepting.
                  </p>
                )}
              {proposal.error ? (
                <p role="alert">{proposal.error}</p>
              ) : (
                <>
                  {proposal.diff?.changes.map((change, i) => (
                    <div key={i}>
                      <code>{change.path}</code>
                      <pre>{JSON.stringify(change.before, null, 2)}</pre>
                      <pre>{JSON.stringify(change.after, null, 2)}</pre>
                    </div>
                  ))}
                  {proposal.diff?.truncated && (
                    <p>Diff truncated. Review the complete item below.</p>
                  )}
                  <details>
                    <summary>Complete proposed item</summary>
                    <pre>{JSON.stringify(proposal.after, null, 2)}</pre>
                  </details>
                  {(() => {
                    const isAccepted =
                      accepted[`${active.id}:${index}`] ?? true;
                    return (
                      <div className="proposal-decision-controls">
                        <label className="proposal-decision-label">
                          <input
                            type="checkbox"
                            disabled={locked}
                            checked={isAccepted}
                            onChange={(event) =>
                              setAccepted({
                                ...accepted,
                                [`${active.id}:${index}`]: event.target.checked,
                              })
                            }
                          />{" "}
                          <strong>Accept this change into storyboard</strong>
                        </label>
                        <p className="proposal-decision-hint">
                          {isAccepted
                            ? "✓ This generated animation will replace the scene in your storyboard."
                            : "✕ This change will be discarded; the existing scene will be kept."}
                        </p>
                      </div>
                    );
                  })()}
                </>
              )}
            </article>
          ))}
          {(() => {
            const acceptedCount = active.proposals.filter(
              (p, i) => p.after && (accepted[`${active.id}:${i}`] ?? true),
            ).length;
            return (
              <>
                <button
                  className={
                    active.state !== "pending" && acceptedCount > 0
                      ? "primary cta-apply-decisions"
                      : ""
                  }
                  disabled={locked}
                  onClick={() =>
                    void perform(async () => {
                      await request(
                        `${editor.url}/change-batches/${active.id}/decisions`,
                        "POST",
                        {
                          base_revision: editor.state.draft.base_revision,
                          expected_version: editor.state.draft.version,
                          accepted: active.proposals.flatMap(
                            (proposal, index) =>
                              proposal.after &&
                              (accepted[`${active.id}:${index}`] ?? true)
                                ? [index]
                                : [],
                          ),
                        },
                      );
                    })
                  }
                >
                  {active.state === "pending"
                    ? "Discard pending batch"
                    : acceptedCount > 0
                      ? `Apply ${acceptedCount} accepted change${acceptedCount > 1 ? "s" : ""} to storyboard`
                      : "Reject changes (keep current storyboard)"}
                </button>
                {error && <p role="alert">{error}</p>}
                {active.state !== "pending" && (
                  <p className="muted" style={{ marginTop: "0.4rem" }}>
                    {acceptedCount > 0
                      ? "Applying will update your storyboard draft with the selected generated animation."
                      : "No changes selected. Storyboard will remain unchanged."}
                  </p>
                )}
              </>
            );
          })()}
          {active.state === "pending" && (
            <p className="muted" style={{ marginTop: "0.4rem" }}>
              Need to cancel or resubmit? Click &quot;Discard pending
              batch&quot; above.
            </p>
          )}
        </div>
      )}
    </div>
  );
  if (embedded)
    return (
      <section className="change-requests-embedded" aria-label="Submit changes">
        <span className="scene-field-label">Prompt</span>
        {body}
      </section>
    );
  return (
    <details
      className="scene-more-item change-requests-panel"
      aria-label="Submit changes"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        Change requests
        {staged > 0 && <span className="scene-count">{staged}</span>}
        {active && <span className="scene-chip warn">Review AI changes</span>}
      </summary>
      {body}
    </details>
  );
}
