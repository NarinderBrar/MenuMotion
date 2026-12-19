import type { Preferences } from "./upload-logic.ts";
// Pure logic for the check / intake screen. No React dependencies.

export interface IntakeIssue {
  code: string;
  field: string;
  message: string;
  blocking: boolean;
}

export interface FileColumnStats {
  type: string;
  null_count: number;
  min?: number | string | null;
  max?: number | string | null;
  unit?: string | null;
}

export interface RoleSuggestion {
  status: string;
  role: string;
  reason?: string;
  message?: string;
}

export interface IntakeFile {
  source_id: string;
  path: string;
  kind?: string;
  sha256: string;
  profile_id: string;
  role: string;
  role_suggestion?: RoleSuggestion;
  evidence_label?: string | null;
  row_count?: number | null;
  figure_count?: number;
  columns: Record<string, FileColumnStats>;
  parser_issues?: unknown[];
  sample_rows?: unknown[];
  transcript?: string | null;
  transcript_reviewed?: boolean;
}

export interface OutputChoices {
  video: boolean;
  lab: boolean;
  page: boolean;
}

export type NarrationChoice = {
  mode: "ai" | "uploaded" | "silent";
  voice: string;
};

export function resolveNarration(
  report?: IntakeReport | null,
  corrections?: IntakeCorrections | null,
): NarrationChoice {
  return (
    corrections?.narration ??
    report?.narration ?? {
      mode: report?.voiceover ? "uploaded" : "ai",
      voice: "af_heart",
    }
  );
}

/** Something the intake decided by itself (owner, 2026-11-12: assume, show, ask if unsure). */
export interface IntakeAssumption {
  field: string;
  path: string;
  kind: "role" | "evidence_label" | "unit" | "split";
  value: string;
  reason: string;
}

export interface IntakeReport {
  figures?: ExtractedFigure[];
  files?: IntakeFile[];
  assumptions?: IntakeAssumption[];
  instructions?: {
    video?: string;
    lab?: string;
    page?: string;
  };
  video?: {
    audience: string;
    target_duration_s: number;
    include_lab: boolean;
  };
  issues?: IntakeIssue[];
  ready?: boolean;
  outputs?: OutputChoices;
  instructions_source?: "file" | "author" | "missing";
  voiceover?: boolean;
  narration?: NarrationChoice;
}

export type FigureTreatment =
  import("../../../../packages/spec-types/src/generated.ts").FigureWorkflow["choices"][string];
export interface ExtractedFigure {
  id: string;
  artifact_id: string;
  label: string;
  caption: string;
  path: string;
  page: number;
  pages: number[];
  treatment: FigureTreatment;
}

export interface SourceCorrections {
  role?: string | null;
  role_suggestion_decision?: "accepted" | "rejected";
  evidence_label?: string | null;
  units?: Record<string, string>;
  transcript?: string;
  transcript_reviewed?: boolean;
}

export interface IntakeCorrections {
  figures?: Record<string, FigureTreatment>;
  narration?: NarrationChoice;
  video?: string;
  lab?: string;
  page?: string;
  duration_s?: number;
  outputs?: OutputChoices;
  sources?: Record<string, SourceCorrections>;
}

export interface PlanningFailure {
  stage: string;
  code: string;
  message: string;
  retryable: boolean;
  issues: { path: string; code: string; hint: string }[];
}

export interface PlanningRequest {
  id?: string;
  retry_count?: number;
  can_retry?: boolean;
  failure?: PlanningFailure | null;
  status?: string;
  message?: string;
  progress?: {
    percentage: number;
    remaining_seconds: number | null;
    over_estimate: boolean;
    basis: "recent_runs" | "initial_estimate";
  };
}

export interface IntakeJob {
  kind?: string;
  status: string;
  error?: string;
  /** Latest one-line status the worker reported, e.g. which file it is reading. */
  progress?: string | null;
}

export interface IntakeView {
  duration_resolution?: {
    resolution_id: number;
    target_seconds: number;
    video_text: string;
  } | null;
  can_reopen?: boolean;
  video_preferences_pending?: boolean;
  /** The saved Preferences step (outputs, length, narration, look, sections). */
  preferences?: Preferences;
  upload_id?: string;
  snapshot_id?: string;
  revision: number;
  status: string;
  report: IntakeReport;
  corrections?: IntakeCorrections;
  planning_request?: PlanningRequest;
  jobs?: IntakeJob[];
  /** AI reading of the data files: running, done, failed, skipped, or not requested. */
  data_reading?: string | null;
  /** The AI's reading of the manuscript, done right after ingestion; null until it starts. */
  paper_reading?: PaperReading | null;
}

export interface BriefEntry {
  text: string;
  page: number;
}

export interface PaperBrief {
  problem: BriefEntry | null;
  method: BriefEntry | null;
  findings: BriefEntry[];
  limitations: BriefEntry[];
  warnings: string[];
  /** Video and lab instructions the AI drafted from the brief (about 100-150 words). */
  instructions?: { video: string; lab: string } | null;
}

export interface PaperReading {
  status: "running" | "succeeded" | "failed";
  completed: number;
  total: number;
  message?: string | null;
  brief?: PaperBrief | null;
}

/** True when a file is (or is assumed to be) the manuscript PDF the AI will read. */
export function hasManuscript(view: IntakeView | null | undefined): boolean {
  return Boolean(
    view?.report?.files?.some(
      (file) =>
        file.kind === "pdf" &&
        (file.role ?? file.role_suggestion?.role) === "manuscript",
    ),
  );
}

export function isPaperReadingActive(
  view: IntakeView | null | undefined,
): boolean {
  if (!view || view.video_preferences_pending || view.status !== "needs_input")
    return false;
  return (
    view.paper_reading?.status === "running" ||
    (view.video_preferences_pending === false &&
      hasManuscript(view) &&
      !view.paper_reading)
  );
}

/** One line for the Manuscript section header while the brief is not shown. */
export function manuscriptStatusText(
  reading: PaperReading | null | undefined,
): string {
  if (!reading) return "Waiting to read your paper…";
  if (reading.status === "running") {
    return reading.total
      ? `Reading your paper… part ${reading.completed} of ${reading.total}`
      : "Reading your paper…";
  }
  if (reading.status === "failed") {
    return reading.message || "Reading the paper failed.";
  }
  return "Detailed text from your paper";
}

export interface CheckFormState {
  figures?: Record<string, FigureTreatment>;
  narration?: NarrationChoice;
  outputs: OutputChoices;
  duration_s: number;
  video: string;
  lab: string;
  page: string;
  sources: Record<string, SourceCorrections>;
}

export const MIN_DURATION_S = 60;
export const MAX_DURATION_S = 480; // owner decision 2026-11-15 (was 180 s)
export const DURATION_STEP_S = 15;
export const DEFAULT_DURATION_S = 90;

export function clampDuration(
  duration: number | undefined | null,
  fallback: number = DEFAULT_DURATION_S,
): number {
  const value =
    typeof duration === "number" && Number.isFinite(duration)
      ? duration
      : fallback;
  const stepped = Math.round(value / DURATION_STEP_S) * DURATION_STEP_S;
  return Math.min(MAX_DURATION_S, Math.max(MIN_DURATION_S, stepped));
}

export function issueToControlId(field: string): string {
  if (!field) return "";
  if (field === "instructions.video") return "video";
  if (field === "instructions.lab") return "lab";
  if (field === "instructions.page") return "page";
  if (field === "video.target_duration_s" || field === "target_duration_s") {
    return "duration_s";
  }
  if (field === "outputs.video") return "output-video";
  if (field === "outputs.lab") return "output-lab";
  if (field === "outputs.page") return "output-page";
  return field;
}

export function resolveOutputs(
  report?: IntakeReport | null,
  corrections?: IntakeCorrections | null,
): OutputChoices {
  return {
    video: corrections?.outputs?.video ?? report?.outputs?.video ?? true,
    lab:
      corrections?.outputs?.lab ??
      report?.outputs?.lab ??
      report?.video?.include_lab ??
      false,
    page: corrections?.outputs?.page ?? report?.outputs?.page ?? true,
  };
}

export function getVisibleInstructionBoxes(
  outputs: OutputChoices,
): ("video" | "lab" | "page")[] {
  const visible: ("video" | "lab" | "page")[] = [];
  if (outputs.video) visible.push("video");
  if (outputs.lab) visible.push("lab");
  if (outputs.page) visible.push("page");
  return visible;
}

export function isInstructionsMissingOverall(
  report?: IntakeReport | null,
): boolean {
  if (!report) return false;
  if (report.instructions_source === "missing") return true;
  return (report.issues || []).some(
    (issue) => issue.code === "missing_instructions",
  );
}

export function isOutputMissing(
  output: "video" | "lab" | "page",
  outputs: OutputChoices,
  report?: IntakeReport | null,
  currentText?: string,
): boolean {
  if (!outputs[output]) return false;
  // Research page instructions are optional ("Leave empty for a simple page with the key points.")
  if (output === "page") return false;

  const text = currentText ?? report?.instructions?.[output] ?? "";
  if (!text.trim()) {
    return true;
  }

  const hasFieldIssue = (report?.issues || []).some(
    (issue) =>
      issue.field === output ||
      issue.field === `instructions.${output}` ||
      (issue.code === "missing_instructions" && issue.field === "instructions"),
  );
  if (hasFieldIssue && !text.trim()) {
    return true;
  }

  return false;
}

export function getMissingInstructionBoxes(
  outputs: OutputChoices,
  report?: IntakeReport | null,
  texts?: { video?: string; lab?: string; page?: string },
): ("video" | "lab")[] {
  const missing: ("video" | "lab")[] = [];
  if (isOutputMissing("video", outputs, report, texts?.video)) {
    missing.push("video");
  }
  if (isOutputMissing("lab", outputs, report, texts?.lab)) {
    missing.push("lab");
  }
  return missing;
}

export function instructionsHeaderCopy(report?: IntakeReport | null): {
  heading: string;
  subtitle?: string;
} {
  if (isInstructionsMissingOverall(report)) {
    return {
      heading: "What would you like us to make?",
      subtitle:
        "We couldn't find instructions in your upload. Answer here. You don't need to upload again.",
    };
  }
  return {
    heading: "Instructions and source details",
  };
}

export function buildCorrectionsPayload(
  form: CheckFormState,
  report?: IntakeReport | null,
): IntakeCorrections {
  const sources = form.sources ?? {};
  const base: IntakeCorrections = {
    video: form.video,
    lab: form.lab,
    sources,
    ...(form.figures ? { figures: form.figures } : {}),
  };

  const hasNewSupport = Boolean(report && report.outputs !== undefined);
  if (hasNewSupport) {
    base.outputs = {
      video: Boolean(form.outputs?.video),
      lab: Boolean(form.outputs?.lab),
      page: Boolean(form.outputs?.page),
    };
    base.duration_s = clampDuration(form.duration_s);
    base.page = form.page ?? "";
    if (form.narration) base.narration = form.narration;
  }

  return base;
}

export function canStart(
  view: IntakeView | null | undefined,
  dirty: boolean,
): boolean {
  if (view?.video_preferences_pending) return false;
  if (isPaperReadingActive(view)) return false;
  if (!view || !view.report) return false;
  if (view.status === "frozen") return false;
  const hasFailedJob = view.jobs?.some((job) =>
    ["failed", "cancelled"].includes(job.status),
  );
  if (hasFailedJob) return false;
  // Unsaved answers are saved by the same button, and may clear the questions.
  // Wait for the AI reading of the data; it may answer the remaining questions.
  if (view.data_reading === "running") return false;
  if (dirty) return true;
  const hasBlockingIssues = (view.report.issues || []).some(
    (issue) => issue.blocking,
  );
  return !hasBlockingIssues;
}

// Safety check rejection codes (menumotion_agent/ingest.py) in plain words.
const INGEST_REJECTIONS: Record<string, string> = {
  path_traversal:
    "a file name in the upload is not allowed (for example “..”, a leading “/”, a backslash, a colon inside a ZIP, or a hidden character).",
  duplicate_path: "the ZIP contains two files with the same name.",
  path_collision: "the ZIP uses the same name for a file and a folder.",
  symlink:
    "the ZIP contains a shortcut (symbolic link), which is not accepted.",
  special_file: "the ZIP contains a special file, which is not accepted.",
  encrypted_entry: "the ZIP is password-protected.",
  nested_archive: "the upload contains another archive; unpack it first.",
  invalid_archive: "the ZIP could not be opened.",
  empty_archive: "the ZIP is empty.",
  signature_mismatch: "a file's content does not match its extension.",
  invalid_pdf: "a PDF could not be opened.",
  pdf_page_limit: "a PDF has more pages than the limit allows.",
};

export function intakeStatusText(
  view: IntakeView | null | undefined,
  dirty: boolean,
): string {
  if (
    view &&
    (isPaperReadingActive(view) || view.paper_reading?.status === "failed")
  )
    return intakeStatusLine(intakeSteps(view)) ?? "Reading your paper…";
  if (dirty) {
    return "Your answers are saved when you press Create storyboard.";
  }
  if (!view) {
    return "Loading intake…";
  }
  const frozen = view.status === "frozen";
  const failed = view.jobs?.find((job) =>
    ["failed", "cancelled"].includes(job.status),
  );
  if (failed && !frozen) {
    if (failed.status === "cancelled" && failed.error === "Cancelled by user")
      return "Operation cancelled. Completed work kept. Use Resume operation to continue.";
    if (failed.error === "Deadline exceeded")
      return "Processing stopped: the job deadline expired. Check worker availability before retrying. This does not mean your files are invalid.";
    if (failed.error === "scanner_limit_exceeded")
      return "Processing stopped: the safety scanner reached a document complexity limit and could not complete its check. This is not a malware detection.";
    if (failed.error === "malware")
      return "Processing stopped: the safety scanner flagged a potential threat. The upload was rejected. Review the scanner finding before uploading again.";
    const rejection = failed.error
      ? INGEST_REJECTIONS[failed.error]
      : undefined;
    if (rejection)
      return `Processing stopped: ${rejection} Start a new project with the corrected files.`;
    return (
      "Processing stopped: " +
      (failed.error || failed.status) +
      ". Check the upload and start a new project with corrected files."
    );
  }
  if (frozen) {
    if (view.can_reopen)
      return "Storyboard planning cancelled. Resume operation to continue, or choose Edit inputs to change figure treatments and other settings.";
    return `Intake frozen. ${view.planning_request?.message || "Evidence and planning queued."}`;
  }
  if (
    view.status === "ingesting" ||
    view.status === "parsing" ||
    view.data_reading === "running"
  ) {
    return intakeStatusLine(intakeSteps(view)) ?? "Checking your files…";
  }
  if (view.status === "needs_input") {
    if (view.video_preferences_pending)
      return "Ingestion complete. Choose your research video preferences before AI reads your files.";
    return view.report.ready
      ? "Everything is in place. Press Create storyboard."
      : "";
  }
  return "Checking your files. This page updates by itself.";
}

export function metadataText(report: IntakeReport, duration?: number): string {
  if (!report.video) return "";
  const audience = report.video.audience;
  const target = duration ?? report.video.target_duration_s;
  const lab = report.video.include_lab ? "included" : "excluded";
  return `Audience: ${audience}. Target: ${durationText(target)}. Lab: ${lab}.`;
}

export function durationText(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const remaining = seconds % 60;
  return remaining
    ? `${minutes} min ${remaining} sec`
    : `${minutes} ${minutes === 1 ? "minute" : "minutes"}`;
}

export function getRoleOptions(file: IntakeFile): [string, string][] {
  if (file.kind === "pdf") {
    return [
      ["manuscript", "Manuscript"],
      ["supporting_text", "Supporting document"],
    ];
  }
  if (file.kind === "text") {
    return [
      ["instructions", "Instructions"],
      ["background_references", "Background references"],
      ["supporting_text", "Supporting text"],
    ];
  }
  const formattedRole = file.role
    ? file.role.charAt(0).toUpperCase() +
      file.role.slice(1).replaceAll("_", " ")
    : "Unclassified";
  return [[file.role, formattedRole]];
}

export function shouldPollIntake(view: IntakeView | null | undefined): boolean {
  if (!view) return false;
  if (view.video_preferences_pending && view.status === "needs_input")
    return false;
  const failed = view.jobs?.some((job) =>
    ["failed", "cancelled"].includes(job.status),
  );
  if (failed) return false;
  const frozen = view.status === "frozen";
  if (
    view.status === "ingesting" ||
    view.status === "parsing" ||
    view.data_reading === "running" ||
    view.paper_reading?.status === "running" ||
    (!frozen && !view.paper_reading && hasManuscript(view)) ||
    (frozen &&
      ["queued", "running", "not_started"].includes(
        view.planning_request?.status ?? "",
      )) ||
    Boolean(
      view.report.files?.some((file) => !file.role && !file.role_suggestion),
    )
  ) {
    return true;
  }
  return false;
}

export function isValidProjectId(id: string | null | undefined): boolean {
  return Boolean(id && /^[0-9a-f-]{36}$/i.test(id));
}

export type StepState = "done" | "active" | "waiting" | "failed";

export interface IntakeStep {
  label: string;
  state: StepState;
  /** Short note under the step's circle. */
  detail?: string;
  /** Full one-line status for the line under the timeline, when it says more than `detail`. */
  status?: string | undefined;
}

function jobStep(
  label: string,
  job: IntakeJob | undefined,
  reached: boolean,
  passed: boolean,
): IntakeStep {
  if (job?.status === "succeeded" || (!job && passed)) {
    return { label, state: "done" };
  }
  if (job && ["failed", "cancelled", "expired"].includes(job.status)) {
    return { label, state: "failed", detail: job.error || job.status };
  }
  if (job?.status === "leased") {
    return {
      label,
      state: "active",
      status: job.progress || undefined,
    };
  }
  if (job || reached) {
    return { label, state: "active", detail: "Starting…" };
  }
  return { label, state: "waiting" };
}

/** Plain-language progress from upload to round 1, for the check screen. */
export function intakeSteps(view: IntakeView): IntakeStep[] {
  const jobs = view.jobs ?? [];
  const ingest = jobs.find((job) => job.kind === "safe_ingest");
  const parse = jobs.find((job) => job.kind === "parse_sources");
  const frozen = view.status === "frozen";
  const read = ["needs_input", "frozen"].includes(view.status);
  const steps: IntakeStep[] = [
    { label: "Files uploaded", state: "done" },
    jobStep(
      "Safety check",
      ingest,
      view.status === "ingesting",
      Boolean(parse) || read,
    ),
    jobStep(
      view.video_preferences_pending === undefined
        ? "Reading paper and data"
        : "Ingestion and parsing",
      parse,
      view.status === "parsing",
      read,
    ),
  ];
  if (view.video_preferences_pending !== undefined) {
    steps.push({
      label: "Video preferences",
      state: view.video_preferences_pending
        ? read
          ? "active"
          : "waiting"
        : "done",
      ...(view.video_preferences_pending && read
        ? { detail: "Choose your preferences below" }
        : {}),
    });
    if (view.video_preferences_pending) return steps;
  }
  if (isPaperReadingActive(view)) {
    const reading = view.paper_reading;
    steps.push({
      label: "Reading paper",
      state: "active",
      detail: reading?.total
        ? `${reading.completed} of ${reading.total} parts read`
        : "Starting paper reading…",
    });
    return steps;
  }
  if (view.paper_reading?.status === "failed") {
    steps.push({
      label: "Reading paper",
      state: "failed",
      detail:
        view.paper_reading.message ||
        "Reading failed. You can enter instructions manually.",
    });
    return steps;
  }
  const filled = view.report.assumptions?.length ?? 0;
  const blocking = (view.report.issues ?? []).filter(
    (issue) => issue.blocking,
  ).length;
  if (frozen) {
    steps.push({ label: "Pre-filled values", state: "done" });
  } else if (view.status === "needs_input" && view.data_reading === "running") {
    steps.push({
      label: "Pre-filled values",
      state: "active",
      detail: "Reading your data with AI…",
    });
  } else if (view.status === "needs_input" && blocking) {
    steps.push({
      label: "Questions for you",
      state: "active",
      detail: `${blocking} question${blocking === 1 ? "" : "s"} below`,
    });
  } else if (view.status === "needs_input") {
    steps.push({
      label: "Pre-filled values",
      state: "done",
      detail: filled
        ? `We filled in ${filled} detail${filled === 1 ? "" : "s"}; nothing to answer.`
        : "Nothing to answer.",
    });
  } else {
    steps.push({ label: "Pre-filled values", state: "waiting" });
  }
  return steps;
}

/** One line for under the timeline: what the current step is doing right now. */
export function intakeStatusLine(steps: IntakeStep[]): string | null {
  const step =
    steps.find((item) => item.state === "failed") ??
    steps.find((item) => item.state === "active");
  if (!step) return null;
  if (step.state === "failed") {
    return `${step.label} stopped: ${step.detail ?? "unknown error"}`;
  }
  if (step.status) return step.status;
  return step.detail ? `${step.label}: ${step.detail}` : step.label;
}
