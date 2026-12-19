import test from "node:test";
import assert from "node:assert/strict";
import {
  clampDuration,
  durationText,
  issueToControlId,
  resolveOutputs,
  resolveNarration,
  getVisibleInstructionBoxes,
  isInstructionsMissingOverall,
  isOutputMissing,
  getMissingInstructionBoxes,
  instructionsHeaderCopy,
  buildCorrectionsPayload,
  canStart,
  intakeStatusText,
  metadataText,
  getRoleOptions,
  shouldPollIntake,
  hasManuscript,
  manuscriptStatusText,
  isValidProjectId,
  MIN_DURATION_S,
  MAX_DURATION_S,
  DURATION_STEP_S,
  type CheckFormState,
  type IntakeFile,
  type IntakeReport,
  type IntakeView,
} from "../../app/pages/check-logic.ts";

test("narration defaults to AI without a recording and preserves explicit choices", () => {
  assert.deepEqual(resolveNarration(), { mode: "ai", voice: "af_heart" });
  assert.equal(
    resolveNarration({ voiceover: true } as IntakeReport).mode,
    "uploaded",
  );
  assert.deepEqual(
    resolveNarration(undefined, {
      narration: { mode: "silent", voice: "am_adam" },
    }),
    { mode: "silent", voice: "am_adam" },
  );
});

test("duration clamping and rounding", () => {
  assert.equal(MIN_DURATION_S, 60);
  assert.equal(MAX_DURATION_S, 480);
  assert.equal(DURATION_STEP_S, 15);

  assert.equal(clampDuration(60), 60);
  assert.equal(clampDuration(180), 180);
  assert.equal(clampDuration(45), 60);
  assert.equal(clampDuration(250), 255);
  assert.equal(clampDuration(480), 480);
  assert.equal(clampDuration(600), 480);
  assert.equal(clampDuration(70), 75);
  assert.equal(clampDuration(67), 60);
  assert.equal(clampDuration(68), 75);
  assert.equal(clampDuration(120), 120);

  // Fallbacks on invalid numbers
  assert.equal(clampDuration(undefined), 90);
  assert.equal(clampDuration(null), 90);
  assert.equal(clampDuration(Number.NaN), 90);
  assert.equal(clampDuration(undefined, 120), 120);
});

test("mapping issue fields to DOM control ids", () => {
  assert.equal(issueToControlId("video"), "video");
  assert.equal(issueToControlId("lab"), "lab");
  assert.equal(issueToControlId("page"), "page");
  assert.equal(issueToControlId("instructions"), "instructions");
  assert.equal(issueToControlId("instructions.video"), "video");
  assert.equal(issueToControlId("instructions.lab"), "lab");
  assert.equal(issueToControlId("instructions.page"), "page");
  assert.equal(issueToControlId("video.target_duration_s"), "duration_s");
  assert.equal(issueToControlId("target_duration_s"), "duration_s");
  assert.equal(issueToControlId("outputs.video"), "output-video");
  assert.equal(issueToControlId("outputs.lab"), "output-lab");
  assert.equal(issueToControlId("outputs.page"), "output-page");
  assert.equal(
    issueToControlId("sources/src-123/units/col_a"),
    "sources/src-123/units/col_a",
  );
  assert.equal(
    issueToControlId("sources/src-123/role"),
    "sources/src-123/role",
  );
  assert.equal(
    issueToControlId("sources/src-123/evidence_label"),
    "sources/src-123/evidence_label",
  );
  assert.equal(
    issueToControlId("sources/src-123/transcript"),
    "sources/src-123/transcript",
  );
  assert.equal(
    issueToControlId("sources/src-123/diagnostics"),
    "sources/src-123/diagnostics",
  );
  assert.equal(issueToControlId(""), "");
});

test("resolveOutputs defaults: page ticked by default, respects report and corrections", () => {
  // Empty inputs -> video=true, lab=false, page=true
  assert.deepEqual(resolveOutputs(null, null), {
    video: true,
    lab: false,
    page: true,
  });

  // Report video.include_lab is respected when report.outputs not present
  const reportLegacy: IntakeReport = {
    video: { audience: "general", target_duration_s: 90, include_lab: true },
  };
  assert.deepEqual(resolveOutputs(reportLegacy, null), {
    video: true,
    lab: true,
    page: true,
  });

  // Report outputs takes precedence over video.include_lab
  const reportWithOutputs: IntakeReport = {
    outputs: { video: false, lab: true, page: false },
    video: { audience: "general", target_duration_s: 90, include_lab: false },
  };
  assert.deepEqual(resolveOutputs(reportWithOutputs, null), {
    video: false,
    lab: true,
    page: false,
  });

  // Corrections override report
  assert.deepEqual(
    resolveOutputs(reportWithOutputs, {
      outputs: { video: true, lab: false, page: true },
    }),
    {
      video: true,
      lab: false,
      page: true,
    },
  );
});

test("getVisibleInstructionBoxes returns ticked outputs only", () => {
  assert.deepEqual(
    getVisibleInstructionBoxes({ video: true, lab: true, page: true }),
    ["video", "lab", "page"],
  );
  assert.deepEqual(
    getVisibleInstructionBoxes({ video: true, lab: false, page: false }),
    ["video"],
  );
  assert.deepEqual(
    getVisibleInstructionBoxes({ video: false, lab: false, page: false }),
    [],
  );
});

test("isInstructionsMissingOverall detects missing instructions source or issues", () => {
  assert.equal(isInstructionsMissingOverall(null), false);
  assert.equal(
    isInstructionsMissingOverall({ instructions_source: "missing" }),
    true,
  );
  assert.equal(
    isInstructionsMissingOverall({ instructions_source: "file" }),
    false,
  );
  assert.equal(
    isInstructionsMissingOverall({
      issues: [
        {
          code: "missing_instructions",
          field: "instructions",
          message: "Missing",
          blocking: true,
        },
      ],
    }),
    true,
  );
  assert.equal(
    isInstructionsMissingOverall({
      issues: [
        {
          code: "other_issue",
          field: "video",
          message: "Warn",
          blocking: false,
        },
      ],
    }),
    false,
  );
});

test("instructionsHeaderCopy returns correct copy when missing vs present", () => {
  const missingCopy = instructionsHeaderCopy({
    instructions_source: "missing",
  });
  assert.equal(missingCopy.heading, "What would you like us to make?");
  assert.equal(
    missingCopy.subtitle,
    "We couldn't find instructions in your upload. Answer here. You don't need to upload again.",
  );

  const presentCopy = instructionsHeaderCopy({
    instructions_source: "file",
  });
  assert.equal(presentCopy.heading, "Instructions and source details");
  assert.equal(presentCopy.subtitle, undefined);
});

test("isOutputMissing and getMissingInstructionBoxes", () => {
  const outputs = { video: true, lab: true, page: true };
  const report: IntakeReport = {
    instructions_source: "file",
    instructions: {
      video: "Detailed video script",
      lab: "", // missing from file
    },
  };

  // Video is present in file, lab is missing in file
  assert.equal(isOutputMissing("video", outputs, report), false);
  assert.equal(isOutputMissing("lab", outputs, report), true);
  // Page is always optional
  assert.equal(isOutputMissing("page", outputs, report), false);

  assert.deepEqual(getMissingInstructionBoxes(outputs, report), ["lab"]);

  // If user typed into lab box, it is no longer missing
  assert.equal(isOutputMissing("lab", outputs, report, "Lab step 1"), false);
  assert.deepEqual(
    getMissingInstructionBoxes(outputs, report, { lab: "Lab step 1" }),
    [],
  );

  // Unticked outputs are never missing
  assert.equal(
    isOutputMissing("lab", { video: true, lab: false, page: true }, report),
    false,
  );
});

test("buildCorrectionsPayload sends new fields only when report.outputs exists", () => {
  const form: CheckFormState = {
    outputs: { video: true, lab: true, page: false },
    duration_s: 135,
    video: "New video instructions",
    lab: "New lab instructions",
    page: "Page instructions",
    sources: {
      "src-1": { role: "manuscript" },
    },
  };

  // 1. Without report.outputs (legacy API): new fields omitted
  const legacyReport: IntakeReport = {};
  const payloadLegacy = buildCorrectionsPayload(form, legacyReport);
  assert.deepEqual(payloadLegacy, {
    video: "New video instructions",
    lab: "New lab instructions",
    sources: {
      "src-1": { role: "manuscript" },
    },
  });
  assert.equal("outputs" in payloadLegacy, false);
  assert.equal("duration_s" in payloadLegacy, false);
  assert.equal("page" in payloadLegacy, false);

  // 2. With report.outputs (new API supported): new fields included
  const newReport: IntakeReport = {
    outputs: { video: true, lab: false, page: true },
  };
  const payloadNew = buildCorrectionsPayload(form, newReport);
  assert.deepEqual(payloadNew, {
    video: "New video instructions",
    lab: "New lab instructions",
    sources: {
      "src-1": { role: "manuscript" },
    },
    outputs: { video: true, lab: true, page: false },
    duration_s: 135,
    page: "Page instructions",
  });
});

test("canStart rules: no blocking issues, or unsaved answers the button will save", () => {
  const baseView: IntakeView = {
    revision: 1,
    status: "needs_input",
    report: {
      issues: [],
    },
  };

  // Ready when not dirty and no blocking issues
  assert.equal(canStart(baseView, false), true);

  // Unsaved answers: the same button saves them first
  assert.equal(canStart(baseView, true), true);
  assert.equal(
    canStart(
      {
        ...baseView,
        report: {
          issues: [{ code: "x", field: "f", message: "m", blocking: true }],
        },
      },
      true,
    ),
    true,
  );

  // Disabled if null view or no report
  assert.equal(canStart(null, false), false);
  assert.equal(
    canStart({ revision: 1, status: "needs_input", report: {} }, false),
    true,
  );

  // Disabled if status is frozen
  assert.equal(canStart({ ...baseView, status: "frozen" }, false), false);

  // Disabled if any job failed or cancelled
  assert.equal(
    canStart(
      {
        ...baseView,
        jobs: [{ status: "failed", error: "OOM" }],
      },
      false,
    ),
    false,
  );
  assert.equal(
    canStart(
      {
        ...baseView,
        jobs: [{ status: "cancelled" }],
      },
      false,
    ),
    false,
  );

  // Allowed with non-blocking issues (warnings)
  assert.equal(
    canStart(
      {
        ...baseView,
        report: {
          issues: [
            {
              code: "warn",
              field: "video",
              message: "Tip",
              blocking: false,
            },
          ],
        },
      },
      false,
    ),
    true,
  );

  // Disabled with any blocking issue
  assert.equal(
    canStart(
      {
        ...baseView,
        report: {
          issues: [
            {
              code: "missing_instructions",
              field: "instructions",
              message: "Required",
              blocking: true,
            },
          ],
        },
      },
      false,
    ),
    false,
  );
});

test("intakeStatusText keeps exact status messages", () => {
  assert.equal(intakeStatusText(null, false), "Loading intake…");
  assert.equal(
    intakeStatusText(null, true),
    "Your answers are saved when you press Create storyboard.",
  );

  const view: IntakeView = {
    revision: 1,
    status: "needs_input",
    report: {},
  };
  assert.equal(intakeStatusText(view, false), "");
  assert.equal(
    intakeStatusText({ ...view, report: { ready: true } }, false),
    "Everything is in place. Press Create storyboard.",
  );

  const ingestingView: IntakeView = {
    revision: 1,
    status: "ingesting",
    report: {},
  };
  assert.equal(
    intakeStatusText(ingestingView, false),
    "Safety check: Starting…",
  );

  assert.equal(
    intakeStatusText(
      {
        ...ingestingView,
        status: "parsing",
        jobs: [
          { kind: "safe_ingest", status: "succeeded" },
          {
            kind: "parse_sources",
            status: "leased",
            progress: "Extracting figures from paper.pdf",
          },
        ],
      },
      false,
    ),
    "Extracting figures from paper.pdf",
  );
  assert.equal(
    intakeStatusText({ ...view, data_reading: "running" }, false),
    "Pre-filled values: Reading your data with AI…",
  );

  const frozenView: IntakeView = {
    revision: 1,
    status: "frozen",
    report: {},
    planning_request: { message: "Round 1 planning in progress." },
  };
  assert.equal(
    intakeStatusText(frozenView, false),
    "Intake frozen. Round 1 planning in progress.",
  );

  const frozenDefault: IntakeView = {
    revision: 1,
    status: "frozen",
    report: {},
  };
  assert.equal(
    intakeStatusText(frozenDefault, false),
    "Intake frozen. Evidence and planning queued.",
  );
  assert.equal(
    intakeStatusText({ ...frozenDefault, can_reopen: true }, false),
    "Storyboard planning cancelled. Resume operation to continue, or choose Edit inputs to change figure treatments and other settings.",
  );

  const failedView: IntakeView = {
    revision: 1,
    status: "needs_input",
    report: {},
    jobs: [{ status: "failed", error: "Parser crashed" }],
  };
  assert.equal(
    intakeStatusText(failedView, false),
    "Processing stopped: Parser crashed. Check the upload and start a new project with corrected files.",
  );
  assert.equal(
    intakeStatusText(
      {
        ...failedView,
        jobs: [{ status: "failed", error: "Deadline exceeded" }],
      },
      false,
    ),
    "Processing stopped: the job deadline expired. Check worker availability before retrying. This does not mean your files are invalid.",
  );
  assert.equal(
    intakeStatusText(
      {
        ...failedView,
        jobs: [{ status: "failed", error: "scanner_limit_exceeded" }],
      },
      false,
    ),
    "Processing stopped: the safety scanner reached a document complexity limit and could not complete its check. This is not a malware detection.",
  );
  assert.equal(
    intakeStatusText(
      { ...failedView, jobs: [{ status: "failed", error: "malware" }] },
      false,
    ),
    "Processing stopped: the safety scanner flagged a potential threat. The upload was rejected. Review the scanner finding before uploading again.",
  );
  assert.equal(
    intakeStatusText(
      { ...failedView, jobs: [{ status: "failed", error: "encrypted_entry" }] },
      false,
    ),
    "Processing stopped: the ZIP is password-protected. Start a new project with the corrected files.",
  );
});

test("metadataText formats audience, target duration, and lab inclusion", () => {
  assert.equal(metadataText({}), "");
  assert.equal(
    metadataText({
      video: {
        audience: "specialist",
        target_duration_s: 120,
        include_lab: true,
      },
    }),
    "Audience: specialist. Target: 2 minutes. Lab: included.",
  );
  assert.equal(
    metadataText({
      video: {
        audience: "general",
        target_duration_s: 90,
        include_lab: false,
      },
    }),
    "Audience: general. Target: 1 min 30 sec. Lab: excluded.",
  );
});

test("getRoleOptions formats roles for PDF, text, and other kinds", () => {
  const pdfFile: IntakeFile = {
    source_id: "1",
    path: "paper.pdf",
    kind: "pdf",
    sha256: "abc",
    profile_id: "prof",
    role: "manuscript",
    columns: {},
  };
  assert.deepEqual(getRoleOptions(pdfFile), [
    ["manuscript", "Manuscript"],
    ["supporting_text", "Supporting document"],
  ]);

  const textFile: IntakeFile = {
    source_id: "2",
    path: "notes.txt",
    kind: "text",
    sha256: "abc",
    profile_id: "prof",
    role: "instructions",
    columns: {},
  };
  assert.deepEqual(getRoleOptions(textFile), [
    ["instructions", "Instructions"],
    ["background_references", "Background references"],
    ["supporting_text", "Supporting text"],
  ]);

  const otherFile: IntakeFile = {
    source_id: "3",
    path: "data.csv",
    kind: "table",
    sha256: "abc",
    profile_id: "prof",
    role: "dataset_primary",
    columns: {},
  };
  assert.deepEqual(getRoleOptions(otherFile), [
    ["dataset_primary", "Dataset primary"],
  ]);
});

test("shouldPollIntake determines 4-second poll conditions", () => {
  assert.equal(shouldPollIntake(null), false);

  // Polls when ingesting or parsing
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "ingesting",
      report: {},
    }),
    true,
  );
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "parsing",
      report: {},
    }),
    true,
  );

  // Keep observing a frozen intake after a failure so a host retry can recover it.
  const failedPlanning: IntakeView = {
    revision: 1,
    status: "frozen",
    report: {},
    planning_request: {
      status: "not_started",
      message: "Earlier planning failed.",
    },
  };
  assert.equal(shouldPollIntake(failedPlanning), true);
  assert.equal(
    shouldPollIntake({
      ...failedPlanning,
      planning_request: {
        status: "succeeded",
        message: "Draft plan ready for review.",
      },
    }),
    false,
  );

  // Polls when frozen and planning running or queued
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "frozen",
      report: {},
      planning_request: { status: "queued" },
    }),
    true,
  );
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "frozen",
      report: {},
      planning_request: { status: "running" },
    }),
    true,
  );
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "frozen",
      report: {},
      planning_request: { status: "completed" },
    }),
    false,
  );

  // Polls when files have no role and no role_suggestion
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "needs_input",
      report: {
        files: [
          {
            source_id: "1",
            path: "test.csv",
            sha256: "a",
            profile_id: "p",
            role: "",
            columns: {},
          },
        ],
      },
    }),
    true,
  );

  // Does not poll if job failed
  assert.equal(
    shouldPollIntake({
      revision: 1,
      status: "ingesting",
      report: {},
      jobs: [{ status: "failed" }],
    }),
    false,
  );
});

test("isValidProjectId validates UUID pattern", () => {
  assert.equal(isValidProjectId("12345678-1234-1234-1234-123456789abc"), true);
  assert.equal(isValidProjectId("not-a-uuid"), false);
  assert.equal(isValidProjectId(null), false);
  assert.equal(isValidProjectId(undefined), false);
  assert.equal(isValidProjectId(""), false);
});

test("manuscript reading drives polling and the Manuscript header", () => {
  const view: IntakeView = {
    revision: 1,
    status: "needs_input",
    report: {
      files: [
        { source_id: "a", path: "paper.pdf", kind: "pdf", role: "manuscript" },
      ],
    },
  } as IntakeView;
  assert.equal(hasManuscript(view), true);
  // Waiting for the reader, then reading: keep polling.
  assert.equal(shouldPollIntake(view), true);
  const running = {
    ...view,
    paper_reading: { status: "running", completed: 3, total: 13 },
  } as IntakeView;
  assert.equal(shouldPollIntake(running), true);
  assert.equal(
    manuscriptStatusText(running.paper_reading),
    "Reading your paper… part 3 of 13",
  );
  const done = {
    ...view,
    paper_reading: { status: "succeeded", completed: 13, total: 13 },
  } as IntakeView;
  assert.equal(shouldPollIntake(done), false);
  assert.equal(
    manuscriptStatusText(done.paper_reading),
    "Detailed text from your paper",
  );
  assert.equal(manuscriptStatusText(null), "Waiting to read your paper…");
  assert.equal(
    hasManuscript({ ...view, report: { files: [] } } as IntakeView),
    false,
  );
});

test("selected durations retain minute labels", () => {
  assert.equal(durationText(300), "5 minutes");
  assert.equal(durationText(180), "3 minutes");
  assert.equal(durationText(60), "1 minute");
  assert.equal(durationText(135), "2 min 15 sec");
});
