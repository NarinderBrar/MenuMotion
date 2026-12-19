import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { readResult } from "../src/index.ts";

const fixture = readFileSync(
  new URL("./fixtures/recorded.npz", import.meta.url),
);
test("Python NPZ gives identical numeric and Unicode columns", () => {
  const { metadata, columns } = readResult(fixture);
  assert.equal(metadata.format_version, 1);
  assert.equal(metadata.row_count, 3);
  assert.equal(metadata.columns.time?.unit, "s");
  assert.equal(metadata.model_version, null);
  assert.equal(metadata.seed, null);
  assert.deepEqual(metadata.parameters, {});
  assert.ok(columns.time instanceof Float64Array);
  assert.deepEqual(Array.from(columns.time), [0, 0.5, 1]);
  assert.deepEqual(columns.label, ["α", "🧪", ""]);
});
test("reader rejects corruption and truncation", () => {
  assert.throws(() => readResult(fixture.subarray(0, fixture.length - 1)));
  const corrupt = Uint8Array.from(fixture);
  corrupt[50] = (corrupt[50] ?? 0) ^ 1;
  assert.throws(() => readResult(corrupt));
});

test("Python paper-table headings with slashes retain their names and values", () => {
  const bytes = readFileSync(
    new URL("./fixtures/grouped-heading.npz", import.meta.url),
  );
  const { metadata, columns } = readResult(bytes);
  const heading = "Horizontal (prototypical) / Neutral";
  assert.equal(metadata.columns[heading]?.unit, "ms");
  const values = columns[heading];
  assert.ok(values instanceof Float64Array);
  assert.deepEqual(Array.from(values), [530.25]);
});
