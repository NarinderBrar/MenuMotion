import assert from "node:assert/strict";
import test from "node:test";
import {
  intakeStatusLine,
  intakeSteps,
  shouldPollIntake,
  isPaperReadingActive,
  intakeStatusText,
  type IntakeView,
} from "../../app/pages/check-logic.ts";

function view(overrides: Partial<IntakeView>): IntakeView {
  return {
    revision: 1,
    status: "ingesting",
    report: {},
    jobs: [],
    ...overrides,
  };
}

const states = (v: IntakeView) => intakeSteps(v).map((step) => step.state);

test("preferences wait for ingestion on Check, then hold AI reading until submitted", () => {
  const ingesting = view({ video_preferences_pending: true });
  assert.deepEqual(states(ingesting), ["done", "active", "waiting", "waiting"]);
  assert.equal(shouldPollIntake(ingesting), true);
  const ready = { ...ingesting, status: "needs_input" };
  assert.deepEqual(states(ready), ["done", "done", "done", "active"]);
  assert.equal(shouldPollIntake(ready), false);
  const reading = {
    ...ready,
    video_preferences_pending: false,
    paper_reading: { status: "running" as const, completed: 0, total: 0 },
  };
  assert.equal(intakeSteps(reading)[3]?.state, "done");
  assert.equal(intakeSteps(reading)[4]?.state, "active");
});

test("paper reading has one live progress stage and completes before review sections", () => {
  const pending = view({
    status: "needs_input",
    video_preferences_pending: false,
    paper_reading: { status: "running", completed: 3, total: 8 },
  });
  assert.equal(isPaperReadingActive(pending), true);
  const steps = intakeSteps(pending);
  assert.equal(steps.filter((step) => step.state === "active").length, 1);
  assert.equal(steps.at(-1)?.label, "Reading paper");
  assert.equal(steps.at(-1)?.detail, "3 of 8 parts read");
  assert.equal(
    steps.some((step) => step.label === "AI reading"),
    false,
  );
  assert.match(intakeStatusText(pending, true), /3 of 8/);
  assert.equal(
    isPaperReadingActive({
      ...pending,
      paper_reading: { status: "succeeded", completed: 8, total: 8 },
    }),
    false,
  );
  const failed = {
    ...pending,
    paper_reading: {
      status: "failed" as const,
      completed: 3,
      total: 8,
      message: "Reading interrupted",
    },
  };
  assert.equal(isPaperReadingActive(failed), false);
  assert.equal(intakeSteps(failed).at(-1)?.state, "failed");
});

test("a queued safety check shows as starting, later steps waiting", () => {
  const steps = intakeSteps(
    view({ jobs: [{ kind: "safe_ingest", status: "queued" }] }),
  );
  assert.deepEqual(
    steps.map((step) => step.state),
    ["done", "active", "waiting", "waiting"],
  );
  assert.equal(steps[1]?.detail, "Starting…");
});

test("parsing in progress after a finished safety check", () => {
  assert.deepEqual(
    states(
      view({
        status: "parsing",
        jobs: [
          { kind: "safe_ingest", status: "succeeded" },
          { kind: "parse_sources", status: "leased" },
        ],
      }),
    ),
    ["done", "done", "active", "waiting"],
  );
});

test("ready intake asks only to create a storyboard; blocking items are counted", () => {
  const ready = intakeSteps(
    view({ status: "needs_input", report: { issues: [] } }),
  );
  assert.equal(ready[3]?.state, "done");
  const blocked = intakeSteps(
    view({
      status: "needs_input",
      report: {
        issues: [
          { code: "x", field: "f", message: "m", blocking: true },
          { code: "y", field: "g", message: "m", blocking: false },
        ],
      },
    }),
  );
  assert.equal(blocked[3]?.state, "active");
  assert.equal(blocked[3]?.label, "Questions for you");
  assert.equal(blocked[3]?.detail, "1 question below");
  assert.equal(ready[3]?.label, "Pre-filled values");
});

test("check inputs ends at pre-filled values even while planning runs", () => {
  for (const status of ["queued", "running", "succeeded", "not_started"]) {
    const steps = intakeSteps(
      view({
        status: "frozen",
        planning_request: { status, message: "Planning selected outputs" },
      }),
    );
    assert.equal(steps.length, 4);
    assert.equal(steps[3]?.label, "Pre-filled values");
    assert.equal(steps[3]?.state, "done");
  }
});

test("a failed job is reported with its error", () => {
  const steps = intakeSteps(
    view({
      jobs: [{ kind: "safe_ingest", status: "failed", error: "bad zip" }],
    }),
  );
  assert.equal(steps[1]?.state, "failed");
  assert.equal(steps[1]?.detail, "bad zip");
});

test("while AI reads the data, the step says so and Start waits", async () => {
  const { canStart } = await import("../../app/pages/check-logic.ts");
  const reading = view({
    status: "needs_input",
    data_reading: "running",
    report: { issues: [] },
  });
  assert.equal(intakeSteps(reading)[3]?.detail, "Reading your data with AI…");
  assert.equal(canStart(reading, false), false);
  assert.equal(canStart({ ...reading, data_reading: "done" }, false), true);
});

test("the shared status line shows the worker's live progress", () => {
  const leased = (progress: string | null = null) =>
    intakeStatusLine(
      intakeSteps(
        view({
          status: "parsing",
          jobs: [
            { kind: "safe_ingest", status: "succeeded" },
            { kind: "parse_sources", status: "leased", progress },
          ],
        }),
      ),
    );
  assert.equal(
    leased("Reading paper.pdf (1 of 3): text, figures and tables"),
    "Reading paper.pdf (1 of 3): text, figures and tables",
  );
  assert.equal(leased(), "Reading paper and data");
  assert.equal(
    intakeStatusLine(
      intakeSteps(
        view({
          jobs: [{ kind: "safe_ingest", status: "failed", error: "bad zip" }],
        }),
      ),
    ),
    "Safety check stopped: bad zip",
  );
  assert.equal(
    intakeStatusLine(
      intakeSteps(
        view({ status: "frozen", planning_request: { status: "succeeded" } }),
      ),
    ),
    null,
  );
});
