/** Shared subscription to a project's durable event stream (SSE, `activity` events).
 *
 * Wave-4 contract: preview lanes publish `scene_preview_ready` (4.5) and
 * `lab_chapter_preview_ready` (4.7.8) rows in `project_events`; the workspace listens
 * here and filters by type. Without EventSource the caller simply gets no live updates
 * and should rely on its initial fetch. */

export type ProjectEvent = {
  id: string;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
};

type Source = Pick<EventSource, "addEventListener" | "close">;
type SourceFactory = (url: string) => Source;

export function parseProjectEvent(raw: string): ProjectEvent | null {
  try {
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null) return null;
    const event = value as Record<string, unknown>;
    if (
      typeof event.id !== "string" ||
      typeof event.type !== "string" ||
      typeof event.payload !== "object" ||
      event.payload === null ||
      Array.isArray(event.payload)
    )
      return null;
    return {
      id: event.id,
      type: event.type,
      payload: event.payload as Record<string, unknown>,
      created_at: typeof event.created_at === "string" ? event.created_at : "",
    };
  } catch {
    return null;
  }
}

/** Subscribe to events of the given types; returns an unsubscribe function. */
export function subscribeProjectEvents(
  projectId: string,
  types: readonly string[],
  onEvent: (event: ProjectEvent) => void,
  after = "0",
  factory: SourceFactory | null = typeof EventSource === "function"
    ? (url) => new EventSource(url)
    : null,
): () => void {
  if (!factory) return () => undefined;
  const wanted = new Set(types);
  const source = factory(
    `/v1/projects/${encodeURIComponent(projectId)}/events/stream?after=${encodeURIComponent(after)}`,
  );
  source.addEventListener("activity", (message) => {
    const event = parseProjectEvent((message as MessageEvent<string>).data);
    if (event && wanted.has(event.type)) onEvent(event);
  });
  return () => source.close();
}
