import { useEffect, useRef, useState } from "react";
import type {
  LabSpec,
  ProjectSpec,
} from "../../../packages/spec-types/src/generated.ts";
import type {
  LoadMessage,
  LabMessage,
} from "../../../packages/lab-runtime/src/protocol.ts";
import {
  messageProblem,
  validLabMessage,
  validLoad,
} from "../../../packages/lab-runtime/src/protocol.ts";
import { validPreset } from "../../../packages/lab-runtime/src/explorer.ts";
import { loadLabResults } from "./lab-results.ts";

export const LAB_ORIGIN =
  document.querySelector<HTMLMetaElement>('meta[name="menumotion-lab-origin"]')
    ?.content || "http://127.0.0.1:8001";
export function LabPreview({
  lab,
  chapter,
  projectUrl,
  evidence,
}: {
  lab: LabSpec;
  chapter: string;
  projectUrl: string;
  evidence: ProjectSpec["evidence"];
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [load, setLoad] = useState<LoadMessage | null>(null);
  const [status, setStatus] = useState("Loading canonical results…");
  const [ready, setReady] = useState(false);
  const safeOrigin = (() => {
    try {
      return (
        new URL(LAB_ORIGIN).origin === LAB_ORIGIN &&
        LAB_ORIGIN !== window.location.origin
      );
    } catch {
      return false;
    }
  })();
  useEffect(() => {
    setLoad(null);
    setStatus("Loading canonical results…");
    const abort = new AbortController();
    void loadLabResults(projectUrl, lab, evidence, abort.signal)
      .then((results) => {
        if (abort.signal.aborted) return;
        const message: LoadMessage = {
          type: "menumotion.lab.load",
          version: 1,
          lab,
          chapter,
          results,
        };
        if (!validLoad(message))
          throw new Error(
            "The draft lab or results fail protocol validation (bounds, schema, or 32 MiB limit). Correct the draft before previewing.",
          );
        setLoad(message);
        setStatus("Waiting for the lab…");
      })
      .catch((reason: unknown) => {
        if (!abort.signal.aborted)
          setStatus(
            reason instanceof Error
              ? reason.message
              : "Lab results unavailable.",
          );
      });
    return () => abort.abort();
  }, [lab, chapter, projectUrl, evidence]);
  useEffect(() => {
    const receive = (event: MessageEvent<unknown>) => {
      if (
        messageProblem(
          event,
          LAB_ORIGIN,
          frame.current?.contentWindow,
          validLabMessage,
        )
      )
        return;
      const message = event.data as LabMessage;
      if (message.type === "menumotion.lab.ready") setReady(true);
      else if (message.type === "menumotion.lab.error")
        setStatus(`${message.code}: ${message.message}`);
      else if (
        (message.chapter === null ||
          lab.chapters.some((item) => item.id === message.chapter)) &&
        validPreset(message.preset, lab.params)
      )
        setStatus("Preview ready · current draft and canonical rows.");
    };
    window.addEventListener("message", receive);
    return () => window.removeEventListener("message", receive);
  }, [lab]);
  useEffect(() => {
    if (ready && load && safeOrigin)
      frame.current?.contentWindow?.postMessage(load, LAB_ORIGIN);
  }, [ready, load, safeOrigin]);
  return (
    <section aria-label="Lab chapter preview" className="lab-preview">
      <h3>Working chapter preview</h3>
      <p role="status">{status}</p>
      {safeOrigin ? (
        <iframe
          ref={frame}
          key={chapter}
          title="Interactive lab chapter preview"
          src={`${LAB_ORIGIN}/?chapter=${encodeURIComponent(chapter)}`}
          sandbox="allow-scripts allow-same-origin"
          referrerPolicy="no-referrer"
          onLoad={() => {
            if (load)
              frame.current?.contentWindow?.postMessage(load, LAB_ORIGIN);
          }}
        />
      ) : (
        <p role="alert">
          Configure a separate, exact lab origin in the menumotion-lab-origin
          meta tag.
        </p>
      )}
    </section>
  );
}
