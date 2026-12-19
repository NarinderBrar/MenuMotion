import type { LabSpec } from "../../../spec-types/src/generated.ts";
import {
  DEFAULT_PARAMS,
  MODEL_VERSION,
} from "../../../lab-science/src/index.ts";
import type { Params } from "../../../lab-science/src/index.ts";
import { numericParams } from "../../../lab-science/reference/cases.ts";
export function fixture(
  params: Params = { ...DEFAULT_PARAMS },
  seed = 42,
  trials = 256,
): LabSpec {
  return {
    mode: "reviewed_simulation",
    template: "feedback_delay_lab@1",
    model_version: MODEL_VERSION,
    evidence_label: "illustration",
    seed,
    constants: { ...numericParams(params), trials },
    params: [],
    chapters: [],
    charts: [
      {
        id: "msd",
        dataset_id: "simulation",
        title: "Seeded model MSD",
        x: "timeS",
        y: ["feedbackMsdUm2", "yokedMsdUm2"],
      },
    ],
    assumptions: ["Gaussian measurement model; provisional references"],
    reference_cases: [],
  };
}
