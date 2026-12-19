import assert from "node:assert/strict";
import { test } from "node:test";
import type { ProjectSpec } from "../../../packages/spec-types/src/generated.ts";
import { unboundChartScenes } from "../workspace/attach-results.ts";

const scene = (id: string, visual: Record<string, unknown> | null) => ({
  id,
  visual,
});
const doc = (scenes: unknown[]) =>
  ({ storyboard: { scenes } }) as unknown as ProjectSpec;

test("only matplotlib scenes naming a dataset without results are unbound", () => {
  const ref = { name: "r", sha256: `sha256:${"a".repeat(64)}` };
  assert.deepEqual(
    unboundChartScenes(
      doc([
        scene("a", { adapter: "matplotlib", params: { dataset_id: "d" } }),
        scene("b", {
          adapter: "matplotlib",
          params: { dataset_id: "d" },
          results_ref: ref,
        }),
        scene("c", { adapter: "threejs", params: { dataset_id: "d" } }),
        scene("d", { adapter: "manim", params: {} }),
        scene("e", null),
      ]),
    ),
    ["a"],
  );
});
