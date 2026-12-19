import test from "node:test";
import assert from "node:assert/strict";
import {
  regenerationProgress,
  targetKey,
  updateRequest,
  regenerationRequest,
} from "../workspace/change-requests.ts";
import type {
  ChangeBatch,
  ChangeTarget,
} from "../workspace/change-requests.ts";

test("request identity includes surface and frozen page index", () => {
  assert.notEqual(
    targetKey({ surface: "video", item: "0" }),
    targetKey({ surface: "page", item: "0" }),
  );
  assert.notEqual(
    targetKey({ surface: "page", item: "0" }),
    targetKey({ surface: "page", item: "1" }),
  );
});

test("regeneration preserves a written renderer and style request", () => {
  const target: ChangeTarget = { surface: "video", item: "s05" };
  const value = regenerationRequest(target, "  3D animation with Blender  ");
  assert.deepEqual(value, {
    target,
    action: "regenerate",
    text: "3D animation with Blender",
  });
  assert.match(
    regenerationRequest(target).text,
    /Keep narration, timing and evidence/,
  );
});
test("editing and removing a request preserves siblings and caller data", () => {
  const target: ChangeTarget = { surface: "video", item: "s1" };
  const sibling = {
    target: { surface: "lab", item: "s1" } as const,
    text: "Keep me",
  };
  const original = [{ target, text: "Old request" }, sibling];
  const revised = updateRequest(original, target, "  Clarify the title  ");
  assert.deepEqual(revised, [sibling, { target, text: "Clarify the title" }]);
  assert.equal(original[0]?.text, "Old request");
  assert.deepEqual(updateRequest(revised, target, " \n "), [sibling]);
});

test("regeneration progress follows the dispatcher's reported step", () => {
  const regen = (item: string) => ({
    target: { surface: "video", item } as const,
    text: "Regenerate",
    action: "regenerate" as const,
  });
  const batch: ChangeBatch = {
    id: "b",
    state: "pending",
    preparation_hash: null,
    frozen_revision: 3,
    requests: [regen("s02"), regen("s11")],
    proposals: [],
    direct_diff: null,
    resolution: null,
  };
  const states = (b: ChangeBatch, item?: string) =>
    regenerationProgress(b, item).steps.map((s) => s.state);
  assert.deepEqual(states(batch), ["active", "waiting", "waiting", "waiting"]);
  const rendering = {
    ...batch,
    preparation_hash: "sha256:x",
    progress: {
      item: "s02",
      message: "T: rendering preview frames (attempt 2 of 5)",
    },
  };
  assert.deepEqual(states(rendering, "s02"), [
    "done",
    "done",
    "active",
    "waiting",
  ]);
  assert.equal(
    regenerationProgress(rendering, "s02").message,
    "T: rendering preview frames (attempt 2 of 5)",
  );
  assert.equal(states(rendering, "s11")[0], "active");
  assert.match(regenerationProgress(rendering, "s11").message, /scene s02/);
  const later = {
    ...rendering,
    progress: { item: "s11", message: "T: writing" },
  };
  assert.ok(states(later, "s02").every((s) => s === "done"));
});
