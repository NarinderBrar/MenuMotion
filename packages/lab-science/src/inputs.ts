export interface Params {
  memoryTimeS: number;
  speedUmPerS: number;
  targetDistanceUm: number;
  captureRadiusUm: number;
  durationS: number;
  tickS: number;
  maxTurnRadPerTick: number;
  substeps: number;
  translationalDiffusionUm2PerS: number;
  positionDelayTicks: number;
  headingDelayTicks: number;
  headingNoiseRad: number;
  positionNoiseUm: number;
  efferenceCopy: boolean;
}
export interface Options {
  trials: number;
  /** Record the first N trials, at each control tick (including t=0). */
  trajectoryTrials: number;
}
export const DEFAULT_PARAMS: Readonly<Params> = Object.freeze({
  memoryTimeS: 2.58,
  speedUmPerS: 10,
  targetDistanceUm: 30,
  captureRadiusUm: 5,
  durationS: 60,
  tickS: 0.1,
  maxTurnRadPerTick: (2 * Math.PI) / 180,
  substeps: 4,
  translationalDiffusionUm2PerS: 0.29, // Assumed Stokes–Einstein value.
  positionDelayTicks: 0,
  headingDelayTicks: 0,
  headingNoiseRad: (4.7 * Math.PI) / 180,
  positionNoiseUm: 0.0343, // Assumed camera precision; no pixel calibration here.
  efferenceCopy: false,
});
export const DEFAULT_OPTIONS: Readonly<Options> = Object.freeze({
  trials: 128,
  trajectoryTrials: 0,
});
export const MAX_WORK = 20_000_000;
export const MAX_TRAJECTORY_ROWS = 100_000;

export function object(value: unknown): Record<string, unknown> {
  if (value === null || typeof value !== "object" || Array.isArray(value))
    throw new TypeError("expected an object");
  return value as Record<string, unknown>;
}
export function exactKeys(
  value: Record<string, unknown>,
  keys: string[],
): void {
  if (Object.keys(value).some((key) => !keys.includes(key)))
    throw new TypeError("unknown field");
}
export function bounded(
  value: unknown,
  name: string,
  min: number,
  max: number,
  integer = false,
): asserts value is number {
  if (
    typeof value !== "number" ||
    !Number.isFinite(value) ||
    value < min ||
    value > max ||
    (integer && !Number.isInteger(value))
  )
    throw new RangeError(
      `${name} must be ${integer ? "an integer " : ""}in [${min}, ${max}]`,
    );
}
export function validateInputs(
  params: unknown,
  seed: unknown,
  options: unknown,
) {
  const p = object(params);
  const o = object(options);
  exactKeys(p, Object.keys(DEFAULT_PARAMS));
  exactKeys(o, Object.keys(DEFAULT_OPTIONS));
  bounded(seed, "seed", 0, 0xffffffff, true);
  bounded(p.memoryTimeS, "memoryTimeS", 0.01, 1000);
  bounded(p.speedUmPerS, "speedUmPerS", 0, 100);
  bounded(p.targetDistanceUm, "targetDistanceUm", 0.001, 10000);
  bounded(p.captureRadiusUm, "captureRadiusUm", 0.000001, 1000);
  if (p.captureRadiusUm >= p.targetDistanceUm)
    throw new RangeError("initial particle must be outside the capture disk");
  bounded(p.durationS, "durationS", 0.001, 120);
  bounded(p.tickS, "tickS", 0.001, 1);
  bounded(p.maxTurnRadPerTick, "maxTurnRadPerTick", 0, Math.PI);
  bounded(p.substeps, "substeps", 1, 32, true);
  bounded(
    p.translationalDiffusionUm2PerS,
    "translationalDiffusionUm2PerS",
    0,
    10,
  );
  bounded(p.positionDelayTicks, "positionDelayTicks", 0, 270, true);
  bounded(p.headingDelayTicks, "headingDelayTicks", 0, 270, true);
  bounded(p.headingNoiseRad, "headingNoiseRad", 0, Math.PI);
  bounded(p.positionNoiseUm, "positionNoiseUm", 0, 10);
  if (typeof p.efferenceCopy !== "boolean")
    throw new TypeError("efferenceCopy must be boolean");
  bounded(o.trials, "trials", 1, 8192, true);
  bounded(
    o.trajectoryTrials,
    "trajectoryTrials",
    0,
    Math.min(16, o.trials),
    true,
  );
  const ticks = Math.round(p.durationS / p.tickS);
  if (
    ticks < 1 ||
    ticks > 12000 ||
    Math.abs(ticks * p.tickS - p.durationS) > 1e-9
  )
    throw new RangeError(
      "durationS must be a whole number of ticks, at most 12000",
    );
  const preTicks = Math.max(p.positionDelayTicks, p.headingDelayTicks) + 2;
  // Efference summation costs up to headingDelayTicks additions per tick.
  if (
    o.trials *
      ((ticks + preTicks) * p.substeps +
        ticks * (p.efferenceCopy ? p.headingDelayTicks : 0)) >
    MAX_WORK
  )
    throw new RangeError("simulation exceeds work budget");
  if (o.trajectoryTrials * (ticks + 1) > MAX_TRAJECTORY_ROWS)
    throw new RangeError("simulation exceeds trajectory budget");
  return {
    params: { ...p } as unknown as Params,
    seed,
    options: { ...o } as unknown as Options,
    ticks,
    preTicks,
  };
}
