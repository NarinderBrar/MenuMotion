import assert from "node:assert/strict";
import test from "node:test";
import { isDetailedStoryboard } from "../workspace/scene-style.ts";
import { newScene } from "../workspace/logic.ts";
import type { StoryboardSpec } from "../../../packages/spec-types/src/generated.ts";

test("explicit production mode preserves Basic even with generated figure animations", () => {
  const scene = {
    ...newScene("s1"),
    generation: { route: "generated" as const, attempts: 1 },
  };
  assert.equal(
    isDetailedStoryboard({ production_style: "basic", scenes: [scene] }),
    false,
  );
  assert.equal(
    isDetailedStoryboard({ production_style: "detailed", scenes: [scene] }),
    true,
  );
});

test("legacy Detailed storyboards remain editable without changing revision hashes", () => {
  const scene = {
    ...newScene("s1"),
    generation: { route: "generated" as const, attempts: 1 },
  };
  const board: StoryboardSpec = {
    scenes: [scene],
    style_guide: {
      background: "#000000",
      foreground: "#ffffff",
      palette: ["#112233", "#445566"],
      font: "DejaVu Sans" as const,
      direction: "Reveal the source-backed mechanism.",
    },
  };
  assert.equal(isDetailedStoryboard(board), true);
  assert.equal(isDetailedStoryboard({ scenes: [newScene("s1")] }), false);
});
