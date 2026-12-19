import assert from "node:assert/strict";
import test from "node:test";
import {
  storyboardProgress,
  storyboardTimeEstimate,
} from "../../workspace/storyboard-progress.ts";

test("storyboard main tasks follow actual planner messages and preserve subtask text", () => {
  const messages = [
    ["Reading paper evidence", 0],
    ["Reviewed evidence batch 2 of 9", 0],
    ["Planning selected outputs", 1],
    ["Selecting key topics", 1],
    ["Writing video scenes", 1],
    ["Planning interactive lab", 1],
    ["Writing research page", 1],
    ["Checking storyboard evidence", 2],
    ["Shortening on-screen text that does not fit", 2],
    ["Fixing scenes that failed checks", 2],
    ["Saving storyboard draft", 3],
  ] as const;
  for (const [message, index] of messages) {
    const progress = storyboardProgress({ status: "running", message });
    assert.equal(progress.message, message);
    assert.deepEqual(
      progress.steps.map((step) => step.state),
      progress.steps.map((_, i) =>
        i < index ? "done" : i === index ? "active" : "waiting",
      ),
    );
  }
});

test("queued, stopped and complete storyboards have honest progress", () => {
  assert.equal(
    storyboardProgress({ status: "queued" }).steps[0]?.state,
    "active",
  );
  const stopped = storyboardProgress({
    status: "not_started",
    message: "Planner unavailable",
  });
  assert.equal(stopped.failed, true);
  assert.equal(stopped.message, "Planner unavailable");
  assert.equal(stopped.steps[0]?.state, "failed");
  assert.ok(
    storyboardProgress({ status: "succeeded" }).steps.every(
      (step) => step.state === "done",
    ),
  );
});

test("a stopped stage uses structured failure details and marks the correct main task", () => {
  const progress = storyboardProgress({
    status: "not_started",
    message: "Old generic message",
    failure: {
      stage: "scenes",
      code: "invalid_output",
      message: "Storyboard scenes stopped. A source figure ID is missing.",
      retryable: true,
      issues: [
        {
          path: "/scenes/0/sketch/objects/0/figure/figure_id",
          code: "missing",
          hint: "Provide a source figure ID.",
        },
      ],
    },
  });
  assert.equal(
    progress.message,
    "Storyboard scenes stopped. A source figure ID is missing.",
  );
  assert.deepEqual(
    progress.steps.map((step) => step.state),
    ["done", "failed", "waiting", "waiting"],
  );
});

test("evidence batches report a determinate count only while running", () => {
  assert.deepEqual(
    storyboardProgress({
      status: "running",
      message: "Reviewed evidence batch 31 of 87",
    }).batches,
    { completed: 31, total: 87 },
  );
  assert.equal(
    storyboardProgress({
      status: "running",
      message: "Reviewed evidence batch 3",
    }).batches,
    null,
  );
  assert.equal(
    storyboardProgress({
      status: "not_started",
      message: "Reviewed evidence batch 3 of 9",
    }).batches,
    null,
  );
});

test("timing is an explicit range and an overrun never becomes a zero countdown", () => {
  const planning = {
    status: "running",
    message: "Writing video scenes",
    progress: {
      percentage: 47,
      remaining_seconds: 240,
      over_estimate: false,
      basis: "recent_runs" as const,
    },
  };
  assert.equal(storyboardProgress(planning).percentage, 47);
  assert.equal(
    storyboardTimeEstimate(planning),
    "Estimated time left: 3–6 min",
  );
  planning.progress.over_estimate = true;
  assert.match(
    storyboardTimeEstimate(planning),
    /Taking longer than estimated/,
  );
  assert.equal(storyboardProgress(planning).percentage, 47);
  planning.status = "succeeded";
  assert.equal(storyboardProgress(planning).percentage, 100);
  assert.equal(storyboardTimeEstimate(planning), "Draft ready");
  assert.equal(
    storyboardTimeEstimate({ status: "queued" }),
    "Waiting to start",
  );
  assert.equal(storyboardTimeEstimate(), "Estimating time remaining…");
});
