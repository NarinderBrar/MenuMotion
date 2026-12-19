import test from "node:test";
import assert from "node:assert/strict";
import {
  MAX_ACTIVITY,
  PAGE_SIZE,
  activityTitleText,
  cardsStatusText,
  eventMessage,
  eventTime,
  frozenText,
  humanize,
  isValidProjectId,
  jobText,
  mergeEvents,
  nextOffset,
  previousOffset,
  shouldAcceptEvent,
  stageText,
  uploadText,
} from "../../app/pages/projects.ts";
import type {
  ActivityEvent,
  ProjectSummary,
} from "../../app/pages/projects.ts";

function project(overrides: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    id: "123e4567-e89b-12d3-a456-426614174000",
    title: "Synthetic cohort",
    status: "planning_ready",
    verified_uploads: 2,
    pending_uploads: 1,
    attempt_count: 1,
    max_attempts: 3,
    resume: { label: "Resume intake", href: "/intake?project=1" },
    ...overrides,
  };
}

function event(overrides: Partial<ActivityEvent> = {}): ActivityEvent {
  return {
    id: "1",
    type: "project.updated",
    payload: { status: "planning_ready" },
    created_at: "2026-01-02T03:04:05.000Z",
    ...overrides,
  };
}

test("page size and activity cap keep the old dashboard limits", () => {
  assert.equal(PAGE_SIZE, 20);
  assert.equal(MAX_ACTIVITY, 50);
});
test("project ids match the dashboard uuid check", () => {
  assert.equal(isValidProjectId(project().id), true);
  for (const value of ["", "project-1", null, 3, "not-a-uuid"]) {
    assert.equal(isValidProjectId(value), false);
  }
});
test("humanize turns snake_case into words", () => {
  assert.equal(humanize("intake_ready"), "intake ready");
  assert.equal(humanize("plain"), "plain");
});
test("stage and upload text keep the old wording", () => {
  assert.equal(stageText(project()), "Stage: planning ready");
  assert.equal(
    uploadText(project()),
    "2 verified uploads · 1 waiting for upload",
  );
});
test("job text shows kind, status and attempt counts", () => {
  assert.equal(
    jobText(
      project({
        job_kind: "evidence_extraction",
        job_status: "in_progress",
        attempt_count: 2,
        max_attempts: 4,
      }),
    ),
    "evidence extraction: in progress · attempt 2 of 4",
  );
  assert.equal(jobText(project()), null);
});
test("frozen text falls back to the queued planning message", () => {
  assert.equal(
    frozenText(project({ intake_status: "frozen" })),
    "Intake frozen. Evidence and planning queued.",
  );
  assert.equal(
    frozenText(
      project({
        intake_status: "frozen",
        planning_message: "Waiting on files.",
      }),
    ),
    "Intake frozen. Waiting on files.",
  );
  assert.equal(frozenText(project()), null);
});
test("activity messages format job and project events", () => {
  assert.equal(
    eventMessage(
      event({
        type: "job.progress",
        payload: {
          kind: "evidence_extraction",
          status: "in_progress",
          attempt: 2,
        },
      }),
    ),
    "evidence extraction: in progress (attempt 2)",
  );
  assert.equal(
    eventMessage(
      event({ type: "evidence.ingested", payload: { status: "done" } }),
    ),
    "evidence ingested: done",
  );
  assert.equal(eventMessage(event({ payload: {} })), "project updated");
});
test("activity times use the local timestamp text", () => {
  assert.equal(
    eventTime("2026-01-02T03:04:05.000Z"),
    new Date("2026-01-02T03:04:05.000Z").toLocaleString(),
  );
});
test("activity titles name the selected project or fall back", () => {
  assert.equal(
    activityTitleText("Synthetic cohort"),
    "Activity · Synthetic cohort",
  );
  assert.equal(activityTitleText(), "Activity · Selected project");
  assert.equal(activityTitleText(""), "Activity · Selected project");
});
test("card status text covers counted, empty page and empty dashboard", () => {
  assert.equal(cardsStatusText(20, 5), "");
  assert.equal(
    cardsStatusText(20, 0),
    "No projects on this page. Use Previous to return.",
  );
  assert.equal(
    cardsStatusText(0, 0),
    "No projects yet. Drop a ZIP on New project to begin.",
  );
});
test("pagination offsets move by a page and never go below zero", () => {
  assert.equal(nextOffset(0), 20);
  assert.equal(nextOffset(20), 40);
  assert.equal(previousOffset(0), 0);
  assert.equal(previousOffset(40), 20);
});
test("only positive numeric event ids newer than the cursor are accepted", () => {
  assert.equal(shouldAcceptEvent(event({ id: "11" }), "10"), true);
  assert.equal(shouldAcceptEvent(event({ id: "10" }), "10"), false);
  assert.equal(shouldAcceptEvent(event({ id: "9" }), "10"), false);
  assert.equal(shouldAcceptEvent(event({ id: "0" }), "0"), false);
  assert.equal(shouldAcceptEvent(event({ id: "abc" }), "0"), false);
  assert.equal(shouldAcceptEvent(event({ id: "12" }), "not-a-cursor"), true);
});
test("merging activity keeps order, drops duplicates and caps the feed", () => {
  const current = [event({ id: "1" }), event({ id: "2" })];
  const merged = mergeEvents(current, [
    event({ id: "2" }),
    event({ id: "3" }),
    event({ id: "3" }),
  ]);
  assert.deepEqual(
    merged.map((item) => item.id),
    ["1", "2", "3"],
  );
  const many = Array.from({ length: MAX_ACTIVITY + 5 }, (_, index) =>
    event({ id: String(index + 1) }),
  );
  const capped = mergeEvents([], many);
  assert.equal(capped.length, MAX_ACTIVITY);
  assert.equal(capped[0]?.id, "6");
  assert.equal(capped.at(-1)?.id, String(MAX_ACTIVITY + 5));
});

test("author activity hides queue churn and collapses repeats", async () => {
  const { plainActivity } = await import("../../app/pages/projects.ts");
  const job = (status: string, id: string) => ({
    id,
    type: "job.updated",
    created_at: "2026-11-12T16:10:00Z",
    payload: { kind: "render_chunk", status, attempt: 1 },
  });
  const lines = plainActivity([
    job("queued", "1"),
    job("leased", "2"),
    job("succeeded", "3"),
    job("succeeded", "4"),
    job("failed", "5"),
    { id: "6", type: "llm.started", created_at: "x", payload: {} },
    {
      id: "7",
      type: "project.changed",
      created_at: "x",
      payload: { status: "planning" },
    },
  ] as never);
  assert.deepEqual(
    lines.map((line) => line.text),
    [
      "Scene picture: done ×2",
      "Scene picture: couldn't finish",
      "Writing round 1…",
    ],
  );
});

test("cards say where a project is in plain words", async () => {
  const { cardStatus } = await import("../../app/pages/projects.ts");
  const card = (status: string) => cardStatus({ status } as never);
  assert.equal(card("ingesting"), "Checking your files…");
  assert.equal(card("needs_input"), "Ready for you to start round 1");
  assert.equal(card("storyboard_review"), "Round 1 ready to review");
});
