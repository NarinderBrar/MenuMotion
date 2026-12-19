/** Portable reader for the stored ZIP / NPY v1 canonical result subset. */
export interface ResultMetadata {
  format: "menumotion-result-npz";
  format_version: 1;
  dataset_hash: string;
  columns: Record<string, { unit: string; kind: "number" | "text" }>;
  row_count: number;
  model_version: string | null;
  parameters: Record<string, unknown>;
  seed: number | null;
  builder_version: string;
  reference_checks: unknown[];
}
export interface Result {
  metadata: ResultMetadata;
  columns: Record<string, Float64Array | string[]>;
}
const MAX_BYTES = 128 * 1024 * 1024;
const utf8 = new TextDecoder("utf-8", { fatal: true });
function fail(message: string): never {
  throw new Error(`Invalid canonical result: ${message}`);
}
function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++)
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return (crc ^ 0xffffffff) >>> 0;
}
function entries(bytes: Uint8Array): Map<string, Uint8Array> {
  if (bytes.length < 22 || bytes.length > MAX_BYTES + 65536) fail("ZIP size");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const end = bytes.length - 22;
  if (
    view.getUint32(end, true) !== 0x06054b50 ||
    view.getUint16(end + 4, true) !== 0 ||
    view.getUint16(end + 6, true) !== 0 ||
    view.getUint16(end + 20, true) !== 0
  )
    fail("ZIP end record");
  const count = view.getUint16(end + 10, true);
  const centralSize = view.getUint32(end + 12, true);
  let cursor = view.getUint32(end + 16, true);
  const centralStart = cursor;
  if (
    count < 2 ||
    count > 65 ||
    view.getUint16(end + 8, true) !== count ||
    cursor + centralSize !== end
  )
    fail("ZIP directory bounds");
  const result = new Map<string, Uint8Array>();
  let nextLocal = 0;
  for (let i = 0; i < count; i++) {
    if (cursor + 46 > end || view.getUint32(cursor, true) !== 0x02014b50)
      fail("ZIP directory entry");
    const flags = view.getUint16(cursor + 8, true);
    const size = view.getUint32(cursor + 24, true);
    const nameSize = view.getUint16(cursor + 28, true);
    const offset = view.getUint32(cursor + 42, true);
    const next = cursor + 46 + nameSize;
    if (
      (flags !== 0 && flags !== 0x800) ||
      view.getUint16(cursor + 10, true) !== 0 ||
      view.getUint32(cursor + 20, true) !== size ||
      view.getUint16(cursor + 30, true) !== 0 ||
      view.getUint16(cursor + 32, true) !== 0 ||
      view.getUint16(cursor + 34, true) !== 0 ||
      next > end ||
      offset !== nextLocal ||
      offset + 30 > centralStart
    )
      fail("unsupported ZIP entry");
    const name = utf8.decode(bytes.subarray(cursor + 46, next));
    const payloadStart = offset + 30 + nameSize;
    if (
      view.getUint32(offset, true) !== 0x04034b50 ||
      view.getUint16(offset + 6, true) !== flags ||
      view.getUint16(offset + 8, true) !== 0 ||
      view.getUint32(offset + 18, true) !== size ||
      view.getUint32(offset + 22, true) !== size ||
      view.getUint16(offset + 26, true) !== nameSize ||
      view.getUint16(offset + 28, true) !== 0 ||
      payloadStart + size > centralStart ||
      utf8.decode(bytes.subarray(offset + 30, payloadStart)) !== name ||
      result.has(name)
    )
      fail("ZIP local entry differs");
    const payload = bytes.subarray(payloadStart, payloadStart + size);
    const crc = crc32(payload);
    if (
      crc !== view.getUint32(cursor + 16, true) ||
      crc !== view.getUint32(offset + 14, true)
    )
      fail("ZIP checksum");
    result.set(name, payload);
    nextLocal = payloadStart + size;
    cursor = next;
  }
  if (cursor !== end || nextLocal !== centralStart)
    fail("ZIP directory length");
  return result;
}
function metadataOf(raw: Uint8Array): ResultMetadata {
  const value: unknown = JSON.parse(utf8.decode(raw));
  if (
    !object(value) ||
    value.format !== "menumotion-result-npz" ||
    value.format_version !== 1 ||
    !Number.isInteger(value.row_count) ||
    typeof value.row_count !== "number" ||
    value.row_count < 0 ||
    value.row_count > 50000 ||
    typeof value.dataset_hash !== "string" ||
    !/^sha256:[0-9a-f]{64}$/.test(value.dataset_hash) ||
    typeof value.builder_version !== "string" ||
    !object(value.parameters) ||
    !Array.isArray(value.reference_checks) ||
    !(
      value.model_version === null || typeof value.model_version === "string"
    ) ||
    !(
      value.seed === null ||
      (typeof value.seed === "number" && Number.isSafeInteger(value.seed))
    ) ||
    !object(value.columns) ||
    Object.keys(value.columns).length < 1 ||
    Object.keys(value.columns).length > 64
  )
    fail("metadata");
  for (const [name, column] of Object.entries(value.columns)) {
    if (
      !name ||
      /[\\\0]/u.test(name) ||
      name.split("/").some((part) => ["", ".", ".."].includes(part)) ||
      /^[A-Za-z]:/u.test(name) ||
      !object(column) ||
      typeof column.unit !== "string" ||
      !column.unit ||
      (column.kind !== "number" && column.kind !== "text")
    )
      fail("column metadata");
  }
  return value as unknown as ResultMetadata;
}
function arrayOf(
  raw: Uint8Array,
  kind: "number" | "text",
  count: number,
): Float64Array | string[] {
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  if (
    raw.length < 10 ||
    ![147, 78, 85, 77, 80, 89, 1, 0].every((v, i) => raw[i] === v)
  )
    fail("NPY v1 magic");
  const start = 10 + view.getUint16(8, true);
  if (start > raw.length || start % 64 !== 0 || raw[start - 1] !== 10)
    fail("NPY header length");
  const header = utf8.decode(raw.subarray(10, start));
  const match =
    /^\{'descr': '(<f8|<U[1-9][0-9]*)', 'fortran_order': False, 'shape': \(([0-9]+),\),? ?\} *\n$/.exec(
      header,
    );
  if (!match || Number(match[2]) !== count) fail("NPY header or shape");
  const descr = match[1]!;
  const width = descr === "<f8" ? 8 : Number(descr.slice(2)) * 4;
  if (
    !Number.isSafeInteger(width) ||
    width < 1 ||
    raw.length - start !== count * width
  )
    fail("NPY payload size");
  if (descr === "<f8") {
    if (kind !== "number") fail("column dtype");
    const values = new Float64Array(count);
    for (let i = 0; i < count; i++) {
      const value = view.getFloat64(start + i * 8, true);
      if (!Number.isFinite(value)) fail("nonfinite float");
      values[i] = value;
    }
    return values;
  }
  if (kind !== "text") fail("column dtype");
  const values: string[] = [];
  for (let i = 0; i < count; i++) {
    let text = "";
    for (let j = 0; j < width; j += 4) {
      const code = view.getUint32(start + i * width + j, true);
      if (code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff))
        fail("UTF-32 scalar");
      text += String.fromCodePoint(code);
    }
    values.push(text.replace(/\0+$/u, ""));
  }
  return values;
}
export function readResult(bytes: Uint8Array): Result {
  const files = entries(bytes);
  const raw = files.get("metadata.json");
  if (!raw) fail("missing metadata");
  const metadata = metadataOf(raw);
  if (files.size !== Object.keys(metadata.columns).length + 1)
    fail("extra entries");
  const columns: Record<string, Float64Array | string[]> = Object.create(
    null,
  ) as Record<string, Float64Array | string[]>;
  for (const [name, column] of Object.entries(metadata.columns)) {
    const data = files.get(`${name}.npy`);
    if (!data) fail("missing array");
    columns[name] = arrayOf(data, column.kind, metadata.row_count);
  }
  return { metadata, columns };
}

export {
  evidenceBanner,
  clamp,
  validPreset,
  observedValues,
  observedValue,
  initialPreset,
  filterRows,
  filterResults,
} from "./explorer.ts";
export type { Dataset, Results, Preset } from "./explorer.ts";
export {
  validLab,
  validResults,
  validLoad,
  validLabMessage,
  messageProblem,
  MAX_MESSAGE_BYTES,
} from "./protocol.ts";
export type { LoadMessage, LabMessage } from "./protocol.ts";
export {
  SIMULATION_LIMITS,
  SIMULATION_BANNER,
  simulationPreset,
  validateSimulation,
  runSimulation,
} from "./simulation.ts";
export type { SimulationOutput } from "./simulation.ts";
