import assert from "node:assert/strict";
import test from "node:test";
import {
  canApproveStoryboard,
  renderOutdated,
  runSummary,
  sceneState,
} from "../../workspace/production-status.ts";

const job = (status: string) => ({ id: status, status, error: null });

test("storyboard approval is offered only during storyboard review", () => {
  assert.equal(canApproveStoryboard("storyboard_review"), true);
  for (const state of [undefined, "planning", "generating", "final_review"]) {
    assert.equal(canApproveStoryboard(state), false);
  }
  assert.equal(
    runSummary({ s1: [null] }, null, "complete").text,
    "Your video is ready.",
  );
});

test("scene state from its chunk jobs; cached chunks count as done", () => {
  assert.equal(sceneState([null, job("succeeded")]), "done");
  assert.equal(sceneState([job("succeeded"), job("leased")]), "rendering");
  assert.equal(sceneState([job("queued")]), "waiting");
  assert.equal(sceneState([job("succeeded"), job("failed")]), "failed");
});

test("run summary counts ready scenes and names the next step", () => {
  const scenes = { s1: [job("succeeded")], s2: [job("queued")] };
  assert.equal(
    runSummary(scenes, null, "running").text,
    "Rendering scenes: 1 of 2 ready",
  );
  const all = { s1: [job("succeeded")], s2: [null] };
  assert.equal(
    runSummary(all, job("leased"), "running").text,
    "Rendering final video…",
  );
  assert.equal(
    runSummary(all, job("succeeded"), "running").text,
    "Your video is ready.",
  );
  assert.equal(
    runSummary({ s1: [job("failed")] }, null, "running").text,
    "A scene couldn't be rendered. Try it again below.",
  );
});

test("a finished render is outdated once the storyboard is back in review", () => {
  // 2026-11-21: after scene edits the Render page still said "Your video is ready."
  assert.equal(renderOutdated("storyboard_review", "complete"), true);
  assert.equal(renderOutdated("storyboard_review", "cancelled"), true);
  assert.equal(renderOutdated("storyboard_review", "running"), false);
  assert.equal(renderOutdated("storyboard_review", undefined), false);
  assert.equal(renderOutdated("final_review", "complete"), false);
  assert.equal(renderOutdated("generating", "running"), false);
});
