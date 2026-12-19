import { LAB_ORIGIN, messageProblem, validReport } from "./protocol.mjs";

const frame = document.getElementById("lab");
const out = document.getElementById("out");
window.__messageStats = { origin: 0, source: 0, schema: 0, accepted: 0 };

window.addEventListener("message", async (event) => {
  const problem = messageProblem(
    event,
    LAB_ORIGIN,
    frame.contentWindow,
    validReport,
  );
  if (problem) {
    window.__messageStats[problem]++;
    console.info(`S5 host rejected ${problem}`);
    return;
  }
  window.__messageStats.accepted++;
  const report = {
    spike: "S5",
    userAgent: navigator.userAgent,
    timestamp: new Date().toISOString(),
    checks: event.data.checks,
  };
  window.__report = report;
  const pass = report.checks.every((check) => check.pass);
  document.getElementById("status").textContent = pass ? "PASS" : "FAIL";
  out.textContent = JSON.stringify(report, null, 2);
  try {
    const response = await fetch("/report", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(report),
    });
    if (!response.ok) throw new Error(`Report HTTP ${response.status}`);
    window.__reportSaved = true;
  } catch (error) {
    out.textContent += `\nReport save failed: ${error}`;
  }
});

function start() {
  frame.contentWindow.postMessage({ type: "run" }, LAB_ORIGIN);
}
frame.addEventListener("load", start);
// Handles a cached iframe that finished loading before this module executed.
start();
