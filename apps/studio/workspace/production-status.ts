// Plain-language production progress for the author (owner, 2026-11-12: progress per scene).

export type Job = { id: string | null; status: string; error: string | null };

export type SceneState = "done" | "rendering" | "waiting" | "failed";

export function canApproveStoryboard(status: string | undefined): boolean {
  return status === "storyboard_review";
}

/** The newest run is finished or stopped and the storyboard is back in review, so its
 * video (if any) predates the current storyboard (owner, 2026-11-21). */
export function renderOutdated(
  projectStatus: string | undefined,
  runStatus: string | undefined,
): boolean {
  return (
    projectStatus === "storyboard_review" &&
    runStatus !== undefined &&
    runStatus !== "running"
  );
}

export const OUTDATED_TEXT =
  "The storyboard has changed since the last render. To make a new video, open the storyboard and press Render below the video player.";

/** One scene's chunk jobs (null = reused from cache) -> one state. */
export function sceneState(jobs: (Job | null)[]): SceneState {
  const statuses = jobs.map((job) => job?.status ?? "succeeded");
  if (statuses.some((s) => ["failed", "cancelled", "expired"].includes(s)))
    return "failed";
  if (statuses.every((s) => s === "succeeded")) return "done";
  if (statuses.some((s) => s === "leased" || s === "running"))
    return "rendering";
  return "waiting";
}

export const SCENE_TEXT: Record<SceneState, string> = {
  done: "Ready",
  rendering: "Rendering…",
  waiting: "Waiting",
  failed: "Couldn't render",
};

export function runSummary(
  scenes: Record<string, (Job | null)[]>,
  composition: Job | null,
  runStatus: string,
): { done: number; total: number; text: string } {
  const states = Object.values(scenes).map(sceneState);
  const done = states.filter((s) => s === "done").length;
  const total = states.length;
  let text: string;
  if (runStatus === "cancelled") text = "Stopped.";
  else if (states.includes("failed"))
    text = "A scene couldn't be rendered. Try it again below.";
  else if (
    composition?.status === "succeeded" ||
    ["succeeded", "complete"].includes(runStatus)
  )
    text = "Your video is ready.";
  else if (done < total) text = `Rendering scenes: ${done} of ${total} ready`;
  else if (
    composition &&
    ["failed", "cancelled", "expired"].includes(composition.status)
  )
    text = "Final video rendering failed. Try again below.";
  else text = "Rendering final video…";
  return { done, total, text };
}
