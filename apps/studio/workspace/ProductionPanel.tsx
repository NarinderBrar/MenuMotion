import { Link, useNavigate } from "react-router";
import { paths } from "../app/routes.ts";
import { useState } from "react";
import { request } from "./logic.ts";
import type { EditorState } from "./logic.ts";
import { canApproveStoryboard } from "./production-status.ts";
import { useNarration } from "./NarrationContext.tsx";
import { useProduction } from "./use-production.ts";
import { VideoDuration } from "./components/VideoDuration.tsx";
import { ReusableAssets } from "./components/ReusableAssets.tsx";

/** Starts production once, then hands progress to the dedicated Render page. */
export function ProductionPanel({ state }: { state: EditorState }) {
  const navigate = useNavigate();
  const pid = state.document.project_id;
  const { root, production, error } = useProduction(pid);
  const [warning, setWarning] = useState("");
  const [busy, setBusy] = useState(false);
  const [timingReady, setTimingReady] = useState(false);
  const [quality, setQuality] = useState<"preview" | "final">("preview");
  const [presentation, setPresentation] = useState<"detailed" | "schematic">(
    "detailed",
  );
  const narration = useNarration();
  const saved = state.status === "saved" && !state.conflict;
  const unavailable =
    production?.scene_outcomes?.filter((outcome) => outcome.render_blocked) ??
    [];
  const visualsReady =
    production?.outcome_draft_version === state.draft.version &&
    unavailable.length === 0;
  // Figure treatments are chosen on Check Inputs; a choice the storyboard cannot honour
  // still blocks rendering, and is changed there.
  const blockedFigures = (
    state.document.storyboard.figure_workflow?.proposals ?? []
  ).filter(
    (proposal) =>
      proposal.readiness !== "ready_for_review" &&
      proposal.readiness !== "excluded" &&
      !(
        proposal.readiness === "treatment_mismatch" &&
        ["animate", "animate_original"].includes(
          proposal.requested_treatment,
        ) &&
        proposal.production.length > 0
      ),
  );
  const figureBlocked = blockedFigures.length > 0;
  const figureLabels = state.document.evidence.items.flatMap((item) =>
    item.kind === "figure" &&
    blockedFigures.some((proposal) => proposal.figure_id === item.id)
      ? [`page ${item.source.page}`]
      : [],
  );
  const approvalAvailable = canApproveStoryboard(production?.project_status);
  const renderUrl = paths.render(pid);
  async function render() {
    if (busy) return;
    setBusy(true);
    setWarning("");
    try {
      await request(`${root}/approve`, "POST", {
        base_revision: state.draft.base_revision,
        expected_version: state.draft.version,
        dirty_unsaved: !saved,
        narration_mode: narration.mode,
        presentation,
        quality,
        ...(narration.artifactId
          ? { voiceover_artifact_id: narration.artifactId }
          : {}),
      });
      void navigate(renderUrl);
    } catch (reason) {
      setWarning(
        reason instanceof Error ? reason.message : "Could not start rendering.",
      );
      setBusy(false);
    }
  }
  return (
    <section aria-label="Production" className="production-section-inline">
      <VideoDuration
        state={state}
        artifactId={narration.artifactId}
        onReady={setTimingReady}
      />
      <ReusableAssets state={state} />
      {approvalAvailable && (
        <label>
          Render quality
          <select
            value={quality}
            disabled={busy}
            onChange={(event) =>
              setQuality(event.target.value as "preview" | "final")
            }
          >
            <option value="preview">Preview (640×360)</option>
            <option value="final">Final (1080p)</option>
          </select>
        </label>
      )}
      {approvalAvailable && (
        <label>
          Presentation
          <select
            value={presentation}
            disabled={busy}
            onChange={(event) =>
              setPresentation(event.target.value as "detailed" | "schematic")
            }
          >
            <option value="detailed">Detailed animation</option>
            <option value="schematic">Storyboard sketch</option>
          </select>
        </label>
      )}
      {approvalAvailable && (
        <button
          type="button"
          className="btn-approve-storyboard-cyan"
          aria-label="Render"
          disabled={
            !saved ||
            figureBlocked ||
            !narration.canApprove ||
            !timingReady ||
            !visualsReady ||
            busy ||
            production?.runs.some((run) => run.status === "running")
          }
          onClick={() => void render()}
        >
          {busy ? "Starting render…" : "Render"}
        </button>
      )}
      {["generating", "final_review"].includes(
        production?.project_status ?? "",
      ) && (
        <Link className="subbar-btn" to={renderUrl}>
          Open render progress
        </Link>
      )}
      {!saved && approvalAvailable && <p>Save local edits before rendering.</p>}
      {approvalAvailable && unavailable.length > 0 && (
        <div role="status">
          <p>Resolve these scene visuals before rendering:</p>
          <ul>
            {unavailable.map((outcome) => (
              <li key={outcome.scene_id}>
                {outcome.scene_id}: {outcome.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {figureBlocked && approvalAvailable && (
        <div role="status">
          <p>
            {blockedFigures.length === 1 ? "A figure needs" : "Figures need"}{" "}
            changes before rendering
            {figureLabels.length > 0 ? ` (${figureLabels.join(", ")})` : ""}.
          </p>
          <ul>
            {blockedFigures.map((figure) => (
              <li key={figure.figure_id}>
                Page {figure.source.page}: {figure.missing_inputs.join(" ")}
              </li>
            ))}
          </ul>
          <p>
            Review figure treatments in{" "}
            <Link to={paths.preferences(pid)}>Preferences</Link>.
          </p>
        </div>
      )}
      {approvalAvailable && !narration.canApprove && (
        <p role="status">{narration.message}</p>
      )}
      {(warning || error) && <p role="alert">{warning || error}</p>}
    </section>
  );
}
