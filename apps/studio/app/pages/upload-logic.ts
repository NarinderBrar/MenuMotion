export interface Preferences {
  production_style?: "basic" | "detailed";
  audience: string;
  duration_seconds: number;
  include_lab: boolean;
  include_video?: boolean;
  include_page?: boolean;
  awaiting_video_preferences?: boolean;
  research_video?: ResearchVideoPreferences | null;
}
export interface ResearchVideoPreferences {
  audience: "researchers" | "students" | "general" | "industry";
  technical_detail: "accessible" | "balanced" | "technical";
  narration: "ai" | "uploaded" | "silent";
  sections: string[];
  voice?: string;
  look?: "surprise" | "light" | "dark" | "paper";
  colour_mood?: "any" | "warm" | "cool" | "muted" | "vivid";
}
export interface UploadRecord {
  id: string;
  filename: string;
  declared_size: number;
  declared_sha256: string;
  status: string;
  preferences: Preferences;
}
export interface UploadEntry {
  id?: string;
  key?: string;
  preferences: Preferences;
}
export interface UploadSession {
  version: 1;
  key: string;
  project: string | null;
  title?: string;
  preferences?: Preferences;
  entries: Record<string, UploadEntry>;
}
export interface Project {
  id: string;
  title: string;
  status: string;
}
export const storageKey = "menumotion-synthetic-upload-v1";
export const messages = {
  initial: "Choose files to begin.",
  reselect:
    "Reselect your files to resume this project. Verified files will not be uploaded again.",
  validation: "Choose 1–200 nonempty files within the size limits.",
  preparing: "Preparing your project…",
  checking: "Checking file…",
  uploading: "Uploading…",
  verifying: "Verifying checksum and size…",
  verified: "Verified and stored privately.",
  pending: "Reselect this original file to resume its upload.",
  allVerified:
    "All files verified. Ingest your files, then choose research video preferences. Put related files in one ZIP.",
  interrupted: "Retry any interrupted files below.",
  restored:
    "Project restored. Ingest verified files or reselect pending files to resume.",
  restoredEmpty: "Project restored. Choose your files to upload.",
  invalidProject: "Invalid project link.",
  unavailable: "This project is unavailable for uploads.",
  intakeResume: "Resume this project's intake from the dashboard.",
  requestFailed: "The request failed. Check the file and try again.",
  uploadFailed: "Could not upload. Try again.",
  projectFailed: "Could not create the project. Try again.",
  transferFailed: "File transfer failed. Retry to send the same file again.",
  transferInterrupted:
    "Transfer interrupted. Retry to send the same file again.",
  transferPaused: "Transfer paused. Retry to send the same file again.",
} as const;

export function validateFiles(
  files: readonly { name: string; size: number }[],
): string | null {
  return !files.length ||
    files.length > 200 ||
    files.some(
      (file) =>
        !Number.isFinite(file.size) ||
        file.size < 1 ||
        file.size > 250 * 1024 * 1024 ||
        (/\.csv$/i.test(file.name) && file.size > 50 * 1024 * 1024),
    )
    ? messages.validation
    : null;
}

export function fingerprint(
  name: string,
  size: number,
  sha256: string,
): string {
  return JSON.stringify([name, size, sha256]);
}

// Accept ApiError structurally so this module stays independent of the transport.
export function errorMessage(
  error: unknown,
  fallback: string = messages.uploadFailed,
): string {
  if (error && typeof error === "object") {
    if ("detail" in error)
      return typeof error.detail === "string"
        ? error.detail
        : messages.requestFailed;
    if (
      "message" in error &&
      typeof error.message === "string" &&
      error.message
    )
      return error.message;
  }
  return fallback;
}

export function progressPercent(loaded: number, total: number): number {
  return total > 0
    ? Math.max(0, Math.min(100, Math.round((loaded / total) * 100)))
    : 0;
}

export function uploadMessage(upload: Pick<UploadRecord, "status">): string {
  return upload.status === "complete" ? messages.verified : messages.pending;
}

export function validateProjectId(id: string): string | null {
  return /^[0-9a-f-]{36}$/i.test(id) ? null : messages.invalidProject;
}

export function reconcileResume(
  project: Project,
  uploads: UploadRecord[],
  key: string,
) {
  if (!["created", "ingesting", "needs_input"].includes(project.status))
    throw new Error(messages.intakeResume);
  const active = uploads.filter((upload) => upload.status !== "failed");
  const session: UploadSession = {
    version: 1,
    key,
    project: project.id,
    title: project.title,
    entries: {},
    ...(active[0] ? { preferences: active[0].preferences } : {}),
  };
  for (const upload of active) {
    session.entries[
      fingerprint(upload.filename, upload.declared_size, upload.declared_sha256)
    ] = {
      id: upload.id,
      preferences: upload.preferences,
    };
  }
  return {
    session,
    uploads: active,
    message: active.length ? messages.restored : messages.restoredEmpty,
  };
}

export function overallMessage(rows: readonly { done: boolean }[]): string {
  return rows.length && rows.every((row) => row.done)
    ? messages.allVerified
    : messages.interrupted;
}
