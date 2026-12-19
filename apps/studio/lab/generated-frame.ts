import type { Preset } from "../../../packages/lab-runtime/src/explorer.ts";
import type { LoadMessage } from "../../../packages/lab-runtime/src/protocol.ts";
import type { LabSpec } from "../../../packages/spec-types/src/generated.ts";

// The frame is sandboxed without allow-same-origin, so its messages carry origin "null";
// event.source pins them to our own iframe.
export const GENERATED_FRAME_ORIGINS = ["null"];

export type GeneratedFrameMessage =
  | {
      readonly type: "menumotion.genlab.ready";
      readonly version: 1;
      readonly controls: readonly unknown[];
    }
  | {
      readonly type: "menumotion.genlab.state";
      readonly version: 1;
      readonly values: Preset;
      readonly outputs: Record<string, number>;
      readonly module_outputs: Record<string, number>;
    }
  | {
      readonly type: "menumotion.genlab.error";
      readonly version: 1;
      readonly message: string;
    };

export function usesGeneratedFrame(mode: LabSpec["mode"]): boolean {
  return mode === "generated_module";
}

export function generatedPreset(load: LoadMessage): Preset {
  const chapter = load.lab.chapters.find((item) => item.id === load.chapter);
  return Object.fromEntries(
    load.lab.params.map((param) => {
      const value = chapter?.preset[param.id];
      return [
        param.id,
        value !== undefined && Number.isFinite(value) ? value : param.default,
      ];
    }),
  );
}

const object = (value: unknown): value is Record<string, unknown> =>
  value !== null &&
  typeof value === "object" &&
  !Array.isArray(value) &&
  (Object.getPrototypeOf(value) === Object.prototype ||
    Object.getPrototypeOf(value) === null);
const keys = (value: Record<string, unknown>, required: string[]) =>
  required.every((key) => Object.hasOwn(value, key)) &&
  Object.keys(value).every((key) => required.includes(key));
const finite = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
const numbers = (value: unknown): value is Record<string, number> =>
  object(value) &&
  Object.keys(value).length <= 64 &&
  Object.values(value).every(finite);

export function validGeneratedFrameMessage(
  value: unknown,
): value is GeneratedFrameMessage {
  if (!object(value) || value.version !== 1) return false;
  if (value.type === "menumotion.genlab.ready")
    return (
      keys(value, ["type", "version", "controls"]) &&
      Array.isArray(value.controls) &&
      value.controls.length <= 64
    );
  if (value.type === "menumotion.genlab.state")
    return (
      keys(value, ["type", "version", "values", "outputs", "module_outputs"]) &&
      numbers(value.values) &&
      numbers(value.outputs) &&
      numbers(value.module_outputs)
    );
  if (value.type === "menumotion.genlab.error")
    return (
      keys(value, ["type", "version", "message"]) &&
      typeof value.message === "string" &&
      value.message.length > 0 &&
      value.message.length <= 16384
    );
  return false;
}

export function generatedFrameProblem(
  event: {
    readonly origin: string;
    readonly source: unknown;
    readonly data: unknown;
  },
  sourceWindow: unknown,
): "origin" | "source" | "schema" | null {
  if (!GENERATED_FRAME_ORIGINS.includes(event.origin)) return "origin";
  if (!sourceWindow || event.source !== sourceWindow) return "source";
  if (!validGeneratedFrameMessage(event.data)) return "schema";
  return null;
}

export function outputMismatch(
  outputs: Record<string, number>,
  moduleOutputs: Record<string, number>,
): string[] {
  return [
    ...new Set([...Object.keys(outputs), ...Object.keys(moduleOutputs)]),
  ].filter((id) => {
    const expected = outputs[id];
    const actual = moduleOutputs[id];
    if (expected === undefined || actual === undefined) return true;
    const tolerance = 1e-9 * Math.max(1, Math.abs(expected), Math.abs(actual));
    return Math.abs(expected - actual) > tolerance;
  });
}
