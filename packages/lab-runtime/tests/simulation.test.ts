import assert from "node:assert/strict";
import test from "node:test";
import { DEFAULT_PARAMS, simulate } from "../../lab-science/src/index.ts";
import type { Params } from "../../lab-science/src/index.ts";
import { MODES, SUMMARY_PARAMS } from "../../lab-science/reference/cases.ts";
import {
  halfDecay,
  loadTolerances,
} from "../../lab-science/reference/runner.ts";
import { validLab } from "../src/protocol.ts";
import {
  runSimulation,
  simulationPreset,
  validateSimulation,
} from "../src/simulation.ts";

import { fixture } from "./fixtures/simulation.ts";
const signal = () => new AbortController().signal;
test("simulation validates versions, unknown parameters, spec bounds and hard limits", () => {
  const lab = fixture();
  assert.doesNotThrow(() => validateSimulation(lab, {}));
  for (const change of [
    { model_version: "unknown@1" },
    { constants: { trials: 513 } },
    { constants: { unknown: 1 } },
    { constants: { substeps: 32, durationS: 1200 } },
    { constants: { efferenceCopy: 0.5 } },
  ])
    assert.throws(() => validateSimulation({ ...lab, ...change }, {}));
  lab.params = [
    {
      id: "headingDelayTicks",
      label: "Heading age",
      unit: "ticks",
      min: 0,
      max: 20,
      default: 0,
      source: null,
    },
  ];
  lab.chapters = [
    {
      id: "aged",
      title: "Aged",
      viewer_goal: "Compare",
      takeaway: "Model",
      visible_controls: ["headingDelayTicks"],
      chart: "msd",
      preset: { headingDelayTicks: 10 },
      evidence_label: "illustration",
      sources: [],
    },
  ];
  assert.deepEqual(simulationPreset(lab, "aged"), { headingDelayTicks: 10 });
  assert.throws(() => validateSimulation(lab, { headingDelayTicks: 21 }));
  assert.throws(() => validateSimulation(lab, { headingDelayTicks: 1.5 }));
});
test("validLab accepts generated_module contracts", () => {
  const lab = fixture();
  const generated = {
    ...lab,
    mode: "generated_module",
    params: [
      {
        id: "fuel",
        label: "Fuel concentration",
        unit: "mM",
        min: 0,
        max: 10,
        default: 5,
        source: "e01",
        assumed: false,
      },
    ],
    model_version: "generated-lab@1.0.0",
    evidence_label: "model_output",
    reference_cases: [
      {
        params: { fuel: 5 },
        metric: "v",
        expected: 10,
        tolerance: 0,
        source: "lab_expression v1",
      },
    ],
    module: {
      code: "export default function createLab(api) {}",
      code_hash: "sha256:" + "a".repeat(64),
      controls: { fuel: { widget: "slider" } },
      outputs: [
        {
          id: "v",
          label: "Speed",
          unit: "um/s",
          expression: "fuel * 2",
          equation_id: "e01",
        },
      ],
      attempts: 1,
    },
  };
  assert.equal(validLab(generated), true);
  assert.equal(
    validLab({ ...generated, module: { ...generated.module, attempts: 5 } }),
    false,
  );
  // Exactly what Python's model_dump(mode="json") emits for unset fields.
  const pythonShaped = {
    ...generated,
    module: {
      ...generated.module,
      controls: { fuel: { widget: "slider", step: null, options: [] } },
      qa_notes: [],
    },
  };
  assert.equal(validLab(pythonShaped), true);
  const withControls = (controls: Record<string, unknown>) => ({
    ...generated,
    module: { ...generated.module, controls },
  });
  assert.equal(validLab(withControls({ ghost: { widget: "slider" } })), false);
  assert.equal(validLab(withControls({ fuel: { widget: "toggle" } })), false);
  assert.equal(
    validLab(withControls({ fuel: { widget: "select", options: [] } })),
    false,
  );
  assert.equal(validLab({ ...generated, reference_cases: [] }), false);
});

test("cancellation, runtime deadline and progress are enforced by the shared worker runner", async () => {
  const abort = new AbortController();
  await assert.rejects(
    runSimulation(fixture(), {}, false, abort.signal, () => abort.abort()),
    /cancelled/,
  );
  let now = 0;
  await assert.rejects(
    runSimulation(
      fixture(),
      {},
      false,
      signal(),
      () => {
        now = 10001;
      },
      () => now,
    ),
    /runtime limit/,
  );
  const progress: number[] = [];
  const out = await runSimulation(
    fixture({ ...DEFAULT_PARAMS, durationS: 1 }, 0, 8),
    {},
    false,
    signal(),
    (n) => progress.push(n),
  );
  assert.equal(out.trials, 8);
  assert.deepEqual(progress, [1, 2, 3, 4, 5, 6, 7, 8]);
});
test("default and reduced seeded settings pass G and all four half-decay references", async () => {
  const policy = loadTolerances();
  for (const fallback of [false, true]) {
    const n = fallback ? 128 : 256;
    const run = async (p: Params, seed: number) => {
      const result = await runSimulation(
        fixture(p, seed),
        {},
        fallback,
        signal(),
      );
      const direct = simulate(p, seed, { trials: n, trajectoryTrials: 0 });
      assert.equal(result.trials, n);
      assert.equal(result.gain, direct.summary.gain);
      assert.ok(
        Math.abs(result.gainStandardError - direct.summary.gainStandardError!) <
          1e-14,
      );
      const msd = result.data.columns.feedbackMsdUm2 as number[];
      direct.feedbackMsdUm2.forEach((v, i) =>
        assert.ok(Math.abs(v - msd[i]!) < 1e-8),
      );
      return { delay: 0, gain: result.gain, se: result.gainStandardError };
    };
    const zero = await run(SUMMARY_PARAMS, 42);
    const defaults = await run({ ...DEFAULT_PARAMS }, 43);
    for (const p of [zero, defaults])
      assert.ok(
        Math.abs(p.gain - 0.45) <=
          policy.rules.gain.absolute + policy.rules.gain.seMultiplier * p.se,
      );
    for (const [m, mode] of MODES.entries()) {
      const points = [];
      for (const [i, delay] of mode.delays.entries()) {
        const ticks = Math.round(
          (delay * DEFAULT_PARAMS.memoryTimeS) / DEFAULT_PARAMS.tickS,
        );
        const point = await run(
          {
            ...SUMMARY_PARAMS,
            positionDelayTicks: mode.position ? ticks : 0,
            headingDelayTicks: mode.heading ? ticks : 0,
            efferenceCopy: mode.efference,
          },
          1000 + m * 100 + i,
        );
        points.push({
          ...point,
          delay: (ticks * DEFAULT_PARAMS.tickS) / DEFAULT_PARAMS.memoryTimeS,
        });
      }
      const estimate = halfDecay(zero, points);
      assert.ok(
        Math.abs(estimate.value - mode.expected) <=
          policy.rules.halfDecay.absolute +
            policy.rules.halfDecay.seMultiplier * estimate.se,
        `${fallback}: ${mode.id}`,
      );
    }
  }
});
test("spec references run with their declared inputs and fixed model output label", async () => {
  const lab = fixture();
  lab.reference_cases = [
    {
      metric: "freeMotionMsdAtMemoryTimeUm2",
      params: {},
      expected: 492.7,
      tolerance: 0.05,
      source: "Equation 3",
    },
    {
      metric: "G",
      params: { seed: 43, trials: 128 },
      expected: 0.4605551437488772,
      tolerance: 0.001,
      source: "7.2 CI regression",
    },
  ];
  for (const fallback of [false, true]) {
    const result = await runSimulation(lab, {}, fallback, signal());
    assert.equal(result.data.label, "model_output");
    assert.ok(
      result.references.every((r) => r.passed),
      JSON.stringify(result.references),
    );
  }
});

test("free-motion MSD and heading references pass with default and fallback ensembles", async () => {
  const { freeMotionMsdUm2 } = await import("../../lab-science/src/index.ts");
  const { meanSe } = await import("../../lab-science/reference/runner.ts");
  const p = {
    ...DEFAULT_PARAMS,
    durationS: DEFAULT_PARAMS.memoryTimeS,
    tickS: 0.01,
    maxTurnRadPerTick: 0,
    targetDistanceUm: 10000,
    captureRadiusUm: 0.000001,
  };
  const policy = loadTolerances();
  for (const fallback of [false, true]) {
    const n = fallback ? 128 : 256;
    const runtime = await runSimulation(
      fixture(p, 1234),
      {},
      fallback,
      signal(),
    );
    const displacements: number[] = [],
      headings: number[] = [];
    for (let offset = 0; offset < n; offset += 16) {
      const result = simulate(p, (1234 + Math.imul(offset, 0x9e3779b1)) >>> 0, {
        trials: 16,
        trajectoryTrials: 16,
      });
      for (const path of result.trajectories) {
        const f = path.feedback;
        displacements.push(
          (f.xUm.at(-1)! - f.xUm[0]!) ** 2 + (f.yUm.at(-1)! - f.yUm[0]!) ** 2,
        );
        headings.push(Math.cos(f.headingRad.at(-1)! - f.headingRad[0]!));
      }
    }
    const msd = meanSe(displacements),
      heading = meanSe(headings);
    assert.ok(
      Math.abs(Number(runtime.data.columns.feedbackMsdUm2!.at(-1)) - msd.mean) <
        1e-9,
    );
    assert.ok(
      Math.abs(msd.mean - freeMotionMsdUm2(p.memoryTimeS)) <=
        policy.rules.freeMsd.absolute +
          policy.rules.freeMsd.seMultiplier * msd.se,
    );
    assert.ok(
      Math.abs(heading.mean - Math.exp(-1)) <=
        policy.rules.heading.absolute +
          policy.rules.heading.seMultiplier * heading.se,
    );
  }
});
