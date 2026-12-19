import { useEffect, useRef, useState } from "react";
import { request } from "../logic.ts";
import "./operation-control.css";

interface OperationState {
  active: boolean;
  cancelled: boolean;
}

export function OperationControl({ projectId }: { projectId: string }) {
  const [state, setState] = useState<OperationState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const actionVersion = useRef(0);
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      const version = actionVersion.current;
      try {
        const value = await request<OperationState>(
          `/v1/projects/${projectId}/operation`,
        );
        if (!stopped && version === actionVersion.current) setState(value);
      } catch {
        // A read failure leaves cancellation available; the action reports errors.
      }
      if (!stopped) timer = setTimeout(() => void poll(), 4000);
    }
    setState(null);
    setError("");
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [projectId]);

  async function act() {
    if (busy) return;
    setBusy(true);
    actionVersion.current++;
    setError("");
    try {
      const updated = await request<OperationState>(
        `/v1/projects/${projectId}/operation/${state?.cancelled ? "resume" : "cancel"}`,
        "POST",
        {},
      );
      setState(updated);
      window.dispatchEvent(
        new CustomEvent("menumotion:operation-control", {
          detail: { projectId },
        }),
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not update the operation. Try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="operation-control">
      <button
        type="button"
        className="operation-control-button"
        disabled={busy || (state?.active === false && !state.cancelled)}
        title={
          state?.active === false && !state.cancelled
            ? "No operation is running"
            : undefined
        }
        onClick={() => void act()}
      >
        {busy
          ? state?.cancelled
            ? "Resuming…"
            : "Cancelling…"
          : state?.cancelled
            ? "Resume operation"
            : "Cancel operation"}
      </button>
      {error ? (
        <span className="operation-control-message" role="alert">
          {error}
        </span>
      ) : state?.cancelled ? (
        <span className="operation-control-message" role="status">
          Operation cancelled. Completed work kept.
        </span>
      ) : null}
    </div>
  );
}
