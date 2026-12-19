import type { IntakeStep, PlanningRequest } from "../app/pages/check-logic.ts";

const TASKS = [
  "Review evidence",
  "Create storyboard",
  "Check storyboard",
  "Save draft",
];

/** Match the stages reported by the planner; progress never advances on a timer. */
export function storyboardProgress(planning?: PlanningRequest) {
  const message =
    planning?.failure?.message ||
    planning?.message ||
    "Waiting for storyboard creation to start…";
  let active = 0;
  if (
    /^(Planning selected outputs|Inspecting paper figures|Selecting key topics|Writing video scene|Planning interactive lab|Writing research page)/i.test(
      message,
    )
  )
    active = 1;
  if (
    /^(Checking storyboard|Shortening on-screen|Fixing scenes)/i.test(message)
  )
    active = 2;
  if (/^Saving storyboard draft/i.test(message)) active = 3;
  if (planning?.failure?.stage) {
    active =
      {
        evidence: 0,
        figure_analysis: 1,
        key_topics: 1,
        scenes: 1,
        lab: 1,
        page: 1,
        checks: 2,
      }[planning.failure.stage] ?? 0;
  }
  const done = planning?.status === "succeeded";
  const failed = ["failed", "cancelled", "not_started"].includes(
    planning?.status ?? "",
  );
  const steps: IntakeStep[] = TASKS.map((label, index) => ({
    label,
    state:
      done || index < active
        ? "done"
        : index === active
          ? failed
            ? "failed"
            : "active"
          : "waiting",
  }));
  // The dispatcher pre-counts evidence batches and reports "batch N of M".
  const counted = !done && !failed && message.match(/batch (\d+) of (\d+)/i);
  const batches =
    counted && Number(counted[2]) > 0
      ? {
          completed: Math.min(Number(counted[1]), Number(counted[2])),
          total: Number(counted[2]),
        }
      : null;
  return {
    steps,
    failed,
    batches,
    percentage: done ? 100 : (planning?.progress?.percentage ?? null),
    message: done ? "Opening your storyboard…" : message,
  };
}

export function storyboardTimeEstimate(planning?: PlanningRequest): string {
  if (planning?.status === "succeeded") return "Draft ready";
  if (planning?.status === "queued") return "Waiting to start";
  if (planning?.progress?.over_estimate)
    return "Taking longer than estimated. Still working…";
  const seconds = planning?.progress?.remaining_seconds;
  if (seconds == null) return "Estimating time remaining…";
  // A range communicates uncertainty; a model call has no reliable countdown.
  const lower = Math.max(1, Math.floor((seconds * 0.75) / 60));
  const upper = Math.max(1, Math.ceil((seconds * 1.5) / 60));
  if (seconds * 1.5 < 60) return "Estimated time left: under a minute";
  return `Estimated time left: ${lower === upper ? upper : `${lower}–${upper}`} min`;
}
