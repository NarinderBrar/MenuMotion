import type { LabSpec } from "../../spec-types/src/generated.ts";
import {
  DEFAULT_PARAMS,
  MODEL_VERSION,
  simulate,
  freeMotionMsdUm2,
} from "../../lab-science/src/index.ts";
import type { Params } from "../../lab-science/src/index.ts";
import { validateInputs } from "../../lab-science/src/inputs.ts";
import { validLab } from "./protocol.ts";
import { validPreset } from "./explorer.ts";
import type { Preset, Dataset } from "./explorer.ts";

export const SIMULATION_LIMITS = Object.freeze({
  trials: 512,
  fallbackTrials: 128,
  runtimeMs: 10000,
  trialWork: 200000,
});
export const SIMULATION_BANNER =
  "Model output · synthetic, not experimental data · reference tolerances provisional";
export function simulationPreset(lab: LabSpec, chapter: string | null): Preset {
  const selected = lab.chapters.find((c) => c.id === chapter);
  if (chapter !== null && !selected) throw new Error("Unknown chapter");
  return {
    ...Object.fromEntries(lab.params.map((p) => [p.id, p.default])),
    ...selected?.preset,
  };
}
function parameters(
  lab: LabSpec,
  preset: Preset,
): { params: Params; trials: number } {
  if (!validPreset(preset, lab.params))
    throw new Error("Parameter outside spec bounds");
  const values = {
    ...lab.constants,
    ...Object.fromEntries(lab.params.map((p) => [p.id, p.default])),
    ...preset,
  };
  const params = { ...DEFAULT_PARAMS };
  let trials = 256;
  for (const [key, value] of Object.entries(values)) {
    if (key === "trials") {
      trials = value;
      continue;
    }
    if (!Object.hasOwn(DEFAULT_PARAMS, key))
      throw new Error(`Unsupported parameter: ${key}`);
    if (key === "efferenceCopy") {
      if (value !== 0 && value !== 1)
        throw new Error("efferenceCopy must be 0 or 1");
      params.efferenceCopy = Boolean(value);
    } else (params as unknown as Record<string, number>)[key] = value;
  }
  if (
    !Number.isInteger(trials) ||
    trials < 2 ||
    trials > SIMULATION_LIMITS.trials
  )
    throw new Error("Trial limit exceeded (2–512)");
  // Validate a single trial's worst-case work before it can block a worker/main thread.
  const checked = validateInputs(params, lab.seed, {
    trials: 1,
    trajectoryTrials: 0,
  });
  const work =
    (checked.ticks + checked.preTicks) *
    (params.substeps * 2 +
      (params.efferenceCopy ? params.headingDelayTicks : 0));
  if (work > SIMULATION_LIMITS.trialWork)
    throw new Error("Single trial exceeds interactive work limit");
  return { params, trials };
}
export function validateSimulation(lab: LabSpec, preset: Preset) {
  if (
    !validLab(lab) ||
    lab.mode !== "reviewed_simulation" ||
    lab.template !== "feedback_delay_lab@1" ||
    lab.model_version !== MODEL_VERSION
  )
    throw new Error("Unsupported reviewed model/version");
  if (lab.reference_cases.length > 8)
    throw new Error("At most eight interactive reference cases");
  const request = parameters(lab, preset);
  // Validate chapter presets, defaults, and all slider endpoints as well.
  for (const p of lab.params) {
    for (const value of [p.min, p.max, p.default])
      parameters(lab, { ...simulationPreset(lab, null), [p.id]: value });
  }
  for (const c of lab.chapters) parameters(lab, simulationPreset(lab, c.id));
  const columns = new Set([
    "timeS",
    "feedbackMsdUm2",
    "yokedMsdUm2",
    "feedbackSurvival",
    "yokedSurvival",
  ]);
  for (const chart of lab.charts)
    if (!columns.has(chart.x) || chart.y.some((y) => !columns.has(y)))
      throw new Error("Unsupported simulation chart column");
  return request;
}
export interface SimulationOutput {
  data: Dataset;
  trials: number;
  gain: number;
  feedbackRestrictedMeanS: number;
  yokedRestrictedMeanS: number;
  gainStandardError: number;
  references: {
    metric: string;
    actual: number;
    passed: boolean;
    source: string;
  }[];
}
/** Yield between individual seeded trials. Cancelling never publishes partial science. */
export async function runSimulation(
  lab: LabSpec,
  preset: Preset,
  fallback: boolean,
  signal: AbortSignal,
  progress: (done: number, total: number) => void = () => {},
  clock: () => number = () => performance.now(),
  deadline = clock() + SIMULATION_LIMITS.runtimeMs,
): Promise<SimulationOutput> {
  const { params, trials: requested } = validateSimulation(lab, preset);
  const trials = Math.min(
    requested,
    fallback ? SIMULATION_LIMITS.fallbackTrials : SIMULATION_LIMITS.trials,
  );
  const check = () => {
    if (signal.aborted) throw new Error("Simulation cancelled");
    if (clock() >= deadline)
      throw new Error("Simulation runtime limit exceeded");
  };
  const feedback: number[] = [],
    yoked: number[] = [];
  const feedbackHit: boolean[] = [],
    yokedHit: boolean[] = [];
  let timeS: number[] = [],
    fm: number[] = [],
    ym: number[] = [];
  for (let trial = 0; trial < trials; trial++) {
    check();
    const result = simulate(
      params,
      (lab.seed + Math.imul(trial, 0x9e3779b1)) >>> 0,
      { trials: 1, trajectoryTrials: 0 },
    );
    timeS = result.timeS;
    if (!trial) {
      fm = timeS.map(() => 0);
      ym = timeS.map(() => 0);
    }
    for (let k = 0; k < timeS.length; k++) {
      fm[k]! += result.feedbackMsdUm2[k]! / trials;
      ym[k]! += result.yokedMsdUm2[k]! / trials;
    }
    feedback.push(result.feedbackCaptureTimeS[0]!);
    yoked.push(result.yokedCaptureTimeS[0]!);
    feedbackHit.push(result.feedbackCaptured[0]!);
    yokedHit.push(result.yokedCaptured[0]!);
    check();
    progress(trial + 1, trials);
    await new Promise<void>((resolve) => setTimeout(resolve, 0));
  }
  const mean = (v: number[]) => v.reduce((a, b) => a + b, 0) / trials;
  const rf = mean(feedback),
    ry = mean(yoked),
    gain = 1 - rf / ry;
  const gainStandardError = Math.sqrt(
    feedback.reduce(
      (sum, f, i) =>
        sum + ((f - rf) / ry - (rf * (yoked[i]! - ry)) / (ry * ry)) ** 2,
      0,
    ) /
      (trials * (trials - 1)),
  );
  const survival = (v: number[], hit: boolean[]) =>
    timeS.map(
      (t) => v.filter((value, i) => !hit[i] || value > t).length / trials,
    );
  const data: Dataset = {
    label: "model_output",
    units: {
      timeS: "s",
      feedbackMsdUm2: "µm²",
      yokedMsdUm2: "µm²",
      feedbackSurvival: "fraction",
      yokedSurvival: "fraction",
    },
    columns: {
      timeS,
      feedbackMsdUm2: fm,
      yokedMsdUm2: ym,
      feedbackSurvival: survival(feedback, feedbackHit),
      yokedSurvival: survival(yoked, yokedHit),
    },
  };
  const references: SimulationOutput["references"] = [];
  // Reference params describe separate runs; run them with the same enforced limits.
  if (lab.reference_cases.length > 8)
    throw new Error("At most eight interactive reference cases");
  for (const ref of lab.reference_cases) {
    check();
    let actual: number;
    if (ref.metric === "freeMotionMsdAtMemoryTimeUm2") {
      const p = { ...params, ...ref.params };
      actual = freeMotionMsdUm2(
        p.memoryTimeS,
        p.speedUmPerS,
        p.memoryTimeS,
        p.translationalDiffusionUm2PerS,
      );
    } else {
      if (
        !["G", "feedbackRestrictedMeanS", "yokedRestrictedMeanS"].includes(
          ref.metric,
        )
      )
        throw new Error(`Unsupported reference metric: ${ref.metric}`);
      const overrides = { ...ref.params };
      const refSeed = overrides.seed ?? lab.seed;
      const refTrials = overrides.trials ?? trials;
      delete overrides.seed;
      delete overrides.trials;
      let measured = {
        gain,
        feedbackRestrictedMeanS: rf,
        yokedRestrictedMeanS: ry,
      };
      if (
        refSeed !== lab.seed ||
        refTrials !== trials ||
        Object.entries(overrides).some(
          ([k, v]) => Number(params[k as keyof Params]) !== v,
        )
      ) {
        const referenceLab: LabSpec = {
          ...lab,
          seed: refSeed,
          params: [],
          chapters: [],
          constants: {
            ...Object.fromEntries(
              Object.entries(params).map(([k, v]) => [k, Number(v)]),
            ),
            ...overrides,
            trials: refTrials,
          },
          reference_cases: [],
        };
        measured = await runSimulation(
          referenceLab,
          {},
          fallback,
          signal,
          () => {},
          clock,
          deadline,
        );
      }
      actual =
        ref.metric === "G"
          ? measured.gain
          : ref.metric === "feedbackRestrictedMeanS"
            ? measured.feedbackRestrictedMeanS
            : measured.yokedRestrictedMeanS;
    }
    references.push({
      metric: ref.metric,
      actual,
      passed: Math.abs(actual - ref.expected) <= ref.tolerance,
      source: ref.source,
    });
  }
  check();
  return {
    data,
    trials,
    gain,
    gainStandardError,
    feedbackRestrictedMeanS: rf,
    yokedRestrictedMeanS: ry,
    references,
  };
}
