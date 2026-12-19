import assert from "node:assert/strict";
import test from "node:test";
import {
  coverageRows,
  hasReview,
  reviewCounts,
  STATUS_TEXT,
  type SourceReview,
} from "../workspace/source-review.ts";

const sceneTitles = { s1: "Opening scene", s2: "Reaction scene" };

function mixedReview(): SourceReview {
  return {
    coverage: {
      version: "1",
      entries: [
        {
          element: "gravity",
          label: "Gravity",
          status: "covered",
          evidence_ids: [],
          scene_ids: ["s1"],
          reason: "",
          assessed: true,
        },
        {
          element: "catalyst",
          label: "Catalyst",
          status: "missing_in_source",
          evidence_ids: [],
          scene_ids: ["s2", "s3"],
          reason: "The paper never names a catalyst.",
          assessed: true,
        },
        {
          element: "control",
          label: "Control",
          status: "not_applicable",
          evidence_ids: [],
          scene_ids: [],
          reason: "No control was reported.",
          assessed: true,
        },
        {
          element: "appendix",
          label: "Appendix",
          status: "omitted",
          evidence_ids: [],
          scene_ids: [],
          reason: "",
          assessed: false,
        },
      ],
      issues: [
        {
          code: "coverage_warning",
          severity: "warning",
          message: "Catalyst needs a closer look.",
          field_path: "coverage/catalyst",
        },
        {
          code: "coverage_info",
          severity: "info",
          message: "Gravity is covered.",
          field_path: "coverage/gravity",
        },
      ],
    },
    tables: [
      {
        table_id: "t1",
        page: 2,
        verified: true,
        columns: ["Time", "Yield"],
        units: ["s", "%"],
        rows: 12,
        issues: [],
      },
      {
        table_id: "t2",
        page: 4,
        verified: false,
        columns: ["Time", "Yield"],
        units: ["s", null],
        rows: 8,
        issues: [
          {
            code: "unit_missing",
            severity: "error",
            message: "Yield units are missing.",
          },
        ],
      },
    ],
    source_checks: [
      {
        code: "note",
        severity: "info",
        message: "Source read.",
      },
      {
        code: "check_warning",
        severity: "warning",
        message: "Sample size is unclear.",
      },
      {
        code: "check_error",
        severity: "error",
        message: "Figure 2 is not cited.",
      },
    ],
  };
}

test("coverageRows preserves order and uses plain status text", () => {
  const rows = coverageRows(mixedReview(), sceneTitles);
  assert.deepEqual(
    rows.map((row) => row.element),
    ["gravity", "catalyst", "control", "appendix"],
  );
  assert.deepEqual(
    rows.map((row) => row.statusText),
    [
      STATUS_TEXT.covered,
      STATUS_TEXT.missing_in_source,
      STATUS_TEXT.not_applicable,
      STATUS_TEXT.omitted,
    ],
  );
  assert.deepEqual(
    rows.map((row) => row.note),
    ["", "The paper never names a catalyst.", "No control was reported.", ""],
  );
});

test("coverageRows uses scene titles with id fallback", () => {
  const rows = coverageRows(mixedReview(), sceneTitles);
  assert.deepEqual(rows[0]!.scenes, ["Opening scene"]);
  assert.deepEqual(rows[1]!.scenes, ["Reaction scene", "s3"]);
  assert.deepEqual(rows[3]!.scenes, []);
  // Scene IDs stay alongside the titles so the UI can show short "01" chips.
  assert.equal(rows[1]!.sceneIds.length, rows[1]!.scenes.length);
  assert.equal(rows[1]!.sceneIds.at(-1), "s3");
});

test("coverageRows marks attention only for non-info coverage issues", () => {
  const rows = coverageRows(mixedReview(), sceneTitles);
  assert.equal(rows[0]!.attention, false);
  assert.equal(rows[1]!.attention, true);
  assert.equal(rows[2]!.attention, false);
  assert.equal(rows[3]!.attention, false);
});

test("reviewCounts counts coverage, tables and source problems", () => {
  assert.deepEqual(reviewCounts(mixedReview()), {
    covered: 1,
    missing: 1,
    leftOut: 2,
    tablesVerified: 1,
    tablesUnverified: 1,
    sourceProblems: 2,
  });
  assert.deepEqual(reviewCounts(null), {
    covered: 0,
    missing: 0,
    leftOut: 0,
    tablesVerified: 0,
    tablesUnverified: 0,
    sourceProblems: 0,
  });
});

test("hasReview is false for missing or empty reviews", () => {
  assert.equal(hasReview(null), false);
  assert.equal(hasReview(undefined), false);
  assert.equal(hasReview({}), false);
  assert.equal(
    hasReview({
      coverage: { version: "1", entries: [], issues: [] },
      tables: [],
      source_checks: [],
    }),
    false,
  );
  assert.equal(hasReview(mixedReview()), true);
});
