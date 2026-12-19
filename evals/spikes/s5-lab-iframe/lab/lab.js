import { HOST_ORIGIN, messageProblem, validRun } from "./protocol.mjs";

const checks = [];
const record = (name, pass, detail = "") => checks.push({ name, pass, detail });
window.__messageStats = { origin: 0, source: 0, schema: 0, accepted: 0 };
let running = false;

async function blocked(name, directive, attempt) {
  let cleanup = () => {};
  let listener;
  let timer;
  try {
    const violation = new Promise((resolve, reject) => {
      listener = (event) => {
        if (event.effectiveDirective.startsWith(directive)) resolve(event);
      };
      document.addEventListener("securitypolicyviolation", listener);
      timer = setTimeout(
        () => reject(new Error("No matching CSP violation")),
        5000,
      );
    });
    try {
      cleanup = attempt() ?? cleanup;
    } catch (error) {
      if (!(error instanceof EvalError || error instanceof DOMException))
        throw error;
    }
    const event = await violation;
    record(name, true, `${event.effectiveDirective}: ${event.blockedURI}`);
  } catch (error) {
    record(name, false, String(error));
  } finally {
    clearTimeout(timer);
    document.removeEventListener("securitypolicyviolation", listener);
    cleanup();
  }
}

async function run() {
  try {
    let isolated = false;
    try {
      void parent.document.body;
    } catch (error) {
      isolated = error.name === "SecurityError";
    }
    record("parent DOM isolated", isolated);
    record(
      "bundled stylesheet loaded",
      getComputedStyle(document.body).getPropertyValue("--s5-asset").trim() ===
        "loaded",
    );
    const worker = new Worker("./worker.js");
    try {
      const reply = await new Promise((resolve, reject) => {
        const timer = setTimeout(
          () => reject(new Error("Worker timed out")),
          5000,
        );
        worker.onmessage = (event) => {
          clearTimeout(timer);
          resolve(event.data);
        };
        worker.onerror = (event) => {
          clearTimeout(timer);
          reject(new Error(event.message));
        };
        worker.postMessage({ type: "ping", value: 41 });
      });
      record(
        "built worker computes",
        reply?.type === "pong" && reply.value === 42,
        JSON.stringify(reply),
      );
    } finally {
      worker.terminate();
    }
    await blocked("inline script blocked", "script-src", () => {
      const script = document.createElement("script");
      script.textContent = "window.__inlineRan = true";
      document.body.append(script);
      return () => script.remove();
    });
    // Some WebKit builds throw EvalError without dispatching a CSP violation event.
    let evalBlocked = false;
    try {
      // Deliberate forbidden execution probe; never evaluates manuscript input.
      new Function("window.__evalRan = true")();
    } catch (error) {
      evalBlocked = error instanceof EvalError;
    }
    record(
      "eval blocked",
      evalBlocked && !window.__evalRan,
      "EvalError required; forbidden code must not run",
    );
    await blocked("blob worker blocked", "worker-src", () => {
      const url = URL.createObjectURL(
        new Blob(["postMessage('forbidden')"], { type: "text/javascript" }),
      );
      let worker;
      try {
        worker = new Worker(url);
      } finally {
        URL.revokeObjectURL(url);
      }
      return () => worker?.terminate();
    });
    await blocked("cross-origin fetch blocked", "connect-src", () => {
      fetch(`${HOST_ORIGIN}/forbidden-probe`).catch(() => {});
    });
    if (window.__inlineRan || window.__evalRan)
      throw new Error("Forbidden script executed");
  } catch (error) {
    // Missing required checks make the final report invalid and fail the runner.
    console.error(error);
  }
  parent.postMessage({ type: "report", checks }, HOST_ORIGIN);
}

window.addEventListener("message", (event) => {
  const problem = messageProblem(event, HOST_ORIGIN, parent, validRun);
  if (problem) {
    window.__messageStats[problem]++;
    console.info(`S5 lab rejected ${problem}`);
    return;
  }
  window.__messageStats.accepted++;
  if (running) return;
  running = true;
  void run();
});
