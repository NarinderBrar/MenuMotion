import { Chart } from "./Chart.tsx";
import { GeneratedLab } from "./GeneratedLab.tsx";
import { ReviewedLab } from "./ReviewedLab.tsx";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  evidenceBanner,
  filterResults,
  initialPreset,
  observedValues,
} from "../../../packages/lab-runtime/src/explorer.ts";
import type { Preset } from "../../../packages/lab-runtime/src/explorer.ts";
import { usesGeneratedFrame } from "./generated-frame.ts";
import {
  messageProblem,
  validLoad,
} from "../../../packages/lab-runtime/src/protocol.ts";
import type {
  LabMessage,
  LoadMessage,
} from "../../../packages/lab-runtime/src/protocol.ts";
import "./lab.css";

// No referrer is available (the host intentionally uses no-referrer). The allowlist
// matches the HTTP frame-ancestors policy, and the first valid host is pinned.
const HOST_ORIGINS = ["http://127.0.0.1:8000", "http://localhost:8000"];
function App() {
  const [load, setLoad] = useState<LoadMessage | null>(null);
  const [chapter, setChapter] = useState<string | null>(null);
  const [preset, setPreset] = useState<Preset>({});
  const [rows, setRows] = useState<Record<string, number[]>>({});
  const [paused, setPaused] = useState(false);
  const [error, setError] = useState("");
  const [workerFailed, setWorkerFailed] = useState(false);
  const host = useRef<string | null>(null);
  const generation = useRef(0);
  const workerRef = useRef<Worker | null>(null);
  const send = (message: LabMessage) => {
    if (host.current) parent.postMessage(message, host.current);
  };
  useEffect(() => {
    const receive = (event: MessageEvent<unknown>) => {
      const origin =
        host.current ?? HOST_ORIGINS.find((item) => item === event.origin);
      if (!origin || messageProblem(event, origin, parent, validLoad)) return;
      const incoming = event.data as LoadMessage;
      host.current = origin;
      // Invalidate replies for the previous document immediately.
      generation.current++;
      setLoad(incoming);
      setRows({});
      setChapter(incoming.chapter);
      setPaused(false);
      setError("");
      try {
        setPreset(
          incoming.lab.mode === "reviewed_simulation" ||
            usesGeneratedFrame(incoming.lab.mode)
            ? {}
            : initialPreset(incoming.lab, incoming.chapter, incoming.results),
        );
      } catch (reason) {
        const message = String(reason);
        setPreset({});
        setError(message);
        send({
          type: "menumotion.lab.error",
          version: 1,
          code: "invalid_controls",
          message,
        });
      }
    };
    window.addEventListener("message", receive);
    if (parent !== window)
      for (const origin of HOST_ORIGINS)
        parent.postMessage(
          { type: "menumotion.lab.ready", version: 1 },
          origin,
        );
    return () => window.removeEventListener("message", receive);
  }, []);
  useEffect(() => {
    if (
      !load ||
      load.lab.mode === "reviewed_simulation" ||
      usesGeneratedFrame(load.lab.mode)
    )
      return;
    let worker: Worker;
    try {
      worker = new Worker("/worker.js", { type: "module" });
      workerRef.current = worker;
      worker.onmessage = (
        event: MessageEvent<{ id: number; rows: Record<string, number[]> }>,
      ) => {
        if (event.data.id === generation.current) setRows(event.data.rows);
      };
      worker.onerror = () => setWorkerFailed(true);
    } catch {
      setWorkerFailed(true);
    }
    return () => {
      workerRef.current = null;
      worker?.terminate();
    };
  }, [load?.lab.mode]);
  useEffect(() => {
    if (
      !load ||
      load.lab.mode === "reviewed_simulation" ||
      usesGeneratedFrame(load.lab.mode) ||
      paused ||
      error
    )
      return;
    const id = ++generation.current;
    if (!workerRef.current || workerFailed) {
      setRows(filterResults(load.results, preset));
    } else {
      workerRef.current.postMessage({ id, results: load.results, preset });
    }
    send({ type: "menumotion.lab.state", version: 1, chapter, preset });
    return () => {
      generation.current++;
    };
  }, [load, preset, paused, error, chapter, workerFailed]);
  const selectChapter = (id: string | null) => {
    if (!load) return;
    try {
      setPreset(initialPreset(load.lab, id, load.results));
      setChapter(id);
      setPaused(false);
      setError("");
    } catch (reason) {
      setError(String(reason));
    }
  };
  const selected = load?.lab.chapters.find((item) => item.id === chapter);
  const charts =
    load?.lab.charts.filter(
      (item) => !selected?.chart || item.id === selected.chart,
    ) ?? [];
  const supported =
    load?.lab.mode === "data_explorer" &&
    load.lab.template === "csv_explorer@1";
  if (load && usesGeneratedFrame(load.lab.mode))
    return <GeneratedLab load={load} send={send} />;
  if (load?.lab.mode === "reviewed_simulation")
    return <ReviewedLab load={load} send={send} />;
  return (
    <>
      <header>
        <p>MenuMotion · Lab</p>
        <h1>Data explorer</h1>
      </header>
      <div
        className="evidence-banner"
        role="note"
        aria-label="Evidence status"
        data-testid="evidence-banner"
      >
        {evidenceBanner(load?.results ?? {})}
      </div>
      {!load ? (
        <main>
          <p role="status">Waiting for workspace results…</p>
        </main>
      ) : (
        <div className="shell">
          <nav aria-label="Lab chapters">
            <h2>Chapters</h2>
            <ol>
              {load.lab.chapters.map((item) => (
                <li key={item.id}>
                  <button
                    aria-current={chapter === item.id ? "step" : undefined}
                    onClick={() => selectChapter(item.id)}
                  >
                    {item.title}
                  </button>
                </li>
              ))}
            </ol>
          </nav>
          <main>
            <h2>{selected?.title ?? "Explore the data"}</h2>
            {selected && <p>{selected.viewer_goal}</p>}
            {!supported ? (
              <p role="alert">
                This template is unavailable. Choose the csv_explorer@1 data
                explorer to inspect existing rows.
              </p>
            ) : (
              <>
                <section aria-label="Data filters">
                  <h3>Filters</h3>
                  <p>
                    Each filter keeps rows at or below an observed value. Values
                    are never extrapolated. This chapter's own filters apply,
                    including preset values that are not shown.
                  </p>
                  {load.lab.params
                    .filter(
                      (param) =>
                        !selected ||
                        selected.visible_controls.includes(param.id),
                    )
                    .map((param) => {
                      const values = observedValues(param, load.results);
                      return (
                        <div className="filter" key={param.id}>
                          <label htmlFor={`filter-${param.id}`}>
                            {param.label} ≤ ({param.unit}){" "}
                            {param.assumed && (
                              <span className="badge">assumed</span>
                            )}
                          </label>
                          <select
                            id={`filter-${param.id}`}
                            disabled={!values.length}
                            value={preset[param.id] ?? ""}
                            onChange={(event) =>
                              setPreset({
                                ...preset,
                                [param.id]: Number(event.target.value),
                              })
                            }
                          >
                            {values.map((value) => (
                              <option value={value} key={value}>
                                {value}
                              </option>
                            ))}
                          </select>
                          <small>
                            {param.source
                              ? `Source: ${param.source}`
                              : "Source not supplied"}{" "}
                            · bounds {param.min}–{param.max}
                          </small>
                        </div>
                      );
                    })}
                  <button
                    aria-pressed={paused}
                    onClick={() => setPaused(!paused)}
                  >
                    {paused ? "Resume" : "Pause"}
                  </button>{" "}
                  <button onClick={() => selectChapter(chapter)}>Reset</button>
                  <p role="status">
                    {paused
                      ? "Paused · displayed rows are held until Resume."
                      : "Filtering observed rows only."}
                  </p>
                </section>
                {error && <p role="alert">{error}</p>}
                {workerFailed && (
                  <p role="status">
                    Chart processing is unavailable. Showing a static data
                    table.
                  </p>
                )}
                <section aria-label="Charts">
                  {charts.map((chart) => {
                    const data = Object.hasOwn(load.results, chart.dataset_id)
                      ? load.results[chart.dataset_id]
                      : undefined;
                    if (!data)
                      return (
                        <p role="alert" key={chart.id}>
                          Results unavailable for {chart.dataset_id}. Ask the
                          project owner to build canonical results.
                        </p>
                      );
                    const indices = rows[chart.dataset_id] ?? [];
                    return (
                      <Chart
                        key={chart.id}
                        chart={chart}
                        data={data}
                        rows={indices}
                        tableOnly={workerFailed}
                      />
                    );
                  })}
                </section>
              </>
            )}
            <section>
              <h3>Takeaway</h3>
              <p>
                {selected?.takeaway ??
                  "Inspect only the observations supplied with this project."}
              </p>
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
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
