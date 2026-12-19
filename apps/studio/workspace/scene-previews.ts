import { useEffect, useState } from "react";
import type { SceneSpec } from "../../../packages/spec-types/src/generated.ts";
import type { EditorState } from "./logic.ts";
import { request } from "./logic.ts";
import { subscribeProjectEvents } from "./project-events.ts";

export type Preview = {
  outcome?: SceneOutcome | null;
  scene_id: string;
  content_hash: string;
  artifact_url: string | null;
  video_url?: string | null;
  status: string;
  reason: string | null;
  evidence_label: string;
};
export type Clip = {
  outcome?: SceneOutcome | null;
  scene_id: string;
  content_hash: string;
  start_s: number;
  end_s: number;
  duration_s: number;
  artifact_url: string | null;
  video_url?: string | null;
  status: string;
  narration: string;
};
export type Previews = {
  previews: Preview[];
  timeline: { duration_s: number; clips: Clip[] };
};

export interface SceneOutcome {
  status: string;
  label: string;
  message: string;
  render_blocked: boolean;
  alternative_available: boolean;
  alternative_selected: boolean;
  requested_renderer: string | null;
  generated_adapter: string | null;
  selected_adapter: string | null;
  selected_template: string | null;
  selected_candidate: number | null;
  static_status: string;
  generation_render_status: string;
  qa_status: string;
}

export function sketchPlaceholder(
  preview?: Pick<Preview, "status" | "reason">,
): {
  message: string;
  pending: boolean;
} {
  if (!preview)
    return { message: "Loading storyboard previews…", pending: true };
  if (["queued", "running"].includes(preview.status))
    return { message: "Preparing this shot’s render preview…", pending: true };
  if (
    [
      "failed",
      "timed_out",
      "cancelled",
      "unsupported",
      "not_generated",
      "missing",
      "invalid",
    ].includes(preview.status)
  )
    return {
      message:
        preview.reason ||
        "This shot’s render preview could not be prepared. Reload the workspace to retry.",
      pending: false,
    };
  return {
    message:
      "No matching storyboard sketch is available for this version of the shot.",
    pending: false,
  };
}

export function clipAt(clips: Clip[], seconds: number): Clip | undefined {
  return (
    clips.find((clip) => seconds >= clip.start_s && seconds < clip.end_s) ??
    (seconds >= (clips.at(-1)?.end_s ?? Infinity) ? clips.at(-1) : undefined)
  );
}

/** Match the saved hash before showing any pixels, including during the debounce window. */
export function currentPreviews(data: Previews, scenes: SceneSpec[]): Previews {
  const previews = scenes.map((scene) => {
    const preview = data.previews.find(
      (item) =>
        item.scene_id === scene.id && item.content_hash === scene.content_hash,
    ) ?? {
      scene_id: scene.id,
      content_hash: scene.content_hash ?? "",
      artifact_url: null,
      evidence_label: scene.evidence_label,
      status: "Waiting for preview",
      reason: null,
    };
    return preview.outcome?.render_blocked
      ? {
          ...preview,
          artifact_url: null,
          video_url: null,
          status: preview.outcome.status,
          reason: preview.outcome.message,
        }
      : preview;
  });
  let start = 0;
  const clips = scenes.map((scene, index) => {
    const duration = scene.narration.end - scene.narration.start;
    const outcome = previews[index]?.outcome;
    const clip = {
      scene_id: scene.id,
      content_hash: scene.content_hash ?? "",
      start_s: start,
      end_s: start + duration,
      duration_s: duration,
      artifact_url: previews[index]?.artifact_url ?? null,
      video_url: previews[index]?.video_url ?? null,
      status: previews[index]?.status ?? "missing",
      narration: scene.narration.text,
      ...(outcome ? { outcome } : {}),
    };
    start += duration;
    return clip;
  });
  return { previews, timeline: { duration_s: start, clips } };
}

/** Only acknowledged autosaves can schedule renders; local edits are never sent here. */
export function useScenePreviews(projectId: string, state: EditorState) {
  const [data, setData] = useState<Previews | null>(null);
  const [error, setError] = useState("");
  const version = state.draft.version;
  const saved = state.status === "saved";
  useEffect(() => {
    if (!saved) return;
    let active = true;
    let running = false;
    let scheduled = false;
    const url = `/v1/projects/${encodeURIComponent(projectId)}/previews`;
    const refresh = async (schedule = false) => {
      if (running || !active || (!schedule && !scheduled)) return;
      if (schedule) scheduled = true;
      running = true;
      try {
        const result = await request<Previews>(
          schedule ? url : `${url}?draft_version=${version}`,
          schedule ? "POST" : "GET",
          schedule ? { draft_version: version } : undefined,
        );
        if (active) {
          setData(result);
          setError("");
        }
      } catch {
        if (active)
          setError(
            "Scene previews unavailable. Reload the workspace to retry.",
          );
      } finally {
        running = false;
      }
    };
    const debounce = window.setTimeout(() => void refresh(true), 500);
    const unsubscribe = subscribeProjectEvents(
      projectId,
      ["scene_preview_ready"],
      () => void refresh(),
    );
    // Recover missed SSE messages and expose terminal queue failures.
    const poll = window.setInterval(() => void refresh(), 3000);
    return () => {
      active = false;
      window.clearTimeout(debounce);
      window.clearInterval(poll);
      unsubscribe();
    };
  }, [projectId, version, saved]);
  // Do not present an old hash as the preview of a pending local edit.
  const current =
    saved && data
      ? currentPreviews(data, state.document.storyboard.scenes)
      : null;
  return { data: current, error };
}
