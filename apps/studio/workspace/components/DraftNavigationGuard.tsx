import { useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router";
import type { DraftEditor } from "../logic.ts";

/** Drain pending saves before SPA navigation; keep failed/conflicted edits reviewable. */
export function DraftNavigationGuard({ editor }: { editor: DraftEditor }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [saving, setSaving] = useState(false);
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      editor.state.status !== "saved" &&
      currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    let cancelled = false;
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    setSaving(true);
    void editor.save().then(() => {
      if (cancelled) return;
      setSaving(false);
      if (editor.state.status === "saved" && !editor.state.conflict)
        blocker.proceed();
    });
    return () => {
      cancelled = true;
      element?.close();
    };
  }, [blocker, editor]);

  async function retry() {
    if (blocker.state !== "blocked" || saving) return;
    setSaving(true);
    await editor.save();
    setSaving(false);
    if (editor.state.status === "saved" && !editor.state.conflict)
      blocker.proceed();
  }
  return (
    <dialog
      ref={dialog}
      className="draft-navigation-dialog"
      aria-labelledby="draft-navigation-title"
      onCancel={(event) => {
        event.preventDefault();
        if (blocker.state === "blocked") blocker.reset();
      }}
    >
      <h2 id="draft-navigation-title">
        {saving ? "Saving your draft…" : "Your draft needs attention"}
      </h2>
      <p role="status">
        {saving
          ? "Your changes will be saved before you leave."
          : editor.state.error ||
            "Resolve the draft conflict or finish saving before leaving."}
      </p>
      {blocker.state === "blocked" && (
        <div className="actions">
          <button type="button" onClick={() => blocker.reset()}>
            Stay in storyboard
          </button>
          {!saving &&
            !editor.state.conflict &&
            editor.state.status !== "freezing" && (
              <button type="button" onClick={() => void retry()}>
                Retry save and leave
              </button>
            )}
          <button
            type="button"
            className="secondary"
            disabled={saving}
            onClick={() => blocker.proceed()}
          >
            Leave without saving
          </button>
        </div>
      )}
    </dialog>
  );
}
