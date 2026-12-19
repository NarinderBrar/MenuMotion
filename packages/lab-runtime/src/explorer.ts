import type { LabSpec, Parameter } from "../../spec-types/src/generated.ts";

export interface Dataset {
  label: "recorded_data" | "model_output";
  units: Record<string, string>;
  columns: Record<string, number[] | string[]>;
}
export type Results = Record<string, Dataset>;
export type Preset = Record<string, number>;

/** This copy is owned by the runtime. No presentation or text from LabSpec is used. */
export function evidenceBanner(results: Results): string {
  const labels = new Set(Object.values(results).map((data) => data.label));
  if (!labels.size) return "No evidence loaded";
  return [
    labels.has("model_output") ? "Model output · computed, not measured" : "",
    labels.has("recorded_data") ? "Recorded data" : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function clamp(value: number, param: Parameter): number {
  if (!Number.isFinite(value)) throw new Error("Filter must be finite.");
  return Math.max(param.min, Math.min(param.max, value));
}
export function validPreset(preset: Preset, params: Parameter[]): boolean {
  return Object.entries(preset).every(([key, value]) => {
    const param = params.find((item) => item.id === key);
    return (
      param &&
      Number.isFinite(value) &&
      value >= param.min &&
      value <= param.max
    );
  });
}
/** Select only values actually present in numeric result columns within spec bounds. */
export function observedValues(param: Parameter, results: Results): number[] {
  const values = new Set<number>();
  for (const data of Object.values(results)) {
    const column = Object.hasOwn(data.columns, param.id)
      ? data.columns[param.id]
      : undefined;
    for (const value of column ?? []) {
      if (typeof value === "number" && value >= param.min && value <= param.max)
        values.add(value);
    }
  }
  return [...values].sort((a, b) => a - b);
}
export function observedValue(
  value: number,
  param: Parameter,
  results: Results,
): number {
  const bounded = clamp(value, param);
  const values = observedValues(param, results);
  if (!values.length)
    throw new Error(`No observed values for ${param.id} within bounds.`);
  return values.reduce((best, next) =>
    Math.abs(next - bounded) < Math.abs(best - bounded) ? next : best,
  );
}
export function initialPreset(
  lab: LabSpec,
  chapter: string | null,
  results: Results,
): Preset {
  const selected = lab.chapters.find((item) => item.id === chapter);
  if (chapter !== null && !selected) throw new Error("Unknown chapter.");
  const preset = selected?.preset ?? {};
  if (!validPreset(preset, lab.params))
    throw new Error("Chapter preset is outside parameter bounds.");
  // A control whose column exists in no dataset cannot filter anything: it is left
  // out of the preset (the UI shows it disabled) instead of failing the whole lab.
  // A chapter applies only its own filters (visible controls and preset keys), so a
  // control meant for another chapter's dataset cannot leak into this one through a
  // shared column name. With no chapter selected, every filter applies.
  const own = selected
    ? new Set([...selected.visible_controls, ...Object.keys(preset)])
    : null;
  return Object.fromEntries(
    lab.params
      .filter((param) => !own || own.has(param.id))
      .filter((param) => observedValues(param, results).length > 0)
      .map((param) => [
        param.id,
        observedValue(
          Object.hasOwn(preset, param.id) ? preset[param.id]! : param.default,
          param,
          results,
        ),
      ]),
  );
}
/** Numeric filters mean <= threshold, applied only to datasets that have that column
 * (a lab's filters span several datasets). Returned indices refer to original rows. */
export function filterRows(data: Dataset, preset: Preset): number[] {
  const columns = Object.values(data.columns);
  const count = columns[0]?.length ?? 0;
  const filters = Object.entries(preset).filter(([key]) =>
    Object.hasOwn(data.columns, key),
  );
  const rows: number[] = [];
  for (let row = 0; row < count; row++) {
    if (
      filters.every(([key, limit]) => {
        const value = data.columns[key]?.[row];
        return typeof value === "number" && value <= limit;
      })
    )
      rows.push(row);
  }
  return rows;
}
export function filterResults(
  results: Results,
  preset: Preset,
): Record<string, number[]> {
  return Object.fromEntries(
    Object.entries(results).map(([id, data]) => [id, filterRows(data, preset)]),
  );
}
