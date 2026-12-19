import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import type { DraftEditor, EditorState } from "./logic.ts";
import { request } from "./logic.ts";
import type {
  ChangeBatch,
  ChangeTarget,
  RequestDraft,
  WrittenRequest,
} from "./change-requests.ts";
import {
  regenerationProgress,
  targetKey,
  updateRequest,
  regenerationRequest,
} from "./change-requests.ts";
import type { IntakeStep } from "../app/pages/check-logic.ts";

export interface SceneRegenStatus {
  isStaged: boolean;
  isRegenerating: boolean;
  isReady: boolean;
  taskMessage: string;
  steps: IntakeStep[];
}

export interface ChangeBatchesContextValue {
  detailed: boolean;
  batches: ChangeBatch[];
  activeBatch: ChangeBatch | undefined;
  pending: RequestDraft;
  local: Record<string, WrittenRequest>;
  setLocal: React.Dispatch<
    React.SetStateAction<Record<string, WrittenRequest>>
  >;
  busy: boolean;
  loaded: boolean;
  error: string;
  setError: (err: string) => void;
  reload: () => Promise<void>;
  perform: (action: () => Promise<void>) => Promise<void>;
  saveWritten: () => Promise<RequestDraft>;
  submitChanges: () => Promise<void>;
  discardPendingBatch: () => Promise<void>;
  applyDecisions: (accepted: number[]) => Promise<void>;
  stageRegenerate: (
    target: ChangeTarget,
    presentation: WrittenRequest["presentation"],
    customText?: string,
  ) => void;
  getSceneStatus: (sceneId: string) => SceneRegenStatus;
}

const ChangeBatchesContext = createContext<ChangeBatchesContextValue | null>(
  null,
);

const fallbackStatus: SceneRegenStatus = {
  isStaged: false,
  isRegenerating: false,
  isReady: false,
  taskMessage: "",
  steps: [],
};

const fallbackValue: ChangeBatchesContextValue = {
  detailed: false,
  batches: [],
  activeBatch: undefined,
  pending: { requests_version: 0, requests: [] },
  local: {},
  setLocal: () => undefined,
  busy: false,
  loaded: false,
  error: "",
  setError: () => undefined,
  reload: async () => undefined,
  perform: async (action) => action(),
  saveWritten: async () => ({ requests_version: 0, requests: [] }),
  submitChanges: async () => undefined,
  discardPendingBatch: async () => undefined,
  applyDecisions: async () => undefined,
  stageRegenerate: () => undefined,
  getSceneStatus: () => fallbackStatus,
};

export function useChangeBatches(): ChangeBatchesContextValue {
  const context = useContext(ChangeBatchesContext);
  return context ?? fallbackValue;
}

export function ChangeBatchesProvider({
  editor,
  state,
  children,
  detailed = false,
}: {
  editor: DraftEditor;
  state: EditorState;
  children: ReactNode;
  detailed?: boolean;
}) {
  const [pending, setPending] = useState<RequestDraft>({
    requests_version: 0,
    requests: [],
  });
  const [local, setLocal] = useState<Record<string, WrittenRequest>>({});
  const [batches, setBatches] = useState<ChangeBatch[]>([]);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");

  const activeBatch = batches.find((batch) => batch.state !== "resolved");

  const reload = useCallback(async () => {
    const [requests, list] = await Promise.all([
      request<RequestDraft>(`${editor.url}/change-requests`),
      request<ChangeBatch[]>(`${editor.url}/change-batches`),
    ]);
    setPending(requests);
    setBatches(list);
    setLoaded(true);
  }, [editor.url]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [requests, list] = await Promise.all([
          request<RequestDraft>(`${editor.url}/change-requests`),
          request<ChangeBatch[]>(`${editor.url}/change-batches`),
        ]);
        if (!cancelled) {
          setPending(requests);
          setBatches(list);
          setLoaded(true);
        }
      } catch (reason) {
        if (!cancelled) setError(String(reason));
      }
    }
    void load();
    const timer = setInterval(() => void load(), 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [editor.url]);

  const perform = useCallback(
    async (action: () => Promise<void>) => {
      setBusy(true);
      setError("");
      try {
        await editor.save();
        if (editor.state.status !== "saved")
          throw new Error("Save or reconcile direct edits before continuing.");
        editor.publish({ status: "freezing" });
        await action();
        await editor.loadLatest();
        await reload();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : String(reason));
        if (editor.state.status === "freezing")
          editor.publish({ status: "saved" });
      } finally {
        setBusy(false);
      }
    },
    [editor, reload],
  );

  const saveWritten = useCallback(async () => {
    let requests = pending.requests;
    for (const value of Object.values(local)) {
      requests = updateRequest(
        requests,
        value.target,
        value.text,
        value.action,
        value.presentation,
      );
    }
    const saved = await request<RequestDraft>(
      `${editor.url}/change-requests`,
      "PUT",
      {
        base_revision: editor.state.draft.base_revision,
        expected_version: editor.state.draft.version,
        requests_version: pending.requests_version,
        requests,
      },
    );
    setPending(saved);
    setLocal({});
    return saved;
  }, [editor, local, pending.requests, pending.requests_version]);

  const submitChanges = useCallback(async () => {
    await perform(async () => {
      const saved = await saveWritten();
      await request(`${editor.url}/change-batches`, "POST", {
        base_revision: editor.state.draft.base_revision,
        expected_version: editor.state.draft.version,
        requests_version: saved.requests_version,
      });
    });
  }, [editor, perform, saveWritten]);

  const discardPendingBatch = useCallback(async () => {
    if (!activeBatch) return;
    await perform(async () => {
      await request(
        `${editor.url}/change-batches/${activeBatch.id}/decisions`,
        "POST",
        {
          base_revision: editor.state.draft.base_revision,
          expected_version: editor.state.draft.version,
          accepted: [],
        },
      );
    });
  }, [activeBatch, editor, perform]);

  const applyDecisions = useCallback(
    async (accepted: number[]) => {
      if (!activeBatch) return;
      await perform(async () => {
        await request(
          `${editor.url}/change-batches/${activeBatch.id}/decisions`,
          "POST",
          {
            base_revision: editor.state.draft.base_revision,
            expected_version: editor.state.draft.version,
            accepted,
          },
        );
      });
    },
    [activeBatch, editor, perform],
  );

  const stageRegenerate = useCallback(
    (
      target: ChangeTarget,
      presentation: WrittenRequest["presentation"],
      customText?: string,
    ) => {
      const key = targetKey(target);
      setLocal((prev) => ({
        ...prev,
        [key]: {
          ...regenerationRequest(
            target,
            customText ??
              prev[key]?.text ??
              pending.requests.find((r) => targetKey(r.target) === key)?.text,
          ),
          ...(presentation ? { presentation } : {}),
        },
      }));
    },
    [pending.requests],
  );

  const getSceneStatus = useCallback(
    (sceneId: string): SceneRegenStatus => {
      const localReq = Object.values(local).find(
        (r) => r.target.surface === "video" && r.target.item === sceneId,
      );
      const pendingReq = pending.requests.find(
        (r) => r.target.surface === "video" && r.target.item === sceneId,
      );
      const isStaged =
        localReq?.action === "regenerate" ||
        (!activeBatch && pendingReq?.action === "regenerate");

      const batchReq = activeBatch?.requests.find(
        (r) =>
          r.target.surface === "video" &&
          r.target.item === sceneId &&
          r.action === "regenerate",
      );
      const batchProposal = activeBatch?.proposals.find(
        (p) => p.target.surface === "video" && p.target.item === sceneId,
      );

      const isRegenerating = Boolean(
        activeBatch && activeBatch.state === "pending" && batchReq,
      );
      const isReady = Boolean(
        activeBatch && activeBatch.state === "ready" && batchProposal,
      );

      if (isRegenerating && activeBatch) {
        const { steps, message } = regenerationProgress(activeBatch, sceneId);
        return {
          isStaged: false,
          isRegenerating: true,
          isReady: false,
          taskMessage: message,
          steps,
        };
      }

      if (isReady) {
        const steps: IntakeStep[] = [
          { label: "Queued", state: "done" },
          { label: "AI Code Generation", state: "done" },
          { label: "Preview Render", state: "done" },
          { label: "Visual QA", state: "done" },
        ];
        return {
          isStaged: false,
          isRegenerating: false,
          isReady: true,
          taskMessage:
            "New animation proposal ready for review! Inspect the diff and preview below.",
          steps,
        };
      }

      if (isStaged) {
        return {
          isStaged: true,
          isRegenerating: false,
          isReady: false,
          taskMessage:
            "Regeneration request staged. Click 'Submit changes' to start generation.",
          steps: [
            { label: "Staged", state: "active" },
            { label: "Queued", state: "waiting" },
            { label: "Generation & Render", state: "waiting" },
            { label: "Review", state: "waiting" },
          ],
        };
      }

      return fallbackStatus;
    },
    [local, pending.requests, activeBatch],
  );

  const value = useMemo<ChangeBatchesContextValue>(
    () => ({
      detailed,
      batches,
      activeBatch,
      pending,
      local,
      setLocal,
      busy,
      loaded,
      error,
      setError,
      reload,
      perform,
      saveWritten,
      submitChanges,
      discardPendingBatch,
      applyDecisions,
      stageRegenerate,
      getSceneStatus,
    }),
    [
      detailed,
      batches,
      activeBatch,
      pending,
      local,
      busy,
      loaded,
      error,
      reload,
      perform,
      saveWritten,
      submitChanges,
      discardPendingBatch,
      applyDecisions,
      stageRegenerate,
      getSceneStatus,
    ],
  );

  return (
    <ChangeBatchesContext.Provider value={value}>
      {children}
    </ChangeBatchesContext.Provider>
  );
}
