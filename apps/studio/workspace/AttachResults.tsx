import { useState } from "react";
import type { DraftEditor, EditorState } from "./logic.ts";
import { request } from "./logic.ts";
import { unboundChartScenes } from "./attach-results.ts";

/** Offers to bind existing canonical results to chart scenes that lack them, through
 * an ordinary draft save (preconditions + idempotency key); then reloads the draft. */
export function AttachResults({
  editor,
  state,
}: {
  editor: DraftEditor;
  state: EditorState;
}) {
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const unbound = unboundChartScenes(state.document);
  if (!unbound.length) return status ? <p role="status">{status}</p> : null;
  const idle = state.status === "saved" && !state.conflict;
  return (
    <div className="attach-results" role="group" aria-label="Chart data">
      <p>
        {unbound.length} chart scene{unbound.length === 1 ? "" : "s"} have no
        canonical results attached, so their stills cannot show real CSV values.
      </p>
      <button
        className="secondary"
        disabled={!idle || busy}
        onClick={() => {
          setBusy(true);
          setStatus("Attaching canonical results…");
          request<{ attached: string[] }>(
            `${editor.url}/draft/attach-results`,
            "POST",
            {
              base_revision: state.draft.base_revision,
              expected_version: state.draft.version,
            },
          )
            .then(async (result) => {
              await editor.loadLatest();
              setStatus(
                result.attached.length
                  ? `Attached results to ${result.attached.join(", ")}.`
                  : "No canonical results were available to attach.",
              );
            })
            .catch((error: unknown) =>
              setStatus(
                error instanceof Error
                  ? `Could not attach results: ${error.message}`
                  : "Could not attach results.",
              ),
            )
            .finally(() => setBusy(false));
        }}
      >
        Attach canonical results
      </button>
      {!idle && <small> Wait for the current save to finish.</small>}
      {status && <p role="status">{status}</p>}
    </div>
  );
}
