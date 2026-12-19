import assert from "node:assert/strict";
import test from "node:test";
import { spawnSync } from "node:child_process";
import { Worker } from "node:worker_threads";
import { once } from "node:events";
import {
  DEFAULT_PARAMS,
  freeMotionMsdUm2,
  makeRng,
  simulate,
} from "../src/index.ts";
import type { Params } from "../src/index.ts";
import { runRequest } from "../src/protocol.ts";
import { CASES } from "./cases.ts";

// Engineering equivalence only, not domain/reference acceptance tolerances.
const ATOL = 1e-9,
  RTOL = 1e-10;
function equivalent(actual: unknown, expected: unknown, path = "reply"): void {
  if (typeof expected === "number") {
    assert.equal(typeof actual, "number", path);
    assert.ok(Number.isFinite(actual), path);
    assert.ok(
      Math.abs((actual as number) - expected) <=
        ATOL + RTOL * Math.abs(expected),
      path,
    );
  } else if (expected !== null && typeof expected === "object") {
    assert.ok(actual !== null && typeof actual === "object", path);
    assert.equal(Array.isArray(actual), Array.isArray(expected), path);
    assert.deepEqual(Object.keys(actual), Object.keys(expected), path);
    for (const key of Object.keys(expected))
      equivalent(
        (actual as Record<string, unknown>)[key],
        (expected as Record<string, unknown>)[key],
        `${path}.${key}`,
      );
  } else assert.equal(actual, expected, path);
}
function cli(input: string) {
  return spawnSync(
    process.execPath,
    [
      "--experimental-strip-types",
      new URL("../scripts/run.ts", import.meta.url).pathname,
    ],
    { input, encoding: "utf8", timeout: 20000, maxBuffer: 8 * 1024 * 1024 },
  );
}

test("SFC32 fixed uint32 vector, stream isolation, normal cache and zero seed", () => {
  const rng = makeRng(42);
  assert.deepEqual(
    Array.from({ length: 8 }, () => rng.next() * 2 ** 32),
    [
      2349706797, 3677427566, 3920156537, 1789753575, 2383444258, 2206988621,
      81014891, 3523786594,
    ],
  );
  const a = makeRng(0),
    b = makeRng(0);
  const normals = Array.from({ length: 10000 }, () => a.gaussian());
  assert.deepEqual(
    normals,
    Array.from({ length: 10000 }, () => b.gaussian()),
  );
  const mean = normals.reduce((sum, x) => sum + x, 0) / normals.length;
  const variance =
    normals.reduce((sum, x) => sum + x * x, 0) / normals.length - mean ** 2;
  assert.ok(Math.abs(mean) < 0.04);
  assert.ok(Math.abs(variance - 1) < 0.06);
  assert.notEqual(makeRng(0).next(), makeRng(1).next());
  for (const seed of [-1, 2 ** 32, 1.5, NaN, Infinity])
    assert.throws(() => makeRng(seed));
});

test("reject invalid fields, nonfinite values, fractional ticks and excess work/output", () => {
  const small = { trials: 2, trajectoryTrials: 0 };
  const changes = [
    { memoryTimeS: 0 },
    { speedUmPerS: -1 },
    { targetDistanceUm: 5 },
    { captureRadiusUm: 0 },
    { durationS: 0.15 },
    { durationS: 0 },
    { tickS: 0.0001 },
    { substeps: 0 },
    { substeps: 1.2 },
    { positionDelayTicks: 271 },
    { headingDelayTicks: -1 },
    { headingNoiseRad: NaN },
    { positionNoiseUm: Infinity },
    { maxTurnRadPerTick: 4 },
    { translationalDiffusionUm2PerS: -1 },
    { efferenceCopy: 1 },
    { surprise: true },
    { speedUmPerS: undefined },
  ];
  for (const change of changes)
    assert.throws(
      () => simulate({ ...DEFAULT_PARAMS, ...change } as Params, 42, small),
      JSON.stringify(change),
    );
  for (const options of [
    { trials: 0, trajectoryTrials: 0 },
    { trials: 8193, trajectoryTrials: 0 },
    { trials: 1, trajectoryTrials: 2 },
    { trials: 2.5, trajectoryTrials: 0 },
    { trials: 8192, trajectoryTrials: 0, extra: 1 },
  ])
    assert.throws(() => simulate(DEFAULT_PARAMS, 42, options));
  assert.throws(
    () =>
      simulate({ ...DEFAULT_PARAMS, substeps: 32 }, 42, {
        trials: 8192,
        trajectoryTrials: 0,
      }),
    /work budget/,
  );
  assert.throws(
    () =>
      simulate({ ...DEFAULT_PARAMS, durationS: 120, tickS: 0.01 }, 42, {
        trials: 16,
        trajectoryTrials: 16,
      }),
    /trajectory budget/,
  );
  for (const bad of [
    null,
    {},
    [],
    { ...CASES[0], id: -1 },
    { ...CASES[0], params: null },
    { ...CASES[0], options: undefined },
    { ...CASES[0], extra: 1 },
  ])
    assert.equal(runRequest(bad).ok, false);
});

test("pure repeated runs, seed sensitivity, sampling-independent core, pulse/capture invariants", () => {
  const request = CASES[0]!;
  const before = structuredClone(request);
  const a = simulate(request.params, request.seed, request.options);
  assert.deepEqual(a, simulate(request.params, request.seed, request.options));
  assert.deepEqual(request, before);
  assert.notDeepEqual(a, simulate(request.params, 43, request.options));
  const noPaths = simulate(request.params, request.seed, {
    ...request.options,
    trajectoryTrials: 0,
  });
  assert.deepEqual(noPaths.feedbackCaptureTimeS, a.feedbackCaptureTimeS);
  assert.ok(a.feedbackCaptured.some(Boolean));
  assert.ok(a.yokedCaptured.some((captured) => !captured));
  for (const path of a.trajectories) {
    assert.equal(path.feedback.xUm.length, a.timeS.length);
    assert.equal(path.turnRad.length, a.timeS.length - 1);
    assert.ok(
      path.turnRad.every(
        (turn) => Math.abs(turn) <= request.params.maxTurnRadPerTick,
      ),
    );
    for (const [series, capture, hit] of [
      [
        path.feedback,
        a.feedbackCaptureTimeS[path.trial]!,
        a.feedbackCaptured[path.trial],
      ],
      [
        path.yoked,
        a.yokedCaptureTimeS[path.trial]!,
        a.yokedCaptured[path.trial],
      ],
    ] as const) {
      if (!hit) continue;
      const tick = Math.ceil(capture / request.params.tickS - 1e-10);
      assert.ok(
        series.xUm[tick]! ** 2 + series.yUm[tick]! ** 2 <=
          request.params.captureRadiusUm ** 2,
      );
      assert.ok(series.xUm.slice(tick).every((x) => x === series.xUm[tick]));
      assert.ok(series.yUm.slice(tick).every((y) => y === series.yUm[tick]));
    }
  }
  for (const [times, captured] of [
    [a.feedbackCaptureTimeS, a.feedbackCaptured],
    [a.yokedCaptureTimeS, a.yokedCaptured],
  ] as const)
    times.forEach((t, i) => {
      assert.ok(t > 0 && t <= request.params.durationS);
      if (!captured[i]) assert.equal(t, request.params.durationS);
    });
  assert.equal(
    a.summary.gain,
    1 - a.summary.feedbackRestrictedMeanS / a.summary.yokedRestrictedMeanS,
  );
  assert.equal(
    simulate(DEFAULT_PARAMS, 0, { trials: 1, trajectoryTrials: 0 }).summary
      .gainStandardError,
    null,
  );
});

test("free ABP closed form, short-time and diffusion-only limits; sampled free motion", () => {
  assert.ok(Math.abs(freeMotionMsdUm2(2.58) - 492.7433424427178) < 1e-10);
  assert.equal(freeMotionMsdUm2(0), 0);
  assert.equal(freeMotionMsdUm2(3, 0), 4 * 0.29 * 3);
  assert.ok(Math.abs(freeMotionMsdUm2(1e-8, 10, 2.58, 0) / 1e-14 - 1) < 1e-8);
  assert.throws(() => freeMotionMsdUm2(-1));
  const p = {
    ...DEFAULT_PARAMS,
    maxTurnRadPerTick: 0,
    targetDistanceUm: 10000,
    captureRadiusUm: 0.001,
    durationS: 2.58,
    tickS: 0.01,
    substeps: 4,
  };
  const result = simulate(p, 1234, { trials: 2048, trajectoryTrials: 0 });
  const analytic = freeMotionMsdUm2(p.durationS);
  // Finite-ensemble smoke check, separate from engineering equivalence tolerance.
  for (const msd of [result.feedbackMsdUm2.at(-1)!, result.yokedMsdUm2.at(-1)!])
    assert.ok(
      Math.abs(msd / analytic - 1) < 0.05,
      `sampled MSD ${msd}, analytic ${analytic}`,
    );
  assert.ok(result.feedbackCaptured.every((hit) => !hit));
});

test(
  "Node CLI and actual worker entry match across seeds, delays, efference and free motion",
  { timeout: 30000 },
  async () => {
    const worker = new Worker(new URL("./worker-harness.ts", import.meta.url));
    try {
      for (const request of CASES) {
        const node = cli(JSON.stringify(request));
        assert.equal(node.status, 0, node.stderr);
        assert.equal(
          cli(JSON.stringify(request)).stdout,
          node.stdout,
          "Node JSON is byte-identical across processes",
        );
        const pending = once(worker, "message");
        worker.postMessage(request);
        const [reply] = await pending;
        equivalent(reply, JSON.parse(node.stdout));
        equivalent(reply, runRequest(request));
      }
      const pending = once(worker, "message");
      worker.postMessage({ id: 99, params: {} });
      assert.deepEqual((await pending)[0], {
        id: 99,
        ok: false,
        error: "invalid_request",
      });
    } finally {
      await worker.terminate();
    }
  },
);

test("CLI invalid JSON, oversized input and invalid model fail without stack traces", () => {
  for (const input of [
    "{",
    "x".repeat(16385),
    JSON.stringify({ ...CASES[0], seed: -1 }),
  ]) {
    const result = cli(input);
    assert.equal(result.status, 1);
    assert.equal(JSON.parse(result.stdout).error, "invalid_request");
    assert.equal(result.stderr, "");
  }
});
