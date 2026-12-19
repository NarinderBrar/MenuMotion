import { simulate } from "./index.ts";
import { exactKeys, object } from "./inputs.ts";
import type { Options, Params } from "./inputs.ts";
import type { SimulationResults } from "./index.ts";

export interface SimulationRequest {
  id: number;
  params: Params;
  seed: number;
  options: Options;
}
export type SimulationReply =
  | { id: number; ok: true; results: SimulationResults }
  | { id: number | null; ok: false; error: "invalid_request" };

/** Same validated JSON envelope for worker and CPU CLI. No executable callbacks. */
export function runRequest(value: unknown): SimulationReply {
  let id: number | null = null;
  try {
    const request = object(value);
    if (!Number.isSafeInteger(request.id) || (request.id as number) < 0)
      throw new TypeError("invalid request id");
    id = request.id as number;
    exactKeys(request, ["id", "params", "seed", "options"]);
    object(request.options);
    const results = simulate(
      request.params as Params,
      request.seed as number,
      request.options as Options,
    );
    return { id, ok: true, results };
  } catch {
    return { id, ok: false, error: "invalid_request" };
  }
}
