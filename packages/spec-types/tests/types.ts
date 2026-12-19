import type { JobEnvelope, JsonValue, SceneSpec } from "../src/generated.js";

const job: JobEnvelope = {
  job_id: "render-s01",
  attempt_id: "attempt-1",
  project_id: "janus",
  revision: 1,
  adapter: "threejs",
  adapter_version: "capture-kit@1.0.0",
  template: "lab_replay@1",
  params: { particles: 20, flags: [true, null] },
  inputs: [],
  timing: { fps: 30, frames: 60 },
  quality: "preview",
  resolution: [640, 360],
  alpha: false,
  seed: 42,
};

// @ts-expect-error adapters are an explicit catalog boundary
job.adapter = "arbitrary-code";
// @ts-expect-error resolution must have exactly two dimensions
job.resolution = [640];
// @ts-expect-error parameters must be JSON data
const code: JsonValue = () => "execute";
// @ts-expect-error evidence labels cannot be generated free text
const label: SceneSpec["evidence_label"] = "scientifically-proven";
void code;
void label;
