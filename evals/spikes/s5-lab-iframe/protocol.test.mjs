import assert from "node:assert/strict";
import test from "node:test";
import {
  CHECKS,
  HOST_ORIGIN,
  messageProblem,
  validReport,
  validRun,
} from "./protocol.mjs";

const report = () => ({
  type: "report",
  checks: CHECKS.map((name) => ({ name, pass: true, detail: "" })),
});

test("S5 report requires every unique check and typed fields", () => {
  assert.equal(validReport(report()), true);
  for (const data of [
    null,
    {},
    { type: "report", checks: [] },
    { ...report(), extra: true },
  ]) {
    assert.equal(validReport(data), false);
  }
  for (const update of [
    (checks) => checks.pop(),
    (checks) => {
      checks[1] = checks[0];
    },
    (checks) => {
      checks[0].pass = "true";
    },
    (checks) => {
      checks[0].detail = "x".repeat(2049);
    },
    (checks) => {
      checks[0].extra = 1;
    },
    (checks) => {
      checks[0] = null;
    },
  ]) {
    const data = report();
    update(data.checks);
    assert.equal(validReport(data), false);
  }
  const failed = report();
  failed.checks[0].pass = false;
  assert.equal(
    validReport(failed),
    true,
    "failed checks must reach the host for display",
  );
});

test("S5 run rejects unknown fields and malformed messages", () => {
  assert.equal(validRun({ type: "run" }), true);
  for (const data of [
    null,
    [],
    "run",
    { type: "run", extra: true },
    { type: "other" },
  ]) {
    assert.equal(validRun(data), false);
  }
});

test("S5 message guard validates origin, source window and schema", () => {
  const parent = {};
  const event = { origin: HOST_ORIGIN, source: parent, data: { type: "run" } };
  assert.equal(messageProblem(event, HOST_ORIGIN, parent, validRun), null);
  assert.equal(
    messageProblem(
      { ...event, origin: "http://foreign.invalid" },
      HOST_ORIGIN,
      parent,
      validRun,
    ),
    "origin",
  );
  assert.equal(
    messageProblem({ ...event, source: {} }, HOST_ORIGIN, parent, validRun),
    "source",
  );
  assert.equal(
    messageProblem(
      { ...event, data: { type: "run", extra: true } },
      HOST_ORIGIN,
      parent,
      validRun,
    ),
    "schema",
  );
});
