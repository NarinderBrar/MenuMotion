/** Lab chapter thumbnail state (Tasks 4.7.8–4.7.9), kept free of React for tests. */
import type { ProjectEvent } from "./project-events.ts";

export const LAB_PREVIEW_EVENT = "lab_chapter_preview_ready";

export type ThumbnailStatus =
  | "missing"
  | "pending"
  | "rendered"
  | "failed"
  | "unsupported"
  | "unavailable";

export interface ChapterThumbnail {
  chapter_id: string;
  title: string;
  evidence_label: string;
  content_hash: string;
  artifact_id: string | null;
  status: ThumbnailStatus;
  reason?: string;
  alternative?: string;
}

const HASH = /^sha256:[0-9a-f]{64}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function projectIdFromUrl(projectUrl: string): string | null {
  const match = /\/v1\/projects\/([0-9a-f-]{36})$/.exec(projectUrl);
  const id = match?.[1];
  return id && UUID.test(id) ? id : null;
}

/** Apply a `lab_chapter_preview_ready` event only to the chapter's current hash, so a
 * late event for an older edit never replaces the thumbnail of newer content. */
export function applyPreviewEvent(
  states: ChapterThumbnail[],
  event: ProjectEvent,
): ChapterThumbnail[] {
  if (event.type !== LAB_PREVIEW_EVENT) return states;
  const { chapter_id, content_hash, artifact_id, status } = event.payload;
  if (
    typeof chapter_id !== "string" ||
    typeof content_hash !== "string" ||
    !HASH.test(content_hash) ||
    (status !== "rendered" && status !== "unsupported") ||
    (status === "rendered" &&
      (typeof artifact_id !== "string" || !UUID.test(artifact_id)))
  )
    return states;
  let changed = false;
  const next = states.map((state) => {
    if (
      state.chapter_id !== chapter_id ||
      state.content_hash !== content_hash ||
      state.status === status
    )
      return state;
    changed = true;
    return {
      ...state,
      status,
      artifact_id: status === "rendered" ? (artifact_id as string) : null,
    } as ChapterThumbnail;
  });
  return changed ? next : states;
}

/** The chapter an unsupported placeholder links to: the first chapter that has a
 * rendered or renderable chart (the planner's alternative is a data explorer chart). */
export function alternativeChapter(
  states: ChapterThumbnail[],
  from: string,
): string | null {
  return (
    states.find(
      (state) =>
        state.chapter_id !== from &&
        state.status !== "unsupported" &&
        state.status !== "unavailable",
    )?.chapter_id ?? null
  );
}

export function thumbnailUrl(projectUrl: string, artifactId: string): string {
  return `${projectUrl}/lab-previews/${encodeURIComponent(artifactId)}/image`;
}

export const LABEL_TEXT: Record<string, string> = {
  recorded_data: "Recorded data",
  model_output: "Model output",
  illustration: "Illustration",
  ai_illustration: "AI illustration",
};

export function statusText(state: ChapterThumbnail): string {
  switch (state.status) {
    case "rendered":
      return "Thumbnail from the lab";
    case "pending":
    case "missing":
      return "Rendering thumbnail…";
    case "failed":
      return "Thumbnail failed. It will retry on the next save.";
    case "unavailable":
      return state.reason || "Canonical results are missing for this chart.";
    case "unsupported":
      return state.reason || "No lab chart can build this chapter.";
  }
}
