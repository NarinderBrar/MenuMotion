import assert from "node:assert/strict";
import test from "node:test";
import {
  canApprove,
  clock,
  reviewSummary,
  type FinalReview,
} from "../../app/pages/review-logic.ts";

const base: FinalReview = {
  project_status: "final_review",
  candidate: { id: "c", revision: 1, video_url: "/v", ai_voice: false },
  scenes: [
    {
      id: "s1",
      title: "A",
      evidence_label: "illustration",
      start: 0,
      end: 10,
      narration: "",
      accepted: true,
      accepted_by: "Me",
      comment: null,
    },
    {
      id: "s2",
      title: "B",
      evidence_label: "recorded_data",
      start: 10,
      end: 75,
      narration: "",
      accepted: false,
      accepted_by: null,
      comment: null,
    },
  ],
  blocking_issues: [],
  all_accepted: false,
  final_approval: null,
};

test("approve only when every scene is accepted and nothing blocks", () => {
  assert.equal(canApprove(base), false);
  assert.equal(reviewSummary(base), "1 of 2 scenes accepted");
  const ready = { ...base, all_accepted: true };
  assert.equal(canApprove(ready), true);
  assert.equal(
    canApprove({ ...ready, blocking_issues: [{ code: "x", message: "m" }] }),
    false,
  );
  assert.equal(
    canApprove({ ...ready, final_approval: { by: "Me", at: "t" } }),
    false,
  );
});

test("times read as minutes and seconds", () => {
  assert.equal(clock(75), "1:15");
  assert.equal(clock(0), "0:00");
});

test("preview quality stays reviewable but cannot be finally approved", () => {
  const preview: FinalReview = {
    ...base,
    candidate: { ...base.candidate, quality: "preview" },
    all_accepted: true,
  };
  assert.equal(canApprove(preview), false);
  assert.match(reviewSummary(preview), /Preview ready/);
});
