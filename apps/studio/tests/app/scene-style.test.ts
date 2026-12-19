import assert from "node:assert/strict";
import test from "node:test";
import { styleOf, styleRequest } from "../../workspace/scene-style.ts";

test("templates map to plain styles", () => {
  assert.equal(styleOf("scatter_fit@1"), "chart");
  assert.equal(styleOf("stage_sequence@1"), "stages");
  assert.equal(styleOf("hero_object_closeup@1"), "3d");
  assert.equal(styleOf("concept_sketch@1"), "sketch");
  assert.equal(styleOf("flow_chain@1"), "diagram");
  assert.equal(styleOf(null), null);
});

test("a style switch writes a request that keeps narration and evidence", () => {
  assert.match(styleRequest("chart"), /chart of your data.*Keep its narration/);
});
