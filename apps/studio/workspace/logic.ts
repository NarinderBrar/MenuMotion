import type {
  Issue,
  ProjectSpec,
  SceneSpec,
  StoryboardSpec,
} from "../../../packages/spec-types/src/generated.ts";
import type { BoundSketch } from "./motion-sketch.ts";

export type { Issue, ProjectSpec, SceneSpec };
export interface Draft {
  version: number;
  base_revision: number;
  current_revision: number;
  document: ProjectSpec;
  dirty: boolean;
  stale: boolean;
}
export interface Plan {
  production_style?: "basic" | "detailed";
  figure_choices?: Record<
    string,
    import("../app/pages/check-logic.ts").FigureTreatment
  >;
  figure_images?: Record<string, string>;
  animatic?: { fps: number; scenes: BoundSketch[] };
  outputs?: { video: boolean; lab: boolean; page: boolean };
  plan_run_id: string;
  revision: number;
  approved: false;
  blocking: boolean;
  issues: Issue[];
  project_issues: Issue[];
  key_topics: {
    id: string;
    title: string;
    kind: string;
    dataset_ids: string[];
    claim_ids: string[];
  }[];
  simulation: { supported: boolean; missing_requirements: string[] };
  source_review?: import("./source-review.ts").SourceReview | null;
  created_at: string;
  prompt_version: string;
  catalog_digest: string;
}
export type Patch = Partial<Pick<ProjectSpec, "storyboard" | "lab" | "page">>;
export const editableKeys = ["storyboard", "lab", "page"] as const;
const equal = (a: unknown, b: unknown) =>
  JSON.stringify(a) === JSON.stringify(b);

export function buildPatch(before: ProjectSpec, after: ProjectSpec): Patch {
  const patch: Patch = {};
  for (const key of editableKeys) {
    if (!equal(before[key], after[key]))
      Object.assign(patch, { [key]: after[key] });
  }
  return patch;
}

export function newScene(id: string): SceneSpec {
  return {
    id,
    title: "New scene",
    evidence_label: "illustration",
    narration: { source: "script", text: "", start: 0, end: 5 },
    visual: null,
    sources: [],
    unresolved: [
      {
        code: "unsupported_visual",
        severity: "error",
        message: "This new scene needs a supported visual before approval.",
        field_path: `storyboard.scenes.${id}.visual`,
      },
    ],
  };
}

export function retime(scenes: SceneSpec[]): StoryboardSpec["scenes"] {
  if (!scenes.length) throw new Error("A storyboard needs at least one scene.");
  let start = 0;
  return scenes.map((scene) => {
    const duration = scene.narration.end - scene.narration.start;
    if (!Number.isFinite(duration) || duration <= 0)
      throw new Error("Duration must be positive.");
    const end = start + duration;
    const result = { ...scene, narration: { ...scene.narration, start, end } };
    start = end;
    return result;
  }) as StoryboardSpec["scenes"];
}

export function reorder(
  scenes: SceneSpec[],
  from: number,
  to: number,
): StoryboardSpec["scenes"] {
  if (
    !Number.isInteger(from) ||
    !Number.isInteger(to) ||
    from < 0 ||
    to < 0 ||
    from >= scenes.length ||
    to >= scenes.length
  )
    throw new Error("Invalid scene position.");
  const result = [...scenes];
  const [moved] = result.splice(from, 1);
  result.splice(to, 0, moved!);
  return retime(result);
}

export function blockingIssues(
  document: ProjectSpec,
  plan: Plan | null,
): Issue[] {
  const issues = [
    ...(plan?.issues ?? []),
    ...(plan?.project_issues ?? []),
    ...(document.evidence.unresolved ?? []),
    ...document.storyboard.scenes.flatMap((scene) => scene.unresolved ?? []),
    ...(document.lab?.chapters.flatMap((chapter) => chapter.unresolved ?? []) ??
      []),
  ];
  const seen = new Set<string>();
  return issues.filter((issue) => {
    if (issue.severity !== "error" && issue.severity !== "critical")
      return false;
    const key = JSON.stringify(issue);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export interface Conflict {
  message: string;
  current: Draft | null;
  diff: unknown;
}
export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : `Request failed (${status}).`);
    this.status = status;
    this.detail = detail;
  }
}
export function conflictFrom(error: unknown): Conflict | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const detail =
    error.detail && typeof error.detail === "object"
      ? (error.detail as Partial<Conflict>)
      : {};
  return {
    message:
      detail.message ??
      "The draft changed on the server. Load latest before continuing.",
    current: detail.current ?? null,
    diff: detail.diff ?? null,
  };
}

export async function request<T>(
  url: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch(url, {
    method,
    cache: "no-store",
    ...(method !== "GET"
      ? {
          headers: {
            "Content-Type": "application/json",
            "X-MenuMotion-Local-Request": "1",
            "Idempotency-Key": crypto.randomUUID(),
          },
          body: JSON.stringify(body),
        }
      : {}),
  });
  const payload: unknown = await response.json();
  if (!response.ok)
    throw new ApiError(
      response.status,
      (payload as { detail?: unknown }).detail ?? payload,
    );
  return payload as T;
}

type Transport = <T>(
  url: string,
  method?: string,
  body?: unknown,
) => Promise<T>;
export interface EditorState {
  draft: Draft;
  document: ProjectSpec;
  status: "saved" | "pending" | "saving" | "conflict" | "error" | "freezing";
  error: string;
  conflict: Conflict | null;
}

/** One in-flight mutation, with edits made during a save preserved for the next PATCH. */
export class DraftEditor {
  state: EditorState;
  url: string;
  transport: Transport;
  notify: (state: EditorState) => void;
  timer: ReturnType<typeof setTimeout> | undefined;
  running: Promise<void> | null = null;
  disposed = false;
  loadingLatest = false;
  constructor(
    url: string,
    draft: Draft,
    notify: (state: EditorState) => void,
    transport: Transport = request,
  ) {
    this.url = url;
    this.transport = transport;
    this.notify = notify;
    this.state = {
      draft,
      document: draft.document,
      status: draft.stale ? "conflict" : "saved",
      error: "",
      conflict: draft.stale
        ? {
            message:
              "This draft is based on an older revision. Load latest to continue.",
            current: draft,
            diff: null,
          }
        : null,
    };
  }
  publish(change: Partial<EditorState>) {
    this.state = { ...this.state, ...change };
    if (!this.disposed) this.notify(this.state);
  }
  edit(document: ProjectSpec) {
    if (this.state.conflict || this.state.status === "freezing") return;
    this.publish({
      document,
      status: this.running ? "saving" : "pending",
      error: "",
    });
    this.schedule();
  }
  schedule() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      void this.save();
    }, 800);
  }
  async save(): Promise<void> {
    clearTimeout(this.timer);
    if (this.running) return this.running;
    if (
      this.state.conflict ||
      this.state.status === "freezing" ||
      this.disposed
    )
      return;
    this.running = this.drain();
    try {
      await this.running;
    } finally {
      this.running = null;
    }
  }
  async drain() {
    while (!this.disposed && !this.state.conflict) {
      const submitted = this.state.document;
      const patch = buildPatch(this.state.draft.document, submitted);
      if (!Object.keys(patch).length) {
        this.publish({ status: "saved", error: "" });
        return;
      }
      this.publish({ status: "saving", error: "" });
      try {
        const draft = await this.transport<Draft>(
          `${this.url}/draft`,
          "PATCH",
          {
            base_revision: this.state.draft.base_revision,
            expected_version: this.state.draft.version,
            patch,
          },
        );
        // Adopt server hashes and metadata, preserving only changes made while awaiting this response.
        const pending = buildPatch(submitted, this.state.document);
        this.publish({ draft, document: { ...draft.document, ...pending } });
      } catch (error) {
        clearTimeout(this.timer);
        const conflict = conflictFrom(error);
        this.publish({
          status: conflict ? "conflict" : "error",
          conflict,
          error:
            error instanceof Error ? error.message : "Save failed. Try again.",
        });
        return;
      }
    }
  }
  async loadLatest() {
    if (this.loadingLatest || this.disposed) return;
    this.loadingLatest = true;
    clearTimeout(this.timer);
    try {
      const draft = await this.transport<Draft>(`${this.url}/draft`);
      this.publish({
        draft,
        document: draft.document,
        conflict: draft.stale
          ? {
              message:
                "The server draft is still stale. Reconciliation is required before editing.",
              current: draft,
              diff: this.state.conflict?.diff ?? null,
            }
          : null,
        status: draft.stale ? "conflict" : "saved",
        error: "",
      });
    } catch (error) {
      this.publish({
        status: this.state.conflict ? "conflict" : "error",
        error:
          error instanceof Error ? error.message : "Could not load latest.",
      });
    } finally {
      this.loadingLatest = false;
    }
  }
  async freeze() {
    await this.save();
    if (this.disposed || this.state.status !== "saved") return;
    this.publish({ status: "freezing" });
    try {
      await this.transport(`${this.url}/revisions`, "POST", {
        base_revision: this.state.draft.base_revision,
        expected_version: this.state.draft.version,
      });
      await this.loadLatest();
    } catch (error) {
      const conflict = conflictFrom(error);
      this.publish({
        status: conflict ? "conflict" : "error",
        conflict,
        error:
          error instanceof Error ? error.message : "Could not save revision.",
      });
    }
  }
  dispose() {
    this.disposed = true;
    clearTimeout(this.timer);
  }
}
