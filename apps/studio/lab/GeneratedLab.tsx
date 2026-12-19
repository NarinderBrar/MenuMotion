import { useEffect, useRef, useState } from "react";
import type {
  LabMessage,
  LoadMessage,
} from "../../../packages/lab-runtime/src/protocol.ts";
import type { Preset } from "../../../packages/lab-runtime/src/explorer.ts";
import {
  generatedFrameProblem,
  generatedPreset,
  outputMismatch,
} from "./generated-frame.ts";
import type { GeneratedFrameMessage } from "./generated-frame.ts";

const GENERATED_LABEL = "Model output · generated interactive illustration";
const READY_TIMEOUT_MS = 15_000;

export function GeneratedLab({
  load,
  send,
}: {
  load: LoadMessage;
  send: (message: LabMessage) => void;
}) {
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const watchdogRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sendRef = useRef(send);
  sendRef.current = send;
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [values, setValues] = useState<Preset>(() => generatedPreset(load));
  const [outputs, setOutputs] = useState<Record<string, number>>({});
  const [warning, setWarning] = useState("");
  const [error, setError] = useState("");
  // generated.html accepts exactly one load, so every new LoadMessage gets a fresh frame.
  const [frameKey, setFrameKey] = useState(0);

  const stopWatchdog = () => {
    if (watchdogRef.current !== null) clearTimeout(watchdogRef.current);
    watchdogRef.current = null;
  };
  const startWatchdog = () => {
    stopWatchdog();
    watchdogRef.current = setTimeout(() => {
      const message = "Generated lab did not become ready within 15 s";
      setError(message);
      setFailed(true);
      sendRef.current({
        type: "menumotion.lab.error",
        version: 1,
        code: "generated_lab_timeout",
        message,
      });
    }, READY_TIMEOUT_MS);
  };
  useEffect(() => {
    stopWatchdog();
    setFrameKey((key) => key + 1);
    setReady(false);
    setFailed(false);
    setValues(generatedPreset(load));
    setOutputs({});
    setWarning("");
    setError("");
    return stopWatchdog;
  }, [load]);

  useEffect(() => {
    const receive = (event: MessageEvent<unknown>) => {
      const frame = frameRef.current?.contentWindow;
      if (!frame || generatedFrameProblem(event, frame) !== null) return;
      const message = event.data as GeneratedFrameMessage;
      if (message.type === "menumotion.genlab.ready") {
        stopWatchdog();
        setReady(true);
        return;
      }
      if (message.type === "menumotion.genlab.error") {
        stopWatchdog();
        setError(message.message);
        setFailed(true);
        sendRef.current({
          type: "menumotion.lab.error",
          version: 1,
          code: "generated_lab_failed",
          message: message.message,
        });
        return;
      }
      setValues(message.values);
      setOutputs(message.outputs);
      const mismatched = outputMismatch(
        message.outputs,
        message.module_outputs,
      );
      setWarning(
        mismatched.length
          ? `Displayed values differ from model outputs: ${mismatched.join(", ")}`
          : "",
      );
      sendRef.current({
        type: "menumotion.lab.state",
        version: 1,
        chapter: load.chapter,
        preset: message.values,
      });
    };
    window.addEventListener("message", receive);
    return () => window.removeEventListener("message", receive);
  }, [load]);

  const postLoad = () => {
    const module = load.lab.module;
    if (!module) {
      setError("Generated lab module is missing");
      setFailed(true);
      return;
    }
    frameRef.current?.contentWindow?.postMessage(
      {
        type: "menumotion.genlab.load",
        version: 1,
        code: module.code,
        lab: load.lab,
      },
      "*",
    );
    startWatchdog();
  };

  const selected = load.lab.chapters.find((item) => item.id === load.chapter);
  return (
    <>
      <header>
        <p>MenuMotion · Lab</p>
        <h1>Generated lab</h1>
      </header>
      <div
        className="evidence-banner"
        role="note"
        aria-label="Evidence status"
        data-testid="evidence-banner"
      >
        {GENERATED_LABEL}
      </div>
      {error && (
        <p role="alert" data-testid="generated-error">
          {error}
        </p>
      )}
      {warning && (
        <p role="alert" data-testid="generated-output-warning">
          {warning}
        </p>
      )}
      <div className="shell">
        <nav aria-label="Lab chapters">
          <h2>Chapters</h2>
          <ol>
            {load.lab.chapters.map((item) => (
              <li
                key={item.id}
                aria-current={item.id === load.chapter ? "step" : undefined}
              >
                {item.title}
              </li>
            ))}
          </ol>
        </nav>
        <main>
          <h2>{selected?.title ?? "Explore the model"}</h2>
          {selected && <p>{selected.viewer_goal}</p>}
          {!failed && (
            <iframe
              ref={frameRef}
              key={frameKey}
              title="Generated interactive illustration"
              src="generated.html"
              sandbox="allow-scripts"
              width="100%"
              height="600"
              onLoad={postLoad}
              data-testid="generated-frame"
            />
          )}
          {!ready && !failed && (
            <p role="status" data-testid="generated-status">
              Starting the generated illustration…
            </p>
          )}
          <section aria-label="Generated lab parameters">
            <h3>Parameters</h3>
            <ul>
              {load.lab.params.map((param) => (
                <li key={param.id}>
                  {param.label} ({param.unit}):{" "}
                  <output data-testid={`generated-value-${param.id}`}>
                    {values[param.id] ?? param.default}
                  </output>{" "}
                  {(param.assumed || !param.source) && (
                    <span className="badge">assumed</span>
                  )}
                </li>
              ))}
            </ul>
          </section>
          <section aria-label="Generated lab outputs">
            <h3>Outputs</h3>
            <ul>
              {load.lab.module?.outputs.map((output) => (
                <li key={output.id}>
                  {output.label} ({output.unit}):{" "}
                  <output data-testid={`generated-output-${output.id}`}>
                    {outputs[output.id]?.toPrecision(6) ?? "—"}
                  </output>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3>Assumptions</h3>
            {load.lab.assumptions.length ? (
              <ul>
                {load.lab.assumptions.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            ) : (
              <p>No assumptions supplied.</p>
            )}
          </section>
        </main>
      </div>
    </>
  );
}
