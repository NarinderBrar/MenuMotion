import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  ExpressionError,
  evaluate,
  freeSymbols,
  parse,
} from "../src/expression.ts";

type FixtureCase = {
  readonly expr: string;
  readonly symbols: Readonly<Record<string, number>>;
  readonly expected?: number;
  readonly error?: string;
};

const fixture: readonly FixtureCase[] = JSON.parse(
  readFileSync(new URL("./fixtures/expressions.json", import.meta.url), "utf8"),
);

test("expression evaluator matches the shared fixture", () => {
  for (const [index, item] of fixture.entries()) {
    const symbols = new Set(Object.keys(item.symbols));
    const run = () => evaluate(parse(item.expr, symbols), item.symbols);
    if (item.error !== undefined) {
      assert.throws(
        run,
        (error: unknown) =>
          error instanceof ExpressionError && error.message === item.error,
        `case ${index}: ${item.expr}`,
      );
    } else {
      const actual = run();
      const tolerance = 1e-12 * Math.max(1, Math.abs(item.expected!));
      assert.ok(
        Math.abs(actual - item.expected!) <= tolerance,
        `case ${index}: ${item.expr}: ${actual} != ${item.expected}`,
      );
    }
  }
});

test("freeSymbols collects only undeclared variable names", () => {
  assert.deepEqual(
    [...freeSymbols(parse("a * exp(-k * t) + a", new Set(["a", "k", "t"])))],
    ["a", "k", "t"],
  );
  assert.deepEqual([...freeSymbols(parse("pi + e + sqrt(4)", new Set()))], []);
});

test("a declared symbol missing from values is unknown, not a prototype member", () => {
  const node = parse("constructor + 1", new Set(["constructor"]));
  assert.throws(
    () => evaluate(node, {}),
    (error: unknown) =>
      error instanceof ExpressionError &&
      error.message === "Unknown symbol: constructor",
  );
});
