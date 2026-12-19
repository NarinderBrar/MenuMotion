// Pure formatting and state helpers for the projects page. No React, no DOM.

export const PAGE_SIZE = 20;
export const MAX_ACTIVITY = 50;

export interface ProjectSummary {
  id: string;
  title: string;
  status: string;
  verified_uploads: number;
  pending_uploads: number;
  job_kind?: string | null;
  job_status?: string | null;
  attempt_count: number;
  max_attempts: number;
  intake_status?: string | null;
  planning_message?: string | null;
  resume: { label: string; href: string };
}

export interface DashboardPage {
  projects: ProjectSummary[];
  has_more: boolean;
}

export interface ActivityEvent {
  id: string;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ActivityPage {
  events: ActivityEvent[];
  has_more: boolean;
}

export function isValidProjectId(value: unknown): value is string {
  return typeof value === "string" && /^[0-9a-f-]{36}$/i.test(value);
}

export function humanize(value: string): string {
  return value.replaceAll("_", " ");
}

export function stageText(project: ProjectSummary): string {
  return `Stage: ${humanize(project.status)}`;
}

export function uploadText(project: ProjectSummary): string {
  return `${project.verified_uploads} verified uploads · ${project.pending_uploads} waiting for upload`;
}

export function jobText(project: ProjectSummary): string | null {
  if (!project.job_kind) return null;
  return `${humanize(project.job_kind)}: ${humanize(
    project.job_status ?? "",
  )} · attempt ${project.attempt_count} of ${project.max_attempts}`;
}

export function frozenText(project: ProjectSummary): string | null {
  if (project.intake_status !== "frozen") return null;
  return `Intake frozen. ${
    project.planning_message || "Evidence and planning queued."
  }`;
}

export function eventMessage(event: ActivityEvent): string {
  const payload = event.payload as {
    kind?: unknown;
    status?: unknown;
    attempt?: unknown;
  };
  if (event.type.startsWith("job.")) {
    return `${humanize(String(payload.kind))}: ${humanize(
      String(payload.status),
    )} (attempt ${String(payload.attempt)})`;
  }
  const type = humanize(event.type.replaceAll(".", " "));
  return payload.status ? `${type}: ${humanize(String(payload.status))}` : type;
}

export function eventTime(createdAt: string): string {
  return new Date(createdAt).toLocaleString();
}

export function activityTitleText(title?: string | null): string {
  return `Activity · ${title || "Selected project"}`;
}

export function cardsStatusText(offset: number, count: number): string {
  if (count) {
    return "";
  }
  return offset
    ? "No projects on this page. Use Previous to return."
    : "No projects yet. Drop a ZIP on New project to begin.";
}

export function nextOffset(offset: number): number {
  return offset + PAGE_SIZE;
}

export function previousOffset(offset: number): number {
  return Math.max(0, offset - PAGE_SIZE);
}

export function shouldAcceptEvent(
  event: ActivityEvent,
  cursor: string,
): boolean {
  if (!/^[1-9][0-9]*$/.test(event.id)) return false;
  try {
    return BigInt(event.id) > BigInt(cursor);
  } catch {
    return true;
  }
}

export function mergeEvents(
  current: readonly ActivityEvent[],
  incoming: readonly ActivityEvent[],
  limit = MAX_ACTIVITY,
): ActivityEvent[] {
  const seen = new Set(current.map((event) => event.id));
  const merged = [...current];
  for (const event of incoming) {
    if (seen.has(event.id)) continue;
    seen.add(event.id);
    merged.push(event);
  }
  return merged.slice(-limit);
}

const JOB_NAMES: Record<string, string> = {
  safe_ingest: "Safety check",
  parse_sources: "Reading paper and data",
  render_chunk: "Scene picture",
  render_still: "Scene picture",
  compose_video: "Putting the video together",
  lab_thumbnail: "Lab picture",
  evidence_extraction: "Reading the evidence",
};

/**
 * Author view of the activity: only finished steps, in plain words. Queue churn
 * (queued / leased / retries) stays in the technical log for us.
 */
export function plainEvent(event: ActivityEvent): string | null {
  const payload = event.payload as { kind?: unknown; status?: unknown };
  if (event.type.startsWith("job.")) {
    const status = String(payload.status);
    if (status !== "succeeded" && status !== "failed") return null;
    const name =
      JOB_NAMES[String(payload.kind)] ?? humanize(String(payload.kind));
    return `${name}: ${status === "succeeded" ? "done" : "couldn't finish"}`;
  }
  switch (event.type) {
    case "project.created":
      return "Project created";
    case "project.changed":
      return payload.status
        ? cardStatus({ status: String(payload.status) } as ProjectSummary)
        : null;
    case "intake.frozen":
      return "Round 1 started";
    case "revision.created":
      return "New version saved";
    default:
      // llm.*, previews, uploads and plan bookkeeping stay in the technical log.
      return null;
  }
}

/** Consecutive identical lines (eight "Scene picture: done") collapse to one with a count. */
export function plainActivity(
  events: ActivityEvent[],
): { id: string; text: string; created_at: string }[] {
  const out: { id: string; text: string; created_at: string; count: number }[] =
    [];
  for (const event of events) {
    const text = plainEvent(event);
    if (!text) continue;
    const last = out.at(-1);
    if (last && last.text.replace(/ ×\d+$/, "") === text) {
      last.count += 1;
      last.text = `${text} ×${last.count}`;
      last.created_at = event.created_at;
    } else {
      out.push({ id: event.id, text, created_at: event.created_at, count: 1 });
    }
  }
  return out.map(({ id, text, created_at }) => ({ id, text, created_at }));
}

/** One plain line per card: where the project is, in the author's terms. */
export function cardStatus(project: ProjectSummary): string {
  switch (project.status) {
    case "created":
    case "ingesting":
    case "parsing":
      return "Checking your files…";
    case "needs_input":
      return "Ready for you to start round 1";
    case "planning":
      return "Writing round 1…";
    case "storyboard_review":
      return "Round 1 ready to review";
    case "generating":
    case "producing":
      return "Making the final version…";
    case "final_review":
      return "Final version ready to review";
    case "deleting":
      return "Deleting…";
    default:
      return humanize(project.status);
  }
}
