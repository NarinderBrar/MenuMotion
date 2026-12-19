import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";
import { request } from "./logic.ts";

export type NarrationMode = "ai" | "uploaded" | "silent";
export type AiVoice = {
  id: string;
  voice: string;
  label: string;
  revision: number;
  status: string;
  artifact_id: string | null;
  audio_url: string | null;
  duration_s: number | null;
  matches_draft: boolean;
  warnings: { scene_id: string; message: string }[];
};
type NarrationData = {
  preference: { mode: NarrationMode; voice: string };
  draft_version: number;
  ai_voice: AiVoice | null;
  uploaded: { artifact_id: string; audio_url: string } | null;
  warning: string | null;
};
type Controller = {
  mode: NarrationMode;
  setMode: (mode: NarrationMode) => void;
  choice: string;
  setChoice: (voice: string) => void;
  aiVoice: AiVoice | null;
  working: boolean;
  ready: boolean;
  audioUrl: string | null;
  artifactId: string | null;
  message: string;
  error: string;
  make: () => Promise<void>;
  canApprove: boolean;
};
const Context = createContext<Controller | null>(null);

export function NarrationProvider({
  root,
  draftVersion,
  saved,
  onRemoteDraft,
  children,
}: {
  root: string;
  draftVersion: number;
  saved: boolean;
  /** The AI voice retimed the saved draft on the server; reload it. */
  onRemoteDraft?: (() => void) | undefined;
  children: ReactNode;
}) {
  const [data, setData] = useState<NarrationData | null>(null);
  const [mode, setMode] = useState<NarrationMode | null>(null);
  const [choice, setChoice] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [requesting, setRequesting] = useState(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const apply = useCallback((value: NarrationData) => {
    setData(value);
    setMode((previous) => previous ?? value.preference.mode);
    setChoice(
      (previous) => previous ?? value.ai_voice?.voice ?? value.preference.voice,
    );
    setError("");
  }, []);
  useEffect(() => {
    let active = true;
    let running = false;
    const refresh = async () => {
      if (!active || running) return;
      running = true;
      try {
        const value = await request<NarrationData>(
          `${root}/storyboard-narration`,
        );
        if (active) apply(value);
      } catch (reason) {
        if (active)
          setError(
            reason instanceof Error
              ? reason.message
              : "Narration is unavailable.",
          );
      } finally {
        running = false;
      }
    };
    refresh();
    const timer = window.setInterval(refresh, 3000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [root, apply, draftVersion]);
  const remoteVersion = data?.draft_version;
  const followed = useRef(0);
  useEffect(() => {
    // Only a clean editor follows the server; unsaved edits keep the normal
    // stale-draft reconcile flow on their next save. Reload once per version.
    if (
      saved &&
      remoteVersion !== undefined &&
      remoteVersion > draftVersion &&
      remoteVersion > followed.current
    ) {
      followed.current = remoteVersion;
      onRemoteDraft?.();
    }
  }, [saved, remoteVersion, draftVersion, onRemoteDraft]);
  const selected = mode ?? "silent";
  const voice = data?.ai_voice ?? null;
  const working =
    requesting ||
    Boolean(voice && ["queued", "leased", "running"].includes(voice.status));
  const current = saved && data?.draft_version === draftVersion;
  const ready =
    selected === "silent"
      ? Boolean(data)
      : current &&
        (selected === "uploaded"
          ? Boolean(data?.uploaded)
          : Boolean(
              voice?.status === "succeeded" &&
                voice.matches_draft &&
                voice.voice === choice &&
                voice.artifact_id,
            ));
  const audioUrl =
    !ready || selected === "silent"
      ? null
      : selected === "uploaded"
        ? (data?.uploaded?.audio_url ?? null)
        : (voice?.audio_url ?? null);
  const artifactId =
    !ready || selected === "silent"
      ? null
      : selected === "uploaded"
        ? (data?.uploaded?.artifact_id ?? null)
        : (voice?.artifact_id ?? null);
  const message = !data
    ? "Loading narration…"
    : selected === "silent"
      ? "Silent storyboard selected."
      : ready
        ? "Narration is ready for this storyboard."
        : !saved
          ? "Save the storyboard changes before preparing narration."
          : working
            ? "Making narration for the storyboard…"
            : selected === "uploaded"
              ? (data.warning ?? "The uploaded narration is unavailable.")
              : "The AI voice is not ready for the current narration yet.";
  async function make() {
    setRequesting(true);
    setError("");
    try {
      await request(`${root}/ai-voice`, "POST", {
        voice: choice ?? "af_heart",
      });
      const value = await request<NarrationData>(
        `${root}/storyboard-narration`,
      );
      if (mounted.current) {
        setMode("ai");
        apply(value);
      }
    } catch (reason) {
      if (mounted.current)
        setError(
          reason instanceof Error
            ? reason.message
            : "The voice could not be made.",
        );
    } finally {
      if (mounted.current) setRequesting(false);
    }
  }
  return (
    <Context.Provider
      value={{
        mode: selected,
        setMode,
        choice: choice ?? "af_heart",
        setChoice,
        aiVoice: voice,
        working,
        ready,
        audioUrl,
        artifactId,
        message,
        error,
        make,
        canApprove: Boolean(data) && ready && !error,
      }}
    >
      {children}
    </Context.Provider>
  );
}

export function useNarration(): Controller {
  const value = useContext(Context);
  if (!value)
    throw new Error("Narration controls require the storyboard provider");
  return value;
}
