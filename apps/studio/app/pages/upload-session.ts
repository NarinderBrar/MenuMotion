import { storageKey, type UploadSession } from "./upload-logic.ts";

export function readSession(): UploadSession {
  try {
    const saved = JSON.parse(
      sessionStorage.getItem(storageKey) || "null",
    ) as UploadSession | null;
    if (saved?.version === 1) return saved;
  } catch {
    sessionStorage.removeItem(storageKey);
  }
  return { version: 1, key: crypto.randomUUID(), project: null, entries: {} };
}

export function saveSession(session: UploadSession) {
  sessionStorage.setItem(storageKey, JSON.stringify(session));
}
