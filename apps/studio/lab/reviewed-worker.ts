import { runSimulation } from "../../../packages/lab-runtime/src/simulation.ts";
import type { LabSpec } from "../../../packages/spec-types/src/generated.ts";
import type { Preset } from "../../../packages/lab-runtime/src/explorer.ts";
const scope = globalThis as unknown as {
  onmessage: ((event: MessageEvent) => void) | null;
  postMessage: (value: unknown) => void;
};
let active: AbortController | null = null;
scope.onmessage = (
  event: MessageEvent<{
    id: number;
    lab: LabSpec;
    preset: Preset;
    fallback: boolean;
  }>,
) => {
  active?.abort();
  const controller = new AbortController();
  active = controller;
  const request = event.data;
  if (
    !request ||
    !Number.isSafeInteger(request.id) ||
    request.id < 0 ||
    typeof request.fallback !== "boolean"
  )
    return;
  void runSimulation(
    request.lab,
    request.preset,
    request.fallback,
    controller.signal,
    (done, total) =>
      scope.postMessage({ id: request.id, progress: done, total }),
  )
    .then((output) => {
      if (!controller.signal.aborted)
        scope.postMessage({ id: request.id, output });
    })
    .catch(() => {
      if (!controller.signal.aborted)
        scope.postMessage({
          id: request.id,
          error: "Simulation failed validation or exceeded its runtime limit.",
        });
    });
};
