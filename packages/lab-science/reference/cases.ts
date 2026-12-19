import type { ReferenceCase } from "../../spec-types/src/generated.ts";
import { DEFAULT_PARAMS } from "../src/index.ts";
import type { Params } from "../src/index.ts";

export const REVIEW_STATUS = "provisional — awaiting domain reviewer";
export const EXAMPLE_SOURCE =
  "Information Horizon Lab.html, line 284 (local source SHA-256 e7879c7bf741c14a4519c0fd44e31f003761678cd1e86b2aab5ff949356a6db8); page-model summary, not independent validation";
export const FORMULA_SOURCE =
  "evals/fixtures/janus-feedback/src/manuscript.md, Equation 3 and free-heading correlation; derivation in docs/subsystems/Local_Reference_Cases.md";
// Source CAL interpolation at 10 degrees, lines 532 and 547–561.
// Calibration data are self-consistency inputs, not validation evidence.
export const SUMMARY_PARAMS: Params = {
  ...DEFAULT_PARAMS,
  headingNoiseRad: (10 * Math.PI) / 180,
  positionNoiseUm: 0.0349 + ((10 - 7.94) / (10.01 - 7.94)) * (0.0356 - 0.0349),
};
export const MODES = [
  {
    id: "heading",
    expected: 0.46,
    delays: [0.3, 0.5, 0.8],
    position: false,
    heading: true,
    efference: false,
  },
  {
    id: "efference",
    expected: 0.59,
    delays: [0.4, 0.65, 1],
    position: false,
    heading: true,
    efference: true,
  },
  {
    id: "position",
    expected: 1.26,
    delays: [0.8, 1.3, 2],
    position: true,
    heading: false,
    efference: false,
  },
  {
    id: "both",
    expected: 0.43,
    delays: [0.2, 0.5, 0.8],
    position: true,
    heading: true,
    efference: false,
  },
] as const;
export type RuleName =
  | "roundedMsd"
  | "numerical"
  | "shortLimit"
  | "longLimit"
  | "freeMsd"
  | "heading"
  | "gain"
  | "halfDecay";
export interface CaseResult {
  id: string;
  status: string;
  evidence: "closed_form" | "model_self_consistency";
  reference: ReferenceCase;
  actual: number;
  standardError: number;
  runtimeMs: number;
  passed: boolean;
}
// ReferenceCase has no status and cannot represent missing expected values.
// Keep editorial status outside the unchanged contract, with no fabricated number.
export const PROPOSAL = {
  id: "proposal",
  status: "pending: proposal values not available/authorised",
  source:
    "Original proposal unavailable/unauthorised; page's second-hand claims are not an authorised source.",
  reference: null,
};
export function numericParams(params: Params): Record<string, number> {
  return Object.fromEntries(
    Object.entries(params).map(([key, value]) => [
      key,
      typeof value === "boolean" ? Number(value) : value,
    ]),
  );
}
