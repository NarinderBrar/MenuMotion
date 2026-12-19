import { useEffect, useState } from "react";
import type {
  LoadMessage,
  LabMessage,
} from "../../../packages/lab-runtime/src/protocol.ts";
import {
  runSimulation,
  simulationPreset,
  SIMULATION_BANNER,
  SIMULATION_LIMITS,
  validateSimulation,
} from "../../../packages/lab-runtime/src/simulation.ts";
import type { SimulationOutput } from "../../../packages/lab-runtime/src/simulation.ts";
import type { Preset } from "../../../packages/lab-runtime/src/explorer.ts";
import { Chart } from "./Chart.tsx";

function needsFallback() {
  if (typeof Worker === "undefined") return true;
  try {
    return !document.createElement("canvas").getContext("webgl");
  } catch {
    return true;
  }
}
export function ReviewedLab({
  load,
  send,
}: {
  load: LoadMessage;
  send: (message: LabMessage) => void;
}) {
  const [chapter, setChapter] = useState(load.chapter);
  const [preset, setPreset] = useState<Preset>(() =>
    simulationPreset(load.lab, load.chapter),
  );
  const [fallback, setFallback] = useState(needsFallback);
  const [paused, setPaused] = useState(false);
  const [progress, setProgress] = useState([0, 1]);
  const [output, setOutput] = useState<SimulationOutput | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setChapter(load.chapter);
    setPreset(simulationPreset(load.lab, load.chapter));
    setPaused(false);
  }, [load]);
  useEffect(() => {
    setOutput(null);
    setError("");
    setProgress([0, 1]);
    if (paused) return;
    const abort = new AbortController();
    let worker: Worker | undefined;
    let timeout: ReturnType<typeof setTimeout> | undefined;
    const finish = (value: SimulationOutput) => {
      if (abort.signal.aborted) return;
      clearTimeout(timeout);
      setOutput(value);
      send({ type: "menumotion.lab.state", version: 1, chapter, preset });
    };
    const fail = (message: string) => {
      if (abort.signal.aborted) return;
      clearTimeout(timeout);
      setError(message);
      send({
        type: "menumotion.lab.error",
        version: 1,
        code: "simulation_failed",
        message,
      });
    };
    if (fallback) {
      void runSimulation(load.lab, preset, true, abort.signal, (done, total) =>
        setProgress([done, total]),
      )
        .then(finish)
        .catch((reason: unknown) => fail(String(reason)));
    } else {
      try {
        worker = new Worker("/reviewed-worker.js", { type: "module" });
        worker.onmessage = (
          event: MessageEvent<{
            progress?: number;
            total: number;
            output?: SimulationOutput;
            error?: string;
          }>,
        ) => {
          if (abort.signal.aborted) return;
          if (event.data.output) finish(event.data.output);
          else if (event.data.error) fail(event.data.error);
          else if (event.data.progress !== undefined)
            setProgress([event.data.progress, event.data.total]);
        };
        worker.onerror = () => {
          worker?.terminate();
          setFallback(true);
        };
        worker.postMessage({ id: 1, lab: load.lab, preset, fallback: false });
      } catch {
        setFallback(true);
      }
    }
    // An outer watchdog also kills a worker stalled inside a single trial.
    timeout = setTimeout(() => {
      abort.abort();
      worker?.terminate();
      setError("Simulation runtime limit exceeded");
    }, SIMULATION_LIMITS.runtimeMs + 1000);
    return () => {
      clearTimeout(timeout);
      abort.abort();
      worker?.terminate();
    };
  }, [load, chapter, preset, paused, fallback]);
  let configurationError = "";
  try {
    validateSimulation(load.lab, preset);
  } catch (reason) {
    configurationError = String(reason);
  }
  if (configurationError)
    return (
      <main>
        <h1>Reviewed simulation unavailable</h1>
        <div role="note" data-testid="evidence-banner">
          {SIMULATION_BANNER}
        </div>
        <p role="alert">
          {configurationError}. Use a supported model/version and parameter
          bounds.
        </p>
      </main>
    );
  const selected = load.lab.chapters.find((c) => c.id === chapter);
  const select = (id: string | null) => {
    setChapter(id);
    setPreset(simulationPreset(load.lab, id));
    setPaused(false);
  };
  return (
    <>
      <header>
        <p>MenuMotion · Lab</p>
        <h1>Feedback delay lab</h1>
      </header>
      <div
        className="evidence-banner"
        role="note"
        data-testid="evidence-banner"
      >
        {SIMULATION_BANNER}
      </div>
      {fallback && (
        <p role="status" data-testid="fallback-notice">
          Reduced seeded simulation on the main thread: WebGL or Workers
          unavailable. At most {SIMULATION_LIMITS.fallbackTrials} trials; the
          model and integration step are unchanged.
        </p>
      )}
      <div className="shell">
        <nav aria-label="Lab chapters">
          <h2>Chapters</h2>
          <ol>
            {load.lab.chapters.map((c) => (
              <li key={c.id}>
                <button
                  aria-current={c.id === chapter ? "step" : undefined}
                  onClick={() => select(c.id)}
                >
                  {c.title}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <main>
          <h2>{selected?.title ?? "Explore the model"}</h2>
          <p>{selected?.viewer_goal}</p>
          <section aria-label="Simulation controls">
            <h3>Parameters</h3>
            {load.lab.params
              .filter(
                (p) => !selected || selected.visible_controls.includes(p.id),
              )
              .map((p) => (
                <div className="filter" key={p.id}>
                  <label htmlFor={`simulation-${p.id}`}>
                    {p.label} ({p.unit}) · {preset[p.id]}{" "}
                    {(!p.source || p.assumed) && (
                      <span className="badge">assumed</span>
                    )}
                  </label>
                  <input
                    id={`simulation-${p.id}`}
                    type="range"
                    min={p.min}
                    max={p.max}
                    step={
                      [
                        "positionDelayTicks",
                        "headingDelayTicks",
                        "substeps",
                        "trials",
                        "efferenceCopy",
                      ].includes(p.id)
                        ? 1
                        : "any"
                    }
                    value={preset[p.id]}
                    onChange={(e) =>
                      setPreset({ ...preset, [p.id]: Number(e.target.value) })
                    }
                  />
                  <small>
                    {p.source
                      ? `Source: ${p.source}`
                      : "Source not supplied · assumed"}{" "}
                    · bounds {p.min}–{p.max}
                  </small>
                </div>
              ))}
            <button aria-pressed={paused} onClick={() => setPaused(!paused)}>
              {paused ? "Resume" : "Pause"}
            </button>{" "}
            <button onClick={() => select(chapter)}>Reset</button>
            <p role="status" data-testid="simulation-status">
              {paused
                ? "Paused · run cancelled"
                : output
                  ? `Complete · ${output.trials} seeded trials · G=${output.gain.toFixed(4)} ± ${output.gainStandardError.toFixed(4)} SE`
                  : error || `Running · ${progress[0]}/${progress[1]} trials`}
            </p>
            {!output && !paused && !error && (
              <progress
                aria-label="Simulation progress"
                value={progress[0]}
                max={progress[1]}
              />
            )}
            {error && <p role="alert">{error}</p>}
          </section>
          {output && (
            <section aria-label="Charts">
              {load.lab.charts
                .filter((c) => !selected || c.id === selected.chart)
                .map((chart) => (
                  <Chart
                    key={chart.id}
                    chart={chart}
                    data={output.data}
                    rows={output.data.columns.timeS!.map((_, i) => i)}
                    tableOnly={false}
                    simulated
                  />
                ))}
            </section>
          )}
          <section>
            <h3>Takeaway</h3>
            <p>{selected?.takeaway}</p>
          </section>
          <section>
            <h3>Assumptions</h3>
            <p>
              Gaussian measurement noise; fixed precision, no camera
              recalibration. Seed {load.lab.seed}; model{" "}
              {load.lab.model_version}. Reference tolerances await domain
              review.
            </p>
            <ul>
              {load.lab.assumptions.map((a, i) => (
                <li key={i}>{a}</li>
              ))}
            </ul>
          </section>
          <section>
            <h3>Reference cases</h3>
            {output?.references.length ? (
              <ul>
                {output.references.map((r, i) => (
                  <li key={i}>
                    {r.metric}: {r.actual.toPrecision(6)} ·{" "}
                    {r.passed ? "pass" : "FAIL"} · {r.source}
                  </li>
                ))}
              </ul>
            ) : (
              <p>No reference checks declared for this run.</p>
            )}
          </section>
        </main>
      </div>
    </>
  );
}
