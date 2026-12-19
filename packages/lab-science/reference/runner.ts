import { readFileSync } from "node:fs";
import { performance } from "node:perf_hooks";
import {
  DEFAULT_PARAMS,
  MODEL_VERSION,
  freeMotionMsdUm2,
  simulate,
} from "../src/index.ts";
import {
  EXAMPLE_SOURCE,
  FORMULA_SOURCE,
  MODES,
  PROPOSAL,
  REVIEW_STATUS,
  SUMMARY_PARAMS,
  numericParams,
} from "./cases.ts";
import type { Params } from "../src/index.ts";
import type { CaseResult, RuleName } from "./cases.ts";

export interface TolerancePolicy {
  status: string;
  reviewer: string | null;
  rules: Record<
    RuleName,
    { absolute: number; seMultiplier: number; rationale: string }
  >;
}
export function loadTolerances(): TolerancePolicy {
  const policy = JSON.parse(
    readFileSync(new URL("./tolerances.json", import.meta.url), "utf8"),
  ) as TolerancePolicy;
  for (const key of [
    "roundedMsd",
    "numerical",
    "shortLimit",
    "longLimit",
    "freeMsd",
    "heading",
    "gain",
    "halfDecay",
  ] as const) {
    const rule = policy.rules[key];
    if (
      !rule ||
      !Number.isFinite(rule.absolute) ||
      rule.absolute < 0 ||
      !Number.isFinite(rule.seMultiplier) ||
      rule.seMultiplier < 0 ||
      !rule.rationale
    )
      throw new Error(`Invalid tolerance: ${key}`);
  }
  if (!policy.status || (policy.status !== REVIEW_STATUS && !policy.reviewer))
    throw new Error("Review status requires a named reviewer");
  return policy;
}
export function meanSe(values: number[]) {
  if (values.length < 2 || !values.every(Number.isFinite))
    throw new Error("At least two finite samples required");
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  const se = Math.sqrt(
    values.reduce((a, b) => a + (b - mean) ** 2, 0) /
      (values.length * (values.length - 1)),
  );
  return { mean, se };
}
/** Preserve global trial indices while keeping every call below the core work budget. */
export function batchedGain(params: Params, seed: number, trials: number) {
  const feedback: number[] = [],
    yoked: number[] = [];
  for (let offset = 0; offset < trials; offset += 128) {
    const result = simulate(
      params,
      (seed + Math.imul(offset, 0x9e3779b1)) >>> 0,
      { trials: Math.min(128, trials - offset), trajectoryTrials: 0 },
    );
    feedback.push(...result.feedbackCaptureTimeS);
    yoked.push(...result.yokedCaptureTimeS);
  }
  const rf = meanSe(feedback).mean,
    ry = meanSe(yoked).mean;
  const se = meanSe(
    feedback.map((f, i) => (f - rf) / ry - (rf * (yoked[i]! - ry)) / ry ** 2),
  ).se;
  return { gain: 1 - rf / ry, se };
}
export interface Point {
  delay: number;
  gain: number;
  se: number;
}
/** First downward crossing; same log-delay interpolation as the source page.
 * Independent ensembles at each point and at zero permit delta propagation.
 */
export function halfDecay(zero: Point, points: Point[]) {
  const half = zero.gain / 2;
  if (zero.gain <= 0) throw new Error("Nonpositive zero-delay gain");
  for (let i = 0; i < points.length; i++) {
    const b = points[i]!;
    const a = i === 0 ? zero : points[i - 1]!;
    if (b.gain > half) continue;
    const difference = a.gain - b.gain;
    const width = Math.log(b.delay / Math.max(a.delay, 0.02));
    const fraction = (a.gain - half) / difference;
    const value = Math.max(a.delay, 0.02) * Math.exp(width * fraction);
    // If a=zero its derivative also includes the threshold's dependence on zero.
    const dA = (half - b.gain) / difference ** 2;
    const dB = (a.gain - half) / difference ** 2;
    const dZero = -0.5 / difference;
    const variance =
      i === 0
        ? (dA + dZero) ** 2 * zero.se ** 2 + dB ** 2 * b.se ** 2
        : dA ** 2 * a.se ** 2 + dB ** 2 * b.se ** 2 + dZero ** 2 * zero.se ** 2;
    return {
      value,
      se: value * width * Math.sqrt(variance),
      bracket: [a.delay, b.delay],
    };
  }
  throw new Error("Half-decay not bracketed; cannot claim agreement");
}
export function runReferences(
  profile: "ci" | "long" = "ci",
  policy = loadTolerances(),
) {
  const started = performance.now();
  const trials = profile === "long" ? 4096 : 128;
  const freeTrials = profile === "long" ? 2048 : 256;
  const results: CaseResult[] = [];
  function add(
    id: string,
    metric: string,
    expected: number,
    actual: number,
    ruleName: RuleName,
    params: Record<string, number>,
    se = 0,
    runtimeMs = 0,
    source = FORMULA_SOURCE,
  ) {
    const rule = policy.rules[ruleName];
    const tolerance = rule.absolute + rule.seMultiplier * se;
    results.push({
      id,
      status: policy.status,
      evidence:
        source === FORMULA_SOURCE ? "closed_form" : "model_self_consistency",
      reference: { params, metric, expected, tolerance, source },
      actual,
      standardError: se,
      runtimeMs,
      passed:
        Number.isFinite(actual) &&
        Number.isFinite(tolerance) &&
        Math.abs(actual - expected) <= tolerance,
    });
  }
  const p = DEFAULT_PARAMS;
  const tau = p.memoryTimeS,
    v = p.speedUmPerS,
    dt = p.translationalDiffusionUm2PerS;
  const analyticParams = {
    memoryTimeS: tau,
    speedUmPerS: v,
    translationalDiffusionUm2PerS: dt,
  };
  add("msd-rounded", "MSD_um2", 492.7, freeMotionMsdUm2(tau), "roundedMsd", {
    ...analyticParams,
    timeS: tau,
  });
  add(
    "msd-exact",
    "MSD_um2",
    4 * dt * tau + (2 * v ** 2 * tau ** 2) / Math.E,
    freeMotionMsdUm2(tau),
    "numerical",
    { ...analyticParams, timeS: tau },
  );
  add("msd-zero", "MSD_um2", 0, freeMotionMsdUm2(0), "numerical", {
    ...analyticParams,
    timeS: 0,
  });
  const short = tau * 1e-6;
  // Long-time evaluation stays inside the core's diagnostic time bound.
  const longTau = 0.5,
    longTime = longTau * 1e6;
  add(
    "msd-short",
    "active_MSD_over_v2t2",
    1,
    freeMotionMsdUm2(short, v, tau, 0) / (v * short) ** 2,
    "shortLimit",
    { ...analyticParams, translationalDiffusionUm2PerS: 0, timeS: short },
  );
  add(
    "msd-long",
    "MSD_over_4Deff_t",
    1,
    freeMotionMsdUm2(longTime, v, longTau, dt) /
      (4 * (dt + (v ** 2 * longTau) / 2) * longTime),
    "longLimit",
    { ...analyticParams, memoryTimeS: longTau, timeS: longTime },
  );
  add(
    "passive",
    "MSD_um2",
    4 * dt * tau,
    freeMotionMsdUm2(tau, 0, tau, dt),
    "numerical",
    { ...analyticParams, speedUmPerS: 0, timeS: tau },
  );
  const freeStart = performance.now();
  const displacements: number[] = [],
    correlations: number[] = [];
  const freeParams = {
    ...p,
    durationS: tau,
    tickS: 0.01,
    maxTurnRadPerTick: 0,
    targetDistanceUm: 10000,
    captureRadiusUm: 0.000001,
  };
  for (let block = 0; block < freeTrials / 16; block++) {
    const result = simulate(
      freeParams,
      (1234 + Math.imul(block * 16, 0x9e3779b1)) >>> 0,
      { trials: 16, trajectoryTrials: 16 },
    );
    if (result.feedbackCaptured.some(Boolean))
      throw new Error("Free-motion sample absorbed");
    for (const path of result.trajectories) {
      const f = path.feedback;
      displacements.push(
        (f.xUm.at(-1)! - f.xUm[0]!) ** 2 + (f.yUm.at(-1)! - f.yUm[0]!) ** 2,
      );
      correlations.push(Math.cos(f.headingRad.at(-1)! - f.headingRad[0]!));
    }
  }
  const msd = meanSe(displacements),
    heading = meanSe(correlations);
  const freeMs = performance.now() - freeStart;
  add(
    "sampled-free-msd",
    "MSD_um2",
    freeMotionMsdUm2(tau),
    msd.mean,
    "freeMsd",
    { ...numericParams(freeParams), seed: 1234, trials: freeTrials },
    msd.se,
    freeMs,
  );
  add(
    "sampled-heading",
    "heading_autocorrelation",
    Math.exp(-1),
    heading.mean,
    "heading",
    { ...numericParams(freeParams), seed: 1234, trials: freeTrials },
    heading.se,
    freeMs,
  );
  const points: {
    mode: string;
    requestedDelay: number;
    actualDelay: number;
    gain: number;
    se: number;
    runtimeMs: number;
    seed: number;
  }[] = [];
  function gain(params: typeof SUMMARY_PARAMS, seed: number) {
    const start = performance.now();
    const summary = batchedGain(params, seed, trials);
    return { delay: 0, ...summary, runtimeMs: performance.now() - start };
  }
  const zero = gain(SUMMARY_PARAMS, 42);
  add(
    "summary-zero",
    "G",
    0.45,
    zero.gain,
    "gain",
    { ...numericParams(SUMMARY_PARAMS), seed: 42, trials },
    zero.se,
    zero.runtimeMs,
    EXAMPLE_SOURCE,
  );
  const defaults = gain({ ...p }, 43);
  add(
    "default-zero",
    "G",
    0.45,
    defaults.gain,
    "gain",
    { ...numericParams(p), seed: 43, trials },
    defaults.se,
    defaults.runtimeMs,
    `${EXAMPLE_SOURCE}; approximate low-noise range 5–30°, core uses 4.7°`,
  );
  for (const [modeIndex, mode] of MODES.entries()) {
    const modeStart = performance.now();
    const curve: Point[] = [];
    for (const [index, delay] of mode.delays.entries()) {
      const ticks = Math.round((delay * tau) / p.tickS);
      const seed = 1000 + modeIndex * 100 + index;
      const point = gain(
        {
          ...SUMMARY_PARAMS,
          positionDelayTicks: mode.position ? ticks : 0,
          headingDelayTicks: mode.heading ? ticks : 0,
          efferenceCopy: mode.efference,
        },
        seed,
      );
      point.delay = (ticks * p.tickS) / tau;
      curve.push(point);
      points.push({
        mode: mode.id,
        requestedDelay: delay,
        actualDelay: point.delay,
        gain: point.gain,
        se: point.se,
        runtimeMs: point.runtimeMs,
        seed,
      });
    }
    const estimate = halfDecay(zero, curve);
    add(
      `half-${mode.id}`,
      "half_decay_tauR",
      mode.expected,
      estimate.value,
      "halfDecay",
      {
        ...numericParams(SUMMARY_PARAMS),
        trials,
        modeIndex,
        zeroSeed: 42,
        positionAged: Number(mode.position),
        headingAged: Number(mode.heading),
        efferenceCopy: Number(mode.efference),
        ...Object.fromEntries(
          mode.delays.flatMap((delay, index) => [
            [`delayTicks${index}`, Math.round((delay * tau) / p.tickS)],
            [`seed${index}`, 1000 + modeIndex * 100 + index],
          ]),
        ),
      },
      estimate.se,
      performance.now() - modeStart,
      EXAMPLE_SOURCE,
    );
  }
  return {
    profile,
    modelVersion: MODEL_VERSION,
    nodeVersion: process.version,
    trialsPerGainPoint: trials,
    freeTrials,
    toleranceStatus: policy.status,
    acceptance: "engineering checks only; domain acceptance pending",
    results,
    points,
    pending: [PROPOSAL],
    passed: results.every((r) => r.passed),
    runtimeMs: performance.now() - started,
  };
}
