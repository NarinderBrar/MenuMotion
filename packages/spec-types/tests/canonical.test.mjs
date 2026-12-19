import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  canonicalJson,
  contentHash,
  specContentHash,
} from "../src/canonical.ts";

const fixtures = new URL("../fixtures/", import.meta.url);
const vectors = JSON.parse(
  await readFile(new URL("hash-vectors.json", fixtures), "utf8"),
);
for (const vector of vectors) {
  test(`shared canonical/hash vector: ${vector.name}`, async () => {
    assert.equal(canonicalJson(vector.input), vector.canonical);
    assert.equal(await contentHash(vector.input), vector.sha256);
  });
}

test("Python-normalized project and nested hashes agree in TypeScript", async () => {
  const project = JSON.parse(
    await readFile(new URL("project-v1.json", fixtures), "utf8"),
  );
  for (const spec of [
    project,
    project.storyboard,
    project.storyboard.scenes[0],
    project.lab,
  ]) {
    assert.equal(await specContentHash(spec), spec.content_hash);
  }
  const initial = await specContentHash(project);
  project.content_hash = "sha256:" + "0".repeat(64);
  assert.equal(await specContentHash(project), initial);
  project.storyboard.content_hash = "sha256:" + "0".repeat(64);
  assert.notEqual(await specContentHash(project), initial);
});

test("canonical JSON rejects nonportable JavaScript values", () => {
  for (const value of [
    { [Symbol("hidden")]: 1 },
    undefined,
    NaN,
    Infinity,
    2 ** 53,
    1n,
    new Date(),
    [undefined],
    "\ud800",
    Array(1),
  ]) {
    assert.throws(() => canonicalJson(value));
  }
});
