import type { JsonValue } from "../../../packages/spec-types/src/generated.ts";
import type { IntakeStep } from "../app/pages/check-logic.ts";

export interface ChangeTarget {
  surface: "video" | "lab" | "page";
  item: string;
}
export interface WrittenRequest {
  target: ChangeTarget;
  text: string;
  action?: "regenerate";
  presentation?: "manim" | "blender_shaded" | "blender_realistic";
}

export function regenerationRequest(
  target: ChangeTarget,
  text?: string,
): WrittenRequest {
  return {
    target,
    action: "regenerate",
    text:
      text?.trim() ||
      "Regenerate this scene's custom animation. Keep narration, timing and evidence unchanged.",
  };
}
export interface RequestDraft {
  requests_version: number;
  requests: WrittenRequest[];
}
export interface Proposal {
  target: ChangeTarget;
  request: string;
  before: JsonValue;
  after: JsonValue | null;
  error: string | null;
  diff: {
    changes: { path: string; before: JsonValue; after: JsonValue }[];
    truncated: boolean;
  } | null;
}
export interface ChangeBatch {
  id: string;
  state: "pending" | "ready" | "resolved";
  preparation_hash?: string | null;
  /** Live step reported by the host dispatcher while the batch is pending. */
  progress?: { item?: string | null; message: string } | null;
  frozen_revision: number;
  requests: WrittenRequest[];
  proposals: Proposal[];
  direct_diff: Proposal["diff"];
  resolution: { accepted: number[]; revision: number } | null;
}
export function targetKey(target: ChangeTarget): string {
  return JSON.stringify([target.surface, target.item]);
}
export function updateRequest(
  requests: WrittenRequest[],
  target: ChangeTarget,
  text: string,
  action?: "regenerate",
  presentation?: WrittenRequest["presentation"],
): WrittenRequest[] {
  const rest = requests.filter(
    (request) => targetKey(request.target) !== targetKey(target),
  );
  return text.trim()
    ? [
        ...rest,
        {
          target,
          text: text.trim(),
          ...(action ? { action } : {}),
          ...(presentation ? { presentation } : {}),
        },
      ]
    : rest;
}

const REGEN_STEPS = [
  "Queued",
  "AI Code Generation",
  "Preview Render",
  "Visual QA",
];

/**
 * Stepper and live status line for a pending batch, from the step the dispatcher last
 * reported. Pass `item` for one scene's view of a batch that regenerates several.
 * Progress never advances on a timer.
 */
export function regenerationProgress(
  batch: ChangeBatch,
  item?: string,
): { steps: IntakeStep[]; message: string } {
  const scenes = batch.requests
    .filter((r) => r.action === "regenerate")
    .map((r) => r.target.item);
  const progress = batch.progress;
  let active = batch.preparation_hash ? 1 : 0;
  let message = batch.preparation_hash
    ? "Starting on the host dispatcher…"
    : "Queued. Waiting for the host dispatcher to pick up this batch…";
  if (progress && item && progress.item && progress.item !== item) {
    // Another scene in the same batch is being generated right now.
    const finished = scenes.indexOf(item) < scenes.indexOf(progress.item);
    active = finished ? REGEN_STEPS.length : 0;
    message = finished
      ? "Finished. Waiting for the rest of this batch before review."
      : `Waiting for scene ${progress.item} to finish first.`;
  } else if (progress) {
    const text = progress.message.toLowerCase();
    message = progress.message;
    active = /rendering preview|preview render failed/.test(text)
      ? 2
      : /reviewing the preview|visual review asked|accepted on attempt/.test(
            text,
          )
        ? 3
        : 1;
  }
  return {
    message,
    steps: REGEN_STEPS.map((label, index) => ({
      label,
      state: index < active ? "done" : index === active ? "active" : "waiting",
    })),
  };
}
