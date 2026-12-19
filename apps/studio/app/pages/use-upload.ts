import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { request } from "../api.ts";
import { paths } from "../routes.ts";
import { createWithKey } from "./upload-api.ts";
import {
  errorMessage,
  fingerprint,
  messages,
  overallMessage,
  reconcileResume,
  storageKey,
  uploadMessage,
  validateFiles,
  validateProjectId,
  type Preferences,
  type Project,
  type UploadRecord,
} from "./upload-logic.ts";
import { readSession, saveSession } from "./upload-session.ts";
import { hashFile, transferFile } from "./upload-transfer.ts";

export interface UploadRow {
  name: string;
  file?: File;
  id?: string;
  message: string;
  progress: number;
  running: boolean;
  done: boolean;
  retry: boolean;
  intakeBusy: boolean;
  abort?: (() => void) | undefined;
}
interface Ticket {
  upload: UploadRecord;
  upload_url: string;
}

export function useUpload(projectId: string | null) {
  const navigate = useNavigate();
  const [session, setSession] = useState(readSession);
  const current = useRef(session);
  const rows = useRef<UploadRow[]>([]);
  const [, render] = useState(0);
  const refresh = () => render((value) => value + 1);
  const [status, setStatus] = useState<string>(
    session.project ? messages.reselect : messages.initial,
  );
  const [busy, setBusy] = useState(Boolean(projectId));
  const working = useRef(Boolean(projectId));
  const [resumeFailed, setResumeFailed] = useState(false);
  const epoch = useRef(0);
  const save = () => {
    saveSession(current.current);
    setSession({ ...current.current });
  };

  useEffect(() => {
    const generation = ++epoch.current;
    const active = () => epoch.current === generation;
    if (projectId) {
      working.current = true;
      setBusy(true);
      void (async () => {
        try {
          const invalid = validateProjectId(projectId);
          if (invalid) throw new Error(invalid);
          const [project, uploads] = await Promise.all([
            request<Project>(`/v1/projects/${projectId}`),
            request<UploadRecord[]>(`/v1/projects/${projectId}/uploads`),
          ]).catch(() => {
            throw new Error(messages.unavailable);
          });
          if (!active()) return;
          const restored = reconcileResume(
            { ...project, id: projectId },
            uploads,
            crypto.randomUUID(),
          );
          current.current = restored.session;
          saveSession(restored.session);
          setSession(restored.session);
          rows.current = restored.uploads.map((upload) => ({
            name: upload.filename,
            id: upload.id,
            message: uploadMessage(upload),
            progress: upload.status === "complete" ? 100 : 0,
            running: false,
            done: upload.status === "complete",
            retry: false,
            intakeBusy: false,
          }));
          setStatus(restored.message);
          refresh();
        } catch (error) {
          if (active()) {
            setStatus(errorMessage(error));
            setResumeFailed(true);
          }
        } finally {
          if (active()) {
            working.current = false;
            setBusy(false);
          }
        }
      })();
    }
    return () => {
      epoch.current++;
      for (const row of rows.current) row.abort?.();
    };
  }, [projectId]);

  async function run(row: UploadRow, preferences: Preferences) {
    if (row.running || row.done || !row.file) return;
    const generation = epoch.current;
    const active = () => epoch.current === generation;
    row.running = true;
    row.retry = false;
    row.message = messages.checking;
    refresh();
    try {
      const sha256 = await hashFile(row.file);
      if (!active()) return;
      const state = current.current;
      const identity = fingerprint(row.file.name, row.file.size, sha256);
      const entry = state.entries[identity] ?? {
        key: crypto.randomUUID(),
        preferences,
      };
      state.entries[identity] = entry;
      save();
      const ticket = entry.id
        ? await request<Ticket>(`/v1/uploads/${entry.id}/retry`, "POST", {})
        : await createWithKey<Ticket>(
            `/v1/projects/${state.project}/uploads`,
            {
              filename: row.file.name,
              sha256,
              size_bytes: row.file.size,
              preferences: entry.preferences,
            },
            entry.key!,
          );
      if (!active()) return;
      entry.id = ticket.upload.id;
      row.id = entry.id;
      save();
      if (ticket.upload.status !== "complete") {
        row.message = messages.uploading;
        const transfer = transferFile(
          ticket.upload_url,
          row.file,
          (percent) => {
            if (active()) {
              row.progress = percent;
              refresh();
            }
          },
        );
        row.abort = transfer.abort;
        refresh();
        await transfer.done;
        if (!active()) return;
        row.abort = undefined;
        row.message = messages.verifying;
        refresh();
        await request(`/v1/uploads/${entry.id}/complete`, "POST", {});
        if (!active()) return;
      }
      row.progress = 100;
      row.message = messages.verified;
      row.done = true;
    } catch (error) {
      if (active()) {
        row.message = errorMessage(error);
        row.retry = true;
      }
    } finally {
      if (active()) {
        row.running = false;
        row.abort = undefined;
        setStatus(overallMessage(rows.current));
        refresh();
      }
    }
  }

  async function submit(
    chosen: File[],
    title: string,
    preferences: Preferences,
    source: "published" | "synthetic",
  ) {
    if (
      working.current ||
      resumeFailed ||
      rows.current.some((row) => row.running)
    )
      return;
    const invalid = validateFiles(chosen);
    if (invalid) {
      setStatus(invalid);
      return;
    }
    const generation = epoch.current;
    const active = () => epoch.current === generation;
    working.current = true;
    setBusy(true);
    setStatus(messages.preparing);
    try {
      const state = current.current;
      if (!state.project) {
        state.title ||= title.trim();
        save();
        const project = await createWithKey<Project>(
          "/v1/synthetic-projects",
          { title: state.title, source },
          state.key,
        );
        if (!active()) return;
        state.project = project.id;
        save();
      }
      state.preferences ||= preferences;
      save();
      const pending = chosen.map((file) => ({
        file,
        name: file.name,
        progress: 0,
        message: "",
        running: false,
        done: false,
        retry: false,
        intakeBusy: false,
      }));
      rows.current = pending;
      refresh();
      for (const row of pending) {
        if (!active()) return;
        await run(row, state.preferences);
      }
    } catch (error) {
      if (active()) setStatus(errorMessage(error, messages.projectFailed));
    } finally {
      if (active()) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function intake(row: UploadRow) {
    if (row.intakeBusy) return;
    row.intakeBusy = true;
    refresh();
    const generation = epoch.current;
    const project = current.current.project;
    try {
      await request(`/v1/projects/${project}/intake`, "POST", {
        upload_id: row.id,
      });
      if (project && epoch.current === generation) {
        // The upload is finished; a later visit to /upload starts a new project.
        sessionStorage.removeItem(storageKey);
        // Next: the Preferences step (outputs, look, narration, figures).
        void navigate(paths.preferences(project));
      }
    } catch (error) {
      if (epoch.current === generation) {
        row.message = errorMessage(error);
        row.intakeBusy = false;
        refresh();
      }
    }
  }

  return {
    session,
    rows: rows.current,
    status,
    busy,
    resumeFailed,
    submit,
    intake,
    retry: (row: UploadRow) => {
      if (current.current.preferences)
        void run(row, current.current.preferences);
    },
    canReset: () =>
      !working.current && !rows.current.some((row) => row.running),
  };
}
