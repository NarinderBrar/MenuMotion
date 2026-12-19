import { useEffect, useState } from "react";
import { request, type EditorState } from "../logic.ts";
import "./video-duration.css";

interface DurationStatus {
  target_seconds: number | null;
  resolution_id: number | null;
  video_text: string;
  planned_seconds: number;
  composition_seconds: number | null;
  narration_end_seconds: number | null;
  tolerance_seconds: number | null;
  problems: string[];
  ready: boolean;
  editable: boolean;
  draft_version: number;
  base_revision: number;
}

interface VideoDurationProps {
  state: EditorState;
  artifactId: string | null;
  onReady: (ready: boolean) => void;
}

const seconds = (value: number | null) =>
  value === null ? "Unavailable" : `${Number(value.toFixed(2))} s`;

export function VideoDuration({
  state,
  artifactId,
  onReady,
}: VideoDurationProps) {
  const root = `/v1/projects/${encodeURIComponent(state.document.project_id)}/video-duration`;
  const [report, setReport] = useState<DurationStatus | null>(null);
  const [error, setError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState("");
  const [text, setText] = useState("");
  const [resolutionId, setResolutionId] = useState<number | null>(null);
  const [refresh, setRefresh] = useState(0);
  const saved = state.status === "saved" && !state.conflict;

  useEffect(() => {
    let active = true;
    let pending = false;
    onReady(false);
    async function load() {
      if (pending) return;
      pending = true;
      try {
        const query = artifactId
          ? `?voiceover_artifact_id=${encodeURIComponent(artifactId)}`
          : "";
        const value = await request<DurationStatus>(root + query);
        if (active) {
          setReport(value);
          setError("");
          onReady(
            value.ready &&
              value.draft_version === state.draft.version &&
              !editing &&
              !busy,
          );
        }
      } catch (reason) {
        if (active) {
          setError(
            reason instanceof Error ? reason.message : "Timing is unavailable.",
          );
          onReady(false);
        }
      } finally {
        pending = false;
      }
    }
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [root, artifactId, state.draft.version, refresh, onReady, editing, busy]);

  async function save() {
    if (!report || busy || !saved) return;
    setBusy(true);
    setSaveError("");
    try {
      await request(root, "PUT", {
        base_revision: state.draft.base_revision,
        expected_version: state.draft.version,
        expected_resolution_id: resolutionId,
        target_seconds: Number(target),
        video_text: text,
      });
      onReady(false);
      setEditing(false);
      setRefresh((value) => value + 1);
    } catch (reason) {
      setSaveError(
        reason instanceof Error ? reason.message : "Could not save duration.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="video-duration-panel">
      <summary>
        Video duration · {report ? seconds(report.target_seconds) : "Loading…"}
        {report?.problems.length ? " · Needs attention" : ""}
      </summary>
      {report && (
        <>
          <dl>
            <dt>Selected total</dt>
            <dd>{seconds(report.target_seconds)}</dd>
            <dt>Current scenes</dt>
            <dd>{seconds(report.planned_seconds)}</dd>
            <dt>Composition timeline</dt>
            <dd>{seconds(report.composition_seconds)}</dd>
            <dt>Measured narration end</dt>
            <dd>{seconds(report.narration_end_seconds)}</dd>
          </dl>
          <p>
            Allowed timing difference: ±{seconds(report.tolerance_seconds)}.
            Transitions are included in scene time.
          </p>
          {report.problems.length > 0 && (
            <ul role="status">
              {report.problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          )}
          {!artifactId && (
            <p>
              Narration measurements appear after you choose a recording or the
              AI voice is ready.
            </p>
          )}
          {report.editable && !editing && (
            <button
              type="button"
              disabled={!saved}
              onClick={() => {
                setTarget(report.target_seconds?.toString() ?? "");
                setText(report.video_text);
                setResolutionId(report.resolution_id);
                setSaveError("");
                onReady(false);
                setEditing(true);
              }}
            >
              Resolve or change duration
            </button>
          )}
          {editing && (
            <fieldset disabled={busy || !saved}>
              <legend>Choose the video duration</legend>
              <label>
                Selected total (seconds)
                <input
                  type="number"
                  min={60}
                  max={480}
                  step={1}
                  value={target}
                  onChange={(event) => setTarget(event.target.value)}
                />
              </label>
              <label>
                Video instructions
                <textarea
                  rows={6}
                  maxLength={50000}
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                />
              </label>
              <p>
                Make the written total agree with your selection. Saving records
                your choice; edit scene timing separately. Existing scenes and
                history are retained.
              </p>
              <button
                type="button"
                disabled={!target || !text.trim()}
                onClick={() => void save()}
              >
                {busy ? "Saving…" : "Save duration"}
              </button>
              <button type="button" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </fieldset>
          )}
        </>
      )}
      {(saveError || error) && <p role="alert">{saveError || error}</p>}
    </details>
  );
}
