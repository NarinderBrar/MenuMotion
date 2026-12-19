import * as THREE from "three";
import type {
  GeneratedLabModule,
  LabSpec,
} from "../../../packages/spec-types/src/generated.ts";
import {
  evaluate,
  parse,
  type Node as ExpressionNode,
} from "../../../packages/lab-runtime/src/expression.ts";
import { checkModule } from "../../../packages/lab-runtime/src/module-policy.ts";

type LoadMessage = {
  readonly type: "menumotion.genlab.load";
  readonly version: 1;
  readonly code: string;
  readonly lab: LabSpec;
};

type ApiParam = {
  readonly id: string;
  readonly label: string;
  readonly unit: string;
  readonly min: number;
  readonly max: number;
  readonly default: number;
  readonly source: string | null;
  readonly assumed: boolean;
  readonly widget: string;
  readonly step: number | null;
  readonly options: readonly number[];
};

type Api = {
  readonly THREE: typeof THREE;
  readonly root: HTMLElement;
  readonly params: readonly ApiParam[];
  readonly outputs: readonly { id: string; label: string; unit: string }[];
  readonly evaluate: (values: Record<string, number>) => Record<string, number>;
  readonly random: () => number;
  readonly onChange: (values: Record<string, number>) => void;
};

type Handle = {
  readonly controls: () => unknown;
  readonly update: (values: Record<string, number>) => void;
  readonly outputs?: () => unknown;
  readonly dispose?: () => void;
};

type FrameMessage =
  | {
      readonly type: "menumotion.genlab.ready";
      readonly version: 1;
      readonly controls: unknown;
    }
  | {
      readonly type: "menumotion.genlab.state";
      readonly version: 1;
      readonly values: Record<string, number>;
      readonly outputs: Record<string, number>;
      // What the module reports showing; the reference check compares it with outputs.
      readonly module_outputs: Record<string, number>;
    }
  | {
      readonly type: "menumotion.genlab.error";
      readonly version: 1;
      readonly message: string;
    };

const LAB_ORIGIN = new URL(location.href).origin;
const UPDATE_BUDGET_MS = 10_000;
const root = document.getElementById("root");
let currentLab: LabSpec | null = null;
let loaded = false;
let failed = false;
let dirty = true;
let handle: Handle | null = null;
let values: Record<string, number> = {};
let params: readonly ApiParam[] = [];
let compiled: readonly {
  readonly id: string;
  readonly node: ExpressionNode;
}[] = [];

function send(message: FrameMessage): void {
  parent.postMessage(message, LAB_ORIGIN);
}

function fail(reason: unknown): void {
  failed = true;
  const message = reason instanceof Error ? reason.message : String(reason);
  send({ type: "menumotion.genlab.error", version: 1, message });
}

function isLoad(data: unknown): data is LoadMessage {
  if (data === null || typeof data !== "object") return false;
  const message = data as Partial<LoadMessage>;
  return (
    message.type === "menumotion.genlab.load" &&
    message.version === 1 &&
    typeof message.code === "string" &&
    message.lab !== null &&
    typeof message.lab === "object"
  );
}

function clamp(input: Record<string, number>): Record<string, number> {
  const result: Record<string, number> = {};
  for (const param of params) {
    const supplied =
      Object.hasOwn(input, param.id) && Number.isFinite(input[param.id])
        ? input[param.id]!
        : param.default;
    result[param.id] = Math.min(param.max, Math.max(param.min, supplied));
  }
  return result;
}

function evaluateValues(input: Record<string, number>): Record<string, number> {
  const clamped = clamp(input);
  const inputs: Record<string, number> = { ...(currentLab?.constants ?? {}) };
  for (const param of params) inputs[param.id] = clamped[param.id]!;
  const outputs: Record<string, number> = {};
  for (const output of compiled)
    outputs[output.id] = evaluate(output.node, inputs);
  return outputs;
}

function numbers(value: unknown): Record<string, number> {
  const result: Record<string, number> = {};
  if (value === null || typeof value !== "object") return result;
  for (const [key, item] of Object.entries(value))
    if (typeof item === "number" && Number.isFinite(item)) result[key] = item;
  return result;
}

function update(): void {
  if (!handle) return;
  const started = performance.now();
  handle.update(values);
  const outputs = evaluateValues(values);
  const moduleOutputs = numbers(handle.outputs?.());
  if (performance.now() - started > UPDATE_BUDGET_MS)
    throw new Error("Module update exceeded the 10 s time budget");
  send({
    type: "menumotion.genlab.state",
    version: 1,
    values: { ...values },
    outputs,
    module_outputs: moduleOutputs,
  });
}

function runFrame(): void {
  if (failed) return;
  if (dirty && handle) {
    dirty = false;
    try {
      update();
    } catch (reason) {
      fail(reason);
      return;
    }
  }
  requestAnimationFrame(runFrame);
}

function mulberry32(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

async function load(message: LoadMessage): Promise<void> {
  const lab = message.lab;
  if (
    lab.mode !== "generated_module" ||
    lab.module === null ||
    lab.module === undefined
  )
    throw new Error("Lab is not a generated module");
  const module: GeneratedLabModule = lab.module;
  const problems = checkModule(message.code);
  if (problems.length > 0) throw new Error(problems.join("; "));

  const moduleControls = module.controls ?? {};
  params = lab.params.map((param) => {
    const control = moduleControls[param.id];
    return {
      id: param.id,
      label: param.label,
      unit: param.unit,
      min: param.min,
      max: param.max,
      default: param.default,
      source: param.source,
      assumed: param.assumed ?? false,
      widget: control?.widget ?? "slider",
      step: control?.step ?? null,
      options: control?.options ?? [],
    };
  });
  currentLab = lab;
  values = clamp({});
  const symbols = new Set([
    ...params.map((param) => param.id),
    ...Object.keys(lab.constants ?? {}),
  ]);
  compiled = module.outputs.map((output) => ({
    id: output.id,
    node: parse(output.expression, symbols),
  }));

  if (!root) throw new Error("Lab root is missing");
  const api: Api = {
    THREE,
    root,
    params,
    outputs: module.outputs.map((output) => ({
      id: output.id,
      label: output.label,
      unit: output.unit,
    })),
    evaluate: evaluateValues,
    random: mulberry32(lab.seed),
    onChange: (next) => {
      values = clamp(next);
      dirty = true;
    },
  };

  const url = URL.createObjectURL(
    new Blob([message.code], { type: "text/javascript" }),
  );
  try {
    const imported = await import(url);
    if (typeof imported.default !== "function")
      throw new Error("Generated module has no default createLab export");
    handle = imported.default(api) as Handle;
  } finally {
    URL.revokeObjectURL(url);
  }

  if (
    handle === null ||
    typeof handle.controls !== "function" ||
    typeof handle.update !== "function"
  )
    throw new Error("Generated module is missing controls() or update()");
  dirty = false;
  update();
  send({
    type: "menumotion.genlab.ready",
    version: 1,
    controls: handle.controls(),
  });
  requestAnimationFrame(runFrame);
}

window.addEventListener("message", (event: MessageEvent<unknown>) => {
  if (event.source !== parent || event.origin !== LAB_ORIGIN) return;
  if (!isLoad(event.data) || loaded) return;
  loaded = true;
  load(event.data).catch(fail);
});

window.addEventListener("error", (event) => {
  event.preventDefault();
  fail(event.error ?? event.message);
});

window.addEventListener("unhandledrejection", (event) => {
  event.preventDefault();
  fail(event.reason);
});
