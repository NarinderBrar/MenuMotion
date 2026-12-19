import type {
  LabSpec,
  Parameter,
  ChartSpec,
} from "../../spec-types/src/generated.ts";
import type { Preset, Results } from "./explorer.ts";
import { validPreset } from "./explorer.ts";

export const MAX_MESSAGE_BYTES = 32 * 1024 * 1024;
export interface LoadMessage {
  type: "menumotion.lab.load";
  version: 1;
  lab: LabSpec;
  chapter: string | null;
  results: Results;
}
export type LabMessage =
  | { type: "menumotion.lab.ready"; version: 1 }
  | {
      type: "menumotion.lab.state";
      version: 1;
      chapter: string | null;
      preset: Preset;
    }
  | { type: "menumotion.lab.error"; version: 1; code: string; message: string };
const object = (value: unknown): value is Record<string, unknown> =>
  value !== null &&
  typeof value === "object" &&
  !Array.isArray(value) &&
  (Object.getPrototypeOf(value) === Object.prototype ||
    Object.getPrototypeOf(value) === null);
const text = (value: unknown): value is string =>
  typeof value === "string" && value.length <= 16384;
const nonempty = (value: unknown): value is string =>
  text(value) && value.length > 0;
const identifier = (value: unknown): value is string =>
  text(value) && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(value);
const hash = (value: unknown): value is string =>
  text(value) && /^sha256:[0-9a-f]{64}$/.test(value);
const finite = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
const strings = (value: unknown): value is string[] =>
  Array.isArray(value) &&
  value.length <= 256 &&
  Array.from(value).every(nonempty);
const keys = (
  value: Record<string, unknown>,
  required: string[],
  optional: string[] = [],
) =>
  required.every((key) => Object.hasOwn(value, key)) &&
  Object.keys(value).every((key) => [...required, ...optional].includes(key));
const numbers = (value: unknown): value is Preset =>
  object(value) &&
  Object.keys(value).length <= 64 &&
  Object.values(value).every(finite);
const label = (value: unknown) =>
  typeof value === "string" &&
  ["recorded_data", "model_output", "illustration", "ai_illustration"].includes(
    value,
  );
const versioned = (value: Record<string, unknown>) =>
  (value.schema_version === undefined || value.schema_version === "1.0.0") &&
  (value.content_hash === undefined ||
    value.content_hash === null ||
    (typeof value.content_hash === "string" &&
      /^sha256:[0-9a-f]{64}$/.test(value.content_hash)));
const unique = (values: { id: string }[]) =>
  new Set(values.map((item) => item.id)).size === values.length;
const WIDGETS = [
  "slider",
  "number",
  "stepper",
  "toggle",
  "select",
  "drag_point",
];

const generatedModule = (value: unknown): boolean => {
  if (
    !object(value) ||
    !keys(
      value,
      ["code", "code_hash", "controls", "outputs", "attempts"],
      ["qa_notes"],
    ) ||
    typeof value.code !== "string" ||
    value.code.length === 0 ||
    value.code.length > 131072 ||
    !hash(value.code_hash) ||
    !object(value.controls) ||
    !Array.isArray(value.outputs) ||
    value.outputs.length === 0 ||
    value.outputs.length > 16 ||
    !Number.isInteger(value.attempts) ||
    Number(value.attempts) < 1 ||
    Number(value.attempts) > 4 ||
    (value.qa_notes !== undefined &&
      (!Array.isArray(value.qa_notes) ||
        value.qa_notes.length > 12 ||
        !value.qa_notes.every(text)))
  )
    return false;
  for (const [id, control] of Object.entries(value.controls)) {
    if (
      !identifier(id) ||
      !object(control) ||
      !keys(control, ["widget"], ["step", "options"]) ||
      typeof control.widget !== "string" ||
      !WIDGETS.includes(control.widget) ||
      // Python serialises an unset step as null.
      (control.step !== undefined &&
        control.step !== null &&
        (!finite(control.step) || control.step <= 0)) ||
      (control.options !== undefined &&
        (!Array.isArray(control.options) ||
          control.options.length > 32 ||
          !control.options.every(finite)))
    )
      return false;
  }
  return value.outputs.every(
    (output: unknown) =>
      object(output) &&
      keys(output, ["id", "label", "unit", "expression", "equation_id"]) &&
      identifier(output.id) &&
      nonempty(output.label) &&
      nonempty(output.unit) &&
      nonempty(output.expression) &&
      output.expression.length <= 2000 &&
      identifier(output.equation_id),
  );
};

// Validate the contract recursively, including source anchors and unresolved issues.
function source(value: unknown): boolean {
  if (
    !object(value) ||
    !keys(value, ["evidence_id", "anchor"]) ||
    !identifier(value.evidence_id) ||
    !object(value.anchor)
  )
    return false;
  const anchor = value.anchor as Record<string, unknown>;
  if (
    anchor.kind === "dataset" ||
    (anchor.kind === undefined && Object.hasOwn(anchor, "dataset_hash"))
  )
    return (
      keys(anchor, ["dataset_hash", "columns"], ["kind", "row_filter"]) &&
      hash(anchor.dataset_hash) &&
      strings(anchor.columns) &&
      anchor.columns.length > 0 &&
      (anchor.row_filter === undefined ||
        anchor.row_filter === null ||
        (object(anchor.row_filter) &&
          keys(anchor.row_filter, ["column", "values"]) &&
          nonempty(anchor.row_filter.column) &&
          strings(anchor.row_filter.values) &&
          anchor.row_filter.values.length > 0))
    );
  return (
    keys(anchor, ["artifact_hash", "page", "quote"], ["kind"]) &&
    (anchor.kind === undefined || anchor.kind === "page") &&
    hash(anchor.artifact_hash) &&
    Number.isInteger(anchor.page) &&
    Number(anchor.page) >= 1 &&
    nonempty(anchor.quote)
  );
}
function issue(value: unknown): boolean {
  return (
    object(value) &&
    keys(
      value,
      ["code", "severity", "message"],
      ["evidence_ids", "field_path"],
    ) &&
    identifier(value.code) &&
    nonempty(value.message) &&
    typeof value.severity === "string" &&
    ["info", "warning", "error", "critical"].includes(value.severity) &&
    (value.field_path === undefined || text(value.field_path)) &&
    (value.evidence_ids === undefined ||
      (strings(value.evidence_ids) && value.evidence_ids.every(identifier)))
  );
}
export function validLab(value: unknown): value is LabSpec {
  if (
    !object(value) ||
    !keys(
      value,
      [
        "assumptions",
        "chapters",
        "charts",
        "evidence_label",
        "mode",
        "model_version",
        "params",
        "reference_cases",
        "seed",
        "template",
      ],
      ["constants", "content_hash", "generation", "module", "schema_version"],
    ) ||
    !versioned(value) ||
    !strings(value.assumptions) ||
    !label(value.evidence_label) ||
    typeof value.mode !== "string" ||
    ![
      "data_explorer",
      "reviewed_simulation",
      "declarative_simulation",
      "precomputed_sweep",
      "generated_module",
    ].includes(value.mode) ||
    !(
      text(value.template) &&
      /^[a-z][a-z0-9_]*@[1-9][0-9]*$/.test(value.template)
    ) ||
    !(value.model_version === null || nonempty(value.model_version)) ||
    !Number.isSafeInteger(value.seed) ||
    Number(value.seed) < 0 ||
    Number(value.seed) > 4294967295 ||
    (value.constants !== undefined && !numbers(value.constants))
  )
    return false;
  if (
    !Array.isArray(value.params) ||
    value.params.length > 64 ||
    !value.params.every(
      (param: unknown) =>
        object(param) &&
        keys(
          param,
          ["id", "label", "min", "max", "default", "source", "unit"],
          ["assumed"],
        ) &&
        identifier(param.id) &&
        nonempty(param.label) &&
        nonempty(param.unit) &&
        (param.source === null || identifier(param.source)) &&
        (param.assumed === undefined || typeof param.assumed === "boolean") &&
        finite(param.min) &&
        finite(param.max) &&
        finite(param.default) &&
        param.min <= param.default &&
        param.default <= param.max,
    )
  )
    return false;
  if (
    !Array.isArray(value.charts) ||
    value.charts.length > 64 ||
    !value.charts.every(
      (chart: unknown) =>
        object(chart) &&
        keys(chart, ["id", "title", "dataset_id", "x", "y"]) &&
        identifier(chart.id) &&
        nonempty(chart.title) &&
        identifier(chart.dataset_id) &&
        nonempty(chart.x) &&
        strings(chart.y) &&
        chart.y.length > 0,
    )
  )
    return false;
  const params = value.params as Parameter[];
  const charts = value.charts as ChartSpec[];
  if (
    !Array.isArray(value.chapters) ||
    value.chapters.length > 256 ||
    !value.chapters.every(
      (chapter: unknown) =>
        object(chapter) &&
        keys(
          chapter,
          [
            "id",
            "title",
            "viewer_goal",
            "chart",
            "preset",
            "visible_controls",
            "takeaway",
            "evidence_label",
            "sources",
          ],
          ["content_hash", "schema_version", "unresolved"],
        ) &&
        versioned(chapter) &&
        identifier(chapter.id) &&
        nonempty(chapter.title) &&
        nonempty(chapter.viewer_goal) &&
        nonempty(chapter.takeaway) &&
        (chapter.chart === null ||
          (identifier(chapter.chart) &&
            charts.some(
              (chart: { id: string }) => chart.id === chapter.chart,
            ))) &&
        numbers(chapter.preset) &&
        validPreset(chapter.preset, params) &&
        strings(chapter.visible_controls) &&
        chapter.visible_controls.every((id) =>
          params.some((param: { id: string }) => param.id === id),
        ) &&
        label(chapter.evidence_label) &&
        Array.isArray(chapter.sources) &&
        chapter.sources.length <= 256 &&
        chapter.sources.every(source) &&
        (chapter.unresolved === undefined ||
          (Array.isArray(chapter.unresolved) &&
            chapter.unresolved.length <= 256 &&
            chapter.unresolved.every(issue))),
    )
  )
    return false;
  if (
    value.generation !== undefined &&
    value.generation !== null &&
    !object(value.generation)
  )
    return false;
  if (value.mode === "generated_module") {
    if (!object(value.module)) return false;
    if (
      value.model_version === null ||
      value.evidence_label !== "model_output" ||
      !Array.isArray(value.reference_cases) ||
      value.reference_cases.length === 0
    )
      return false;
  } else if (value.module !== undefined && value.module !== null) {
    return false;
  }
  if (object(value.module)) {
    if (!generatedModule(value.module)) return false;
    // Same control rules as LabSpec.coherent_lab in Python.
    const bounds = new Map(
      (value.params as Parameter[]).map((param) => [param.id, param]),
    );
    for (const [id, control] of Object.entries(
      value.module.controls as Record<
        string,
        { widget: string; options?: number[] }
      >,
    )) {
      const param = bounds.get(id);
      if (!param) return false;
      if (
        control.widget === "select" &&
        (!control.options?.length ||
          control.options.some(
            (option) => option < param.min || option > param.max,
          ))
      )
        return false;
      if (control.widget === "toggle" && (param.min !== 0 || param.max !== 1))
        return false;
    }
  }
  return (
    unique(value.params) &&
    unique(value.charts) &&
    unique(value.chapters) &&
    Array.isArray(value.reference_cases) &&
    value.reference_cases.length <= 256 &&
    value.reference_cases.every(
      (ref: unknown) =>
        object(ref) &&
        keys(ref, ["expected", "metric", "params", "source", "tolerance"]) &&
        finite(ref.expected) &&
        nonempty(ref.metric) &&
        numbers(ref.params) &&
        nonempty(ref.source) &&
        finite(ref.tolerance) &&
        ref.tolerance >= 0,
    )
  );
}
export function validResults(value: unknown): value is Results {
  if (!object(value) || Object.keys(value).length > 64) return false;
  for (const data of Object.values(value)) {
    if (
      !object(data) ||
      !keys(data, ["label", "units", "columns"]) ||
      !(
        typeof data.label === "string" &&
        ["recorded_data", "model_output"].includes(data.label)
      ) ||
      !object(data.units) ||
      !object(data.columns)
    )
      return false;
    const names = Object.keys(data.columns);
    if (
      !names.length ||
      names.length > 64 ||
      Object.keys(data.units).length !== names.length
    )
      return false;
    let count: number | undefined;
    for (const name of names) {
      const column = data.columns[name];
      if (
        !name ||
        !nonempty(data.units[name]) ||
        !Array.isArray(column) ||
        column.length > 50000 ||
        (count !== undefined && count !== column.length)
      )
        return false;
      count = column.length;
      if (Object.keys(column).length !== column.length) return false;
      let kind: string | undefined;
      for (const cell of column) {
        if (
          (!finite(cell) && !text(cell)) ||
          (kind !== undefined && typeof cell !== kind)
        )
          return false;
        kind = typeof cell;
      }
    }
  }
  return true;
}
function bounded(value: unknown): boolean {
  // Walk before serializing: reject cycles, deep structures, non-JSON and oversized strings.
  const seen = new Set<object>();
  let size = 0;
  function visit(item: unknown, depth: number): boolean {
    if (depth > 20) return false;
    if (item === null || typeof item === "boolean") size += 5;
    else if (typeof item === "number") {
      if (!Number.isFinite(item)) return false;
      size += String(item).length + 1;
    } else if (typeof item === "string") size += item.length + 3;
    else if (typeof item === "object") {
      if (Array.isArray(item)) {
        if (item.length > 50000 || Object.keys(item).length !== item.length)
          return false;
        for (const cell of item) if (cell === undefined) return false;
      } else if (!object(item)) return false;
      if (seen.has(item)) return false;
      seen.add(item);
      size += 2;
      for (const [key, entry] of Object.entries(item)) {
        if (!Array.isArray(item)) size += key.length + 4;
        if (!visit(entry, depth + 1)) return false;
      }
      seen.delete(item);
    } else return false;
    return size <= MAX_MESSAGE_BYTES;
  }
  if (!visit(value, 0)) return false;
  return (
    new TextEncoder().encode(JSON.stringify(value)).byteLength <=
    MAX_MESSAGE_BYTES
  );
}
export function validLoad(value: unknown): value is LoadMessage {
  return (
    object(value) &&
    keys(value, ["type", "version", "lab", "chapter", "results"]) &&
    value.type === "menumotion.lab.load" &&
    value.version === 1 &&
    bounded(value) &&
    validLab(value.lab) &&
    (value.chapter === null ||
      (text(value.chapter) &&
        value.lab.chapters.some((chapter) => chapter.id === value.chapter))) &&
    validResults(value.results)
  );
}
export function validLabMessage(value: unknown): value is LabMessage {
  if (!object(value) || value.version !== 1) return false;
  if (value.type === "menumotion.lab.ready")
    return keys(value, ["type", "version"]);
  if (value.type === "menumotion.lab.error")
    return (
      keys(value, ["type", "version", "code", "message"]) &&
      identifier(value.code) &&
      nonempty(value.message)
    );
  return (
    value.type === "menumotion.lab.state" &&
    keys(value, ["type", "version", "chapter", "preset"]) &&
    (value.chapter === null || text(value.chapter)) &&
    numbers(value.preset)
  );
}
export function messageProblem(
  event: { origin: string; source: unknown; data: unknown },
  origin: string,
  sourceWindow: unknown,
  validate: (value: unknown) => boolean,
): "origin" | "source" | "schema" | null {
  if (event.origin !== origin) return "origin";
  if (!sourceWindow || event.source !== sourceWindow) return "source";
  if (!validate(event.data)) return "schema";
  return null;
}
