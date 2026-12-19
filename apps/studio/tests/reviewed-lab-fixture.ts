import { fixture } from "../../../packages/lab-runtime/tests/fixtures/simulation.ts";
import {
  simulate,
  DEFAULT_PARAMS,
} from "../../../packages/lab-science/src/index.ts";
const lab = fixture();
lab.params = [
  {
    id: "headingDelayTicks",
    label: "Heading age",
    unit: "ticks",
    source: null,
    assumed: true,
    min: 0,
    max: 26,
    default: 0,
  },
];
lab.chapters = [0, 20].map((delay, i) => ({
  id: `chapter${i}`,
  title: i ? "Age heading" : "Fresh heading",
  viewer_goal: "Compare feedback and yoked model motion",
  takeaway: "Model prediction with Gaussian measurement noise",
  preset: { headingDelayTicks: delay },
  visible_controls: ["headingDelayTicks"],
  chart: "msd",
  evidence_label: "model_output",
  sources: [],
}));
lab.reference_cases = [
  {
    metric: "freeMotionMsdAtMemoryTimeUm2",
    params: {},
    expected: 492.7,
    tolerance: 0.05,
    source: "Equation 3; provisional tolerance",
  },
];
const expected = [128, 256].map((trials) => ({
  trials,
  gain: simulate({ ...DEFAULT_PARAMS }, 42, { trials, trajectoryTrials: 0 })
    .summary.gain,
}));
console.log(JSON.stringify({ lab, expected }));
