import { DEFAULT_PARAMS } from "../src/index.ts";
import type { SimulationRequest } from "../src/protocol.ts";

export const CASES: SimulationRequest[] = [
  {
    id: 0,
    params: { ...DEFAULT_PARAMS },
    seed: 42,
    options: { trials: 128, trajectoryTrials: 2 },
  },
  {
    id: 1,
    params: { ...DEFAULT_PARAMS, positionDelayTicks: 7, headingDelayTicks: 11 },
    seed: 0,
    options: { trials: 32, trajectoryTrials: 2 },
  },
  {
    id: 2,
    params: {
      ...DEFAULT_PARAMS,
      positionDelayTicks: 270,
      headingDelayTicks: 270,
      headingNoiseRad: 0.7,
      positionNoiseUm: 0.1,
      efferenceCopy: true,
    },
    seed: 0xffffffff,
    options: { trials: 32, trajectoryTrials: 2 },
  },
  {
    id: 3,
    params: {
      ...DEFAULT_PARAMS,
      maxTurnRadPerTick: 0,
      translationalDiffusionUm2PerS: 0,
      positionNoiseUm: 0,
      headingNoiseRad: 0,
    },
    seed: 123,
    options: { trials: 32, trajectoryTrials: 2 },
  },
];
