import { useEffect, useState } from "react";
import { request } from "./logic.ts";
import { useNarration } from "./NarrationContext.tsx";

const MODES = {
  ai: "AI voice",
  uploaded: "Your own recording",
  silent: "Captions only (silent)",
} as const;

/**
 * The storyboard's narration status. Mode and voice are chosen on Preferences (owner,
 * 2026-11-20); the AI voice is made automatically after planning and after narration
 * edits, so this panel only reports progress and offers a retry when making it failed.
 */
export function VoicePanel({ root }: { root: string }) {
  const narration = useNarration();
  const [labels, setLabels] = useState<Record<string, string>>({});
  useEffect(() => {
    let active = true;
    void request<{ voices: { id: string; label: string }[] }>("/v1/ai-voices")
      .then((value) => {
        if (active)
          setLabels(
            Object.fromEntries(value.voices.map((v) => [v.id, v.label])),
          );
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [root]);
  // Retry only when the automatic voice is not on its way: it failed, or a saved edit
  // left no matching voice.
  const retry =
    narration.mode === "ai" && !narration.working && !narration.ready;
  return (
    <section className="voice-panel" aria-label="Storyboard narration">
      <h3>Storyboard narration</h3>
      <p>
        {MODES[narration.mode]}
        {narration.mode === "ai" && narration.choice
          ? ` · ${labels[narration.choice] ?? narration.choice}`
          : ""}
      </p>
      <p role="status">{narration.message}</p>
      {narration.error && <p role="alert">{narration.error}</p>}
      {retry && (
        <button
          type="button"
          disabled={narration.working}
          onClick={() => void narration.make()}
        >
          {narration.aiVoice ? "Make the AI voice again" : "Make the AI voice"}
        </button>
      )}
      {narration.mode === "ai" &&
        narration.aiVoice?.warnings.map((warning) => (
          <p key={warning.scene_id}>{warning.message}</p>
        ))}
      <p className="muted">
        Mode and voice come from Preferences. The same audio plays with the
        storyboard and is used when you render.
      </p>
    </section>
  );
}
