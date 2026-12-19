import { makeRng } from "./random.ts";
import { DEFAULT_OPTIONS, validateInputs } from "./inputs.ts";
import type { Options, Params } from "./inputs.ts";
export { DEFAULT_OPTIONS, DEFAULT_PARAMS } from "./inputs.ts";
export type { Options, Params } from "./inputs.ts";
export { makeRng } from "./random.ts";
export const MODEL_VERSION = "information-horizon-gaussian@1";

export interface Trajectory {
  trial: number;
  feedback: { xUm: number[]; yUm: number[]; headingRad: number[] };
  yoked: { xUm: number[]; yUm: number[]; headingRad: number[] };
  turnRad: number[];
}
export interface SimulationResults {
  modelVersion: string;
  seed: number;
  params: Params;
  options: Options;
  timeS: number[];
  feedbackCaptureTimeS: number[];
  yokedCaptureTimeS: number[];
  feedbackCaptured: boolean[];
  yokedCaptured: boolean[];
  feedbackMsdUm2: number[];
  yokedMsdUm2: number[];
  trajectories: Trajectory[];
  summary: {
    feedbackRestrictedMeanS: number;
    yokedRestrictedMeanS: number;
    gain: number;
    gainStandardError: number | null;
    feedbackCaptureFraction: number;
    yokedCaptureFraction: number;
  };
}
const wrap = (angle: number) =>
  angle - 2 * Math.PI * Math.floor((angle + Math.PI) / (2 * Math.PI));

/** Planar ABP ensemble MSD, without steering or absorption, from t=0.
 * 4 Dt t + 2 v² τ [t - τ (1 - exp(-t/τ))], units µm².
 * This is an analytic diagnostic, not an output of the capture controller.
 */
export function freeMotionMsdUm2(
  timeS: number,
  speedUmPerS = 10,
  memoryTimeS = 2.58,
  translationalDiffusionUm2PerS = 0.29,
): number {
  for (const [name, value, min, max] of [
    ["timeS", timeS, 0, 1e6],
    ["speedUmPerS", speedUmPerS, 0, 100],
    ["memoryTimeS", memoryTimeS, 0.01, 1000],
    ["translationalDiffusionUm2PerS", translationalDiffusionUm2PerS, 0, 10],
  ] as const)
    if (!Number.isFinite(value) || value < min || value > max)
      throw new RangeError(`invalid ${name}`);
  const q = timeS / memoryTimeS;
  // Avoid cancellation of q + expm1(-q) in the short-time limit.
  const integral =
    q < 1e-3
      ? q * q * (0.5 + q * (-1 / 6 + q * (1 / 24 + q * (-1 / 120 + q / 720))))
      : q + Math.expm1(-q);
  return (
    4 * translationalDiffusionUm2PerS * timeS +
    2 * speedUmPerS ** 2 * memoryTimeS ** 2 * integral
  );
}

/** Pure bounded trial ensemble. All state and random streams belong to this call.
 * Coordinates are relative to the target at (0,0); initial position is (-L,0).
 * Euler–Maruyama uses the pre-update heading for translation and field torque.
 * Capture freezes that particle at the first substep inside the disk. Capture
 * times are censored at durationS; a hit exactly at durationS is marked captured
 * separately (the source counted it as censored when calculating fractions).
 */
export function simulate(
  params: Params,
  seed: number,
  options: Options = DEFAULT_OPTIONS,
): SimulationResults {
  const checked = validateInputs(params, seed, options);
  const p = checked.params;
  const o = checked.options;
  const { ticks, preTicks } = checked;
  const h = p.tickS / p.substeps;
  const noiseX = Math.sqrt(2 * p.translationalDiffusionUm2PerS * h);
  const noiseHeading = Math.sqrt((2 * h) / p.memoryTimeS);
  const timeS = Array.from({ length: ticks + 1 }, (_, k) => k * p.tickS);
  const feedbackMsdUm2: number[] = Array(ticks + 1).fill(0);
  const yokedMsdUm2: number[] = Array(ticks + 1).fill(0);
  const feedbackCaptureTimeS: number[] = [];
  const yokedCaptureTimeS: number[] = [];
  const feedbackCaptured: boolean[] = [];
  const yokedCaptured: boolean[] = [];
  const trajectories: Trajectory[] = [];

  for (let trial = 0; trial < o.trials; trial++) {
    // Same per-trial seed derivation as source workerMain; independent of batching.
    const rng = makeRng((seed + Math.imul(trial + 1, 0x9e3779b1)) >>> 0);
    const mx: number[] = [],
      my: number[] = [],
      mth: number[] = [];
    const history: [number, number, number][] = [];
    const pulses: number[] = [];
    let x = 0,
      y = 0,
      th = (rng.next() * 2 - 1) * Math.PI;
    for (let k = 0; k < preTicks; k++) {
      history.push([x, y, th]);
      for (let s = 0; s < p.substeps; s++) {
        x += p.speedUmPerS * Math.cos(th) * h + noiseX * rng.gaussian();
        y += p.speedUmPerS * Math.sin(th) * h + noiseX * rng.gaussian();
        th += noiseHeading * rng.gaussian();
      }
    }
    const offsetX = -p.targetDistanceUm - x,
      offsetY = -y;
    function measure(i: number, px: number, py: number, heading: number) {
      mx[i] = px + p.positionNoiseUm * rng.gaussian();
      my[i] = py + p.positionNoiseUm * rng.gaussian();
      mth[i] = heading + p.headingNoiseRad * rng.gaussian();
    }
    for (let k = 0; k < preTicks; k++) {
      const [hx, hy, ht] = history[k]!;
      measure(k, hx + offsetX, hy + offsetY, ht);
    }
    x = -p.targetDistanceUm;
    y = 0;
    let yx = x,
      yy = 0,
      yth = (rng.next() * 2 - 1) * Math.PI;
    let activeF = true,
      activeY = true;
    let captureF = p.durationS,
      captureY = p.durationS;
    const trajectory: Trajectory | null =
      trial < o.trajectoryTrials
        ? {
            trial,
            feedback: { xUm: [x], yUm: [y], headingRad: [th] },
            yoked: { xUm: [yx], yUm: [yy], headingRad: [yth] },
            turnRad: [],
          }
        : null;
    for (let k = 0; k < ticks; k++) {
      // Once both are captured, retain frozen positions without further draws.
      let turn = 0;
      if (activeF || activeY) {
        const i = preTicks + k;
        measure(i, x, y, th);
        const px = mx[i - p.positionDelayTicks]!;
        const py = my[i - p.positionDelayTicks]!;
        let heading = mth[i - p.headingDelayTicks]!;
        if (p.efferenceCopy && p.headingDelayTicks > 0)
          for (let j = Math.max(0, k - p.headingDelayTicks); j < k; j++)
            heading += pulses[j]!;
        const error = wrap(Math.atan2(-py, -px) - heading);
        turn = activeF
          ? Math.max(-p.maxTurnRadPerTick, Math.min(p.maxTurnRadPerTick, error))
          : 0;
        pulses[k] = turn;
        const sign = Math.sign(turn);
        const fieldF = mth[i]! + (sign * Math.PI) / 2;
        const fieldY =
          yth + p.headingNoiseRad * rng.gaussian() + (sign * Math.PI) / 2;
        const angularSpeed = Math.abs(turn) / p.tickS;
        for (let s = 1; s <= p.substeps; s++) {
          const time = Math.min(p.durationS, k * p.tickS + s * h);
          if (activeF) {
            const omega = angularSpeed * Math.sin(fieldF - th);
            x += p.speedUmPerS * Math.cos(th) * h + noiseX * rng.gaussian();
            y += p.speedUmPerS * Math.sin(th) * h + noiseX * rng.gaussian();
            th += omega * h + noiseHeading * rng.gaussian();
            if (x * x + y * y <= p.captureRadiusUm ** 2) {
              activeF = false;
              captureF = time;
            }
          }
          if (activeY) {
            const omega = angularSpeed * Math.sin(fieldY - yth);
            yx += p.speedUmPerS * Math.cos(yth) * h + noiseX * rng.gaussian();
            yy += p.speedUmPerS * Math.sin(yth) * h + noiseX * rng.gaussian();
            yth += omega * h + noiseHeading * rng.gaussian();
            if (yx * yx + yy * yy <= p.captureRadiusUm ** 2) {
              activeY = false;
              captureY = time;
            }
          }
        }
      }
      feedbackMsdUm2[k + 1]! += (x + p.targetDistanceUm) ** 2 + y * y;
      yokedMsdUm2[k + 1]! += (yx + p.targetDistanceUm) ** 2 + yy * yy;
      if (trajectory) {
        trajectory.feedback.xUm.push(x);
        trajectory.feedback.yUm.push(y);
        trajectory.feedback.headingRad.push(th);
        trajectory.yoked.xUm.push(yx);
        trajectory.yoked.yUm.push(yy);
        trajectory.yoked.headingRad.push(yth);
        trajectory.turnRad.push(turn);
      }
    }
    feedbackCaptureTimeS.push(captureF);
    yokedCaptureTimeS.push(captureY);
    feedbackCaptured.push(!activeF);
    yokedCaptured.push(!activeY);
    if (trajectory) trajectories.push(trajectory);
  }
  for (let k = 0; k <= ticks; k++) {
    feedbackMsdUm2[k]! /= o.trials;
    yokedMsdUm2[k]! /= o.trials;
  }
  const mean = (values: number[]) =>
    values.reduce((sum, x) => sum + x, 0) / o.trials;
  const rf = mean(feedbackCaptureTimeS),
    ry = mean(yokedCaptureTimeS);
  // Paired sample covariance and delta-method SE for G = 1 - RF/RY.
  let variance = 0;
  for (let i = 0; i < o.trials; i++) {
    const influence =
      (feedbackCaptureTimeS[i]! - rf) / ry -
      (rf * (yokedCaptureTimeS[i]! - ry)) / (ry * ry);
    variance += influence * influence;
  }
  return {
    modelVersion: MODEL_VERSION,
    seed,
    params: p,
    options: o,
    timeS,
    feedbackCaptureTimeS,
    yokedCaptureTimeS,
    feedbackCaptured,
    yokedCaptured,
    feedbackMsdUm2,
    yokedMsdUm2,
    trajectories,
    summary: {
      feedbackRestrictedMeanS: rf,
      yokedRestrictedMeanS: ry,
      gain: 1 - rf / ry,
      gainStandardError:
        o.trials > 1 ? Math.sqrt(variance / (o.trials * (o.trials - 1))) : null,
      feedbackCaptureFraction:
        feedbackCaptured.filter(Boolean).length / o.trials,
      yokedCaptureFraction: yokedCaptured.filter(Boolean).length / o.trials,
    },
  };
}
