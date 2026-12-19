import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { DEFAULT_PARAMS, freeMotionMsdUm2, simulate } from "../src/index.ts";
import { MODES, PROPOSAL, SUMMARY_PARAMS } from "../reference/cases.ts";
import {
  batchedGain,
  halfDecay,
  loadTolerances,
  meanSe,
  runReferences,
} from "../reference/runner.ts";

test("reference suite reproduces declared values using the single tolerance policy", () => {
  const policy = loadTolerances();
  assert.deepEqual(
    policy,
    JSON.parse(
      readFileSync(
        new URL("../reference/tolerances.json", import.meta.url),
        "utf8",
      ),
    ),
  );
  const report = runReferences("ci", policy);
  assert.equal(report.trialsPerGainPoint, 128);
  assert.equal(report.freeTrials, 256);
  assert.equal(report.results.length, 14);
  assert.equal(report.points.length, 12);
  assert.ok(
    report.passed,
    JSON.stringify(report.results.filter((r) => !r.passed)),
  );
  for (const row of report.results) {
    assert.equal(row.status, policy.status);
    assert.deepEqual(Object.keys(row.reference).sort(), [
      "expected",
      "metric",
      "params",
      "source",
      "tolerance",
    ]);
    assert.ok(row.reference.source.length > 30);
    assert.ok(Object.values(row.reference.params).every(Number.isFinite));
    assert.equal(
      row.passed,
      Math.abs(row.actual - row.reference.expected) <= row.reference.tolerance,
    );
    assert.ok(Number.isFinite(row.standardError) && row.standardError >= 0);
    assert.ok(row.runtimeMs >= 0);
  }
  assert.equal(PROPOSAL.reference, null);
  assert.equal(
    PROPOSAL.status,
    "pending: proposal values not available/authorised",
  );
  assert.equal(SUMMARY_PARAMS.headingNoiseRad, (10 * Math.PI) / 180);
  assert.notEqual(
    SUMMARY_PARAMS.headingNoiseRad,
    DEFAULT_PARAMS.headingNoiseRad,
  );
  assert.ok(
    Math.abs(SUMMARY_PARAMS.positionNoiseUm - 0.03559661835748792) < 1e-12,
  );
  assert.deepEqual(
    MODES.map((mode) => mode.expected),
    [0.46, 0.59, 1.26, 0.43],
  );
  // Tightening the file's rules changes acceptance without changing runner code.
  const strict = structuredClone(policy);
  for (const rule of Object.values(strict.rules)) {
    rule.absolute = 0;
    rule.seMultiplier = 0;
  }
  assert.equal(runReferences("ci", strict).passed, false);
});

test("free MSD matches an independent velocity-correlation quadrature", () => {
  const tau = DEFAULT_PARAMS.memoryTimeS;
  const t = tau * 2;
  const intervals = 10000,
    h = t / intervals;
  // Simpson integration of 2 v² ∫(t-s) exp(-s/τ) ds, plus 4 Dt t.
  let integral = 0;
  for (let i = 0; i <= intervals; i++) {
    const s = i * h;
    integral +=
      (i === 0 || i === intervals ? 1 : i % 2 ? 4 : 2) *
      (t - s) *
      Math.exp(-s / tau);
  }
  const expected =
    4 * DEFAULT_PARAMS.translationalDiffusionUm2PerS * t +
    (2 * DEFAULT_PARAMS.speedUmPerS ** 2 * integral * h) / 3;
  const allowance = loadTolerances().rules.numerical.absolute;
  assert.ok(Math.abs(freeMotionMsdUm2(t) - expected) <= allowance);
});

test("half-decay uses first log-delay crossing and propagates independent errors", () => {
  const zero = { delay: 0, gain: 0.4, se: 0.01 };
  const points = [
    { delay: 0.5, gain: 0.3, se: 0.02 },
    { delay: 2, gain: 0.1, se: 0.03 },
  ];
  const result = halfDecay(zero, points);
  assert.ok(Math.abs(result.value - 1) < 1e-12);
  assert.deepEqual(result.bracket, [0.5, 2]);
  const propagated =
    Math.sqrt(
      (0.25 * 0.02 ** 2 + 0.25 * 0.03 ** 2 + 0.25 * 0.01 ** 2) / 0.2 ** 2,
    ) * Math.log(4);
  assert.ok(Math.abs(result.se - propagated) < 1e-12);
  assert.throws(() => halfDecay(zero, points.slice(0, 1)), /not bracketed/);
  assert.throws(() => halfDecay({ ...zero, gain: 0 }, points), /Nonpositive/);
  assert.deepEqual(meanSe([1, 2, 3]), { mean: 2, se: Math.sqrt(1 / 3) });
  assert.throws(() => meanSe([1]));
  assert.throws(() => meanSe([1, NaN]));
});

test("batching preserves core trial indices and paired gain SE", () => {
  const expected = simulate(DEFAULT_PARAMS, 42, {
    trials: 256,
    trajectoryTrials: 0,
  }).summary;
  const actual = batchedGain({ ...DEFAULT_PARAMS }, 42, 256);
  assert.equal(actual.gain, expected.gain);
  assert.ok(Math.abs(actual.se - expected.gainStandardError!) < 1e-14);
});
