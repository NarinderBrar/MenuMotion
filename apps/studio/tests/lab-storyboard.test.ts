import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { LabSpec } from "../../../packages/spec-types/src/generated.ts";
import {
  addChapter,
  availableCharts,
  boundsLocked,
  labGenerationSummary,
  availableParams,
  convertChapter,
  deleteChapter,
  reorderChapters,
  selectChapterChart,
  setAssumptions,
  setBounds,
  unsupportedChapter,
  updateChapter,
} from "../workspace/lab-storyboard.ts";
import type { Evidence } from "../workspace/lab-storyboard.ts";

const hash = `sha256:${"0".repeat(64)}`;
export const evidence: Evidence = {
  items: [
    {
      id: "rows",
      kind: "dataset",
      description: "Generated fixture rows",
      evidence_label: "model_output",
      source: { kind: "dataset", dataset_hash: hash, columns: ["x", "y"] },
      units: { x: "s", y: "1" },
    },
  ],
  unresolved: [],
};
export const lab: LabSpec = {
  mode: "data_explorer",
  template: "csv_explorer@1",
  evidence_label: "model_output",
  model_version: null,
  seed: 1,
  params: [
    {
      id: "x",
      label: "Time",
      unit: "s",
      min: 0,
      default: 5,
      max: 10,
      source: "rows",
    },
    {
      id: "invented_force",
      label: "Fake force",
      unit: "1",
      min: 0,
      default: 1,
      max: 2,
      source: null,
      assumed: true,
    },
  ],
  charts: [
    {
      id: "chart",
      dataset_id: "rows",
      title: "Observed rows",
      x: "x",
      y: ["y"],
    },
  ],
  assumptions: ["Generated data"],
  reference_cases: [],
  chapters: [
    {
      id: "unsupported",
      title: "Unsupported request",
      viewer_goal: "Simulate an unavailable mechanism",
      takeaway: "Requested result",
      evidence_label: "illustration",
      chart: null,
      preset: {},
      visible_controls: [],
      sources: [],
      unresolved: [
        {
          code: "unsupported_chapter",
          severity: "error",
          message:
            "No template can simulate this mechanism. Nearest available alternative: a data explorer chart.",
          field_path: "lab/chapters/0/chart",
        },
      ],
    },
  ],
};

test("T12 expectation: unsupported with reason, data-explorer alternative, zero fake controls", () => {
  const variant = JSON.parse(
    readFileSync(
      new URL(
        "../../../evals/variants/janus-feedback/T12.json",
        import.meta.url,
      ),
      "utf8",
    ),
  );
  assert.equal(variant.expected.outcome, "unsupported_with_alternative");
  assert.equal(variant.expected.fake_controls_allowed, false);
  assert.equal(variant.expected.alternative, "data_explorer");
  const unsupported = unsupportedChapter(lab, lab.chapters[0]!, evidence)!;
  assert.match(unsupported.reason, /No template/);
  assert.match(unsupported.alternative, /data explorer/);
  assert.deepEqual(availableParams(lab, null, evidence), []);
  assert.deepEqual(
    availableParams(lab, "chart", evidence).map((param) => param.id),
    ["x"],
  );
  const converted = convertChapter(lab, "unsupported", "chart", evidence);
  const chapter = converted.chapters[0]!;
  assert.equal(unsupportedChapter(converted, chapter, evidence), null);
  assert.deepEqual(chapter.visible_controls, []);
  assert.deepEqual(chapter.preset, {});
  assert.deepEqual(chapter.unresolved, []);
  assert.equal(chapter.evidence_label, "model_output");
  assert.equal(chapter.sources[0]!.evidence_id, "rows");
  assert.match(chapter.viewer_goal, /supplied dataset rows/);
  assert.match(chapter.takeaway, /does not simulate/);
  assert.equal(
    lab.chapters[0]!.chart,
    null,
    "conversion must not mutate input",
  );
});

test("only existing charts bound to valid dataset columns can be selected", () => {
  assert.throws(
    () => convertChapter(lab, "unsupported", "fiction", evidence),
    /existing/,
  );
  const invalid = {
    ...lab,
    charts: [
      ...lab.charts,
      { ...lab.charts[0]!, id: "bad", x: "imaginary" },
      { ...lab.charts[0]!, id: "absent", dataset_id: "missing" },
    ],
  };
  assert.deepEqual(
    availableCharts(invalid, evidence).map((chart) => chart.id),
    ["chart"],
  );
  assert.throws(() => convertChapter(invalid, "unsupported", "bad", evidence));
  assert.deepEqual(
    availableCharts(
      { ...lab, mode: "reviewed_simulation", template: "feedback_delay_lab@1" },
      evidence,
    ),
    [],
  );
  assert.throws(() =>
    convertChapter({ ...lab, charts: [] }, "unsupported", "chart", evidence),
  );
});

test("chapter edits reject unknown or irrelevant controls, charts and preset keys", () => {
  const supported = convertChapter(lab, "unsupported", "chart", evidence);
  for (const visible_controls of [["fake"], ["invented_force"]])
    assert.throws(
      () =>
        updateChapter(supported, "unsupported", { visible_controls }, evidence),
      /Control/,
    );
  assert.throws(
    () =>
      updateChapter(supported, "unsupported", { chart: "fiction" }, evidence),
    /Chart/,
  );
  for (const preset of [
    { x: 11 },
    { x: NaN },
    { x: Infinity },
    { fake: 1 },
    { invented_force: 1 },
  ])
    assert.throws(
      () => updateChapter(supported, "unsupported", { preset }, evidence),
      /Preset/,
    );
  for (const x of [0, 5, 10]) {
    const next = updateChapter(
      supported,
      "unsupported",
      { preset: { x }, visible_controls: ["x"] },
      evidence,
    );
    assert.equal(next.chapters[0]!.preset.x, x);
  }
});

test("bounds are finite, strict, and contain every existing chapter preset", () => {
  const supported = updateChapter(
    convertChapter(lab, "unsupported", "chart", evidence),
    "unsupported",
    { preset: { x: 8 } },
    evidence,
  );
  for (const bounds of [
    { min: 5, default: 5, max: 10 },
    { min: 0, default: 10, max: 10 },
    { min: 10, default: 5, max: 0 },
    { min: 0, default: Infinity, max: 10 },
    { min: NaN, default: 5, max: 10 },
  ])
    assert.throws(
      () => setBounds(supported, "x", bounds),
      /min < default < max/,
    );
  assert.throws(
    () => setBounds(supported, "x", { min: 0, default: 5, max: 7 }),
    /preset/,
  );
  assert.throws(
    () => setBounds(supported, "fake", { min: 0, default: 5, max: 10 }),
    /unavailable/,
  );
  const next = setBounds(supported, "x", { min: -1, default: 4, max: 8 });
  assert.equal(next.params[0]!.default, 4);
  assert.equal(supported.params[0]!.default, 5);
});

test("chapter ids stay unique; reorder keeps content; zero chapters are valid", () => {
  const first = addChapter(lab, evidence, "chapter-1");
  const second = addChapter(first.lab, evidence, "chapter-2");
  assert.notEqual(first.id, second.id);
  assert.throws(() => addChapter(first.lab, evidence, first.id), /unique/);
  assert.equal(second.lab.chapters[1]!.evidence_label, "model_output");
  const reordered = reorderChapters(second.lab, 2, 0);
  assert.equal(reordered.chapters[0], second.lab.chapters[2]);
  assert.equal(second.lab.chapters[0]!.id, "unsupported");
  for (const [from, to] of [
    [-1, 0],
    [0, 3],
    [0.5, 1],
    [0, NaN],
  ])
    assert.throws(() => reorderChapters(second.lab, from!, to!));
  const empty = second.lab.chapters.reduce(
    (current, chapter) => deleteChapter(current, chapter.id),
    second.lab,
  );
  assert.deepEqual(empty.chapters, []);
  assert.equal(addChapter(empty, evidence, "chapter-3").lab.chapters.length, 1);
  const noChart = addChapter({ ...empty, charts: [] }, evidence, "chapter-4")
    .lab.chapters[0]!;
  assert.equal(noChart.chart, null);
  assert.equal(noChart.evidence_label, "illustration");
  assert.ok(noChart.unresolved?.length);
});

test("conversion discards unsupported presets/controls and preserves unrelated issues", () => {
  const original = structuredClone(lab);
  original.chapters[0]!.preset = { fake: 1 };
  original.chapters[0]!.visible_controls = ["fake"];
  original.chapters[0]!.unresolved!.push({
    code: "numeric_conflict",
    severity: "critical",
    message: "Review numbers",
    field_path: "lab/chapters/0",
  });
  const next = convertChapter(original, "unsupported", "chart", evidence)
    .chapters[0]!;
  assert.deepEqual(next.preset, {});
  assert.deepEqual(next.visible_controls, []);
  assert.deepEqual(
    next.unresolved!.map((issue) => issue.code),
    ["numeric_conflict"],
  );
});

test("sources retain bound anchors; evidence labels cannot be authored", () => {
  const supported = convertChapter(lab, "unsupported", "chart", evidence);
  assert.throws(
    () =>
      updateChapter(
        supported,
        "unsupported",
        {
          sources: [
            { evidence_id: "fiction", anchor: evidence.items[0]!.source },
          ],
        },
        evidence,
      ),
    /Sources/,
  );
  assert.throws(
    () =>
      updateChapter(
        supported,
        "unsupported",
        {
          sources: [
            {
              evidence_id: "rows",
              anchor: {
                kind: "dataset",
                dataset_hash: hash,
                columns: ["fake"],
              },
            },
          ],
        },
        evidence,
      ),
    /Sources/,
  );
  const next = updateChapter(
    supported,
    "unsupported",
    { title: "Changed", sources: [] },
    evidence,
  );
  assert.equal(next.chapters[0]!.evidence_label, "model_output");
  assert.throws(
    () => updateChapter(supported, "unsupported", { title: " " }, evidence),
    /empty/,
  );
  assert.throws(
    () => updateChapter(supported, "absent", { title: "Changed" }, evidence),
    /unavailable/,
  );
});

test("assumptions are editable without empty contract strings", () => {
  assert.deepEqual(setAssumptions(lab, []).assumptions, []);
  assert.deepEqual(setAssumptions(lab, ["New assumption"]).assumptions, [
    "New assumption",
  ]);
  assert.throws(() => setAssumptions(lab, [" "]), /empty/);
});

test("changing a supported chart preserves authored prose and keeps only applicable controls", () => {
  const supported = updateChapter(
    convertChapter(lab, "unsupported", "chart", evidence),
    "unsupported",
    {
      viewer_goal: "My goal",
      takeaway: "My conclusion",
      visible_controls: ["x"],
      preset: { x: 5 },
    },
    evidence,
  );
  const otherEvidence: Evidence = {
    ...evidence,
    items: [
      ...evidence.items,
      {
        ...evidence.items[0]!,
        id: "other",
        kind: "dataset",
        description: "Other rows",
        evidence_label: "model_output",
        source: { kind: "dataset", dataset_hash: hash, columns: ["z", "y"] },
        units: { z: "s", y: "1" },
      },
    ],
  };
  const withChart: LabSpec = {
    ...supported,
    charts: [
      ...supported.charts,
      {
        id: "other-chart",
        title: "Other",
        dataset_id: "other",
        x: "z",
        y: ["y"],
      },
    ],
  };
  const next = selectChapterChart(
    withChart,
    "unsupported",
    "other-chart",
    otherEvidence,
  ).chapters[0]!;
  assert.equal(next.viewer_goal, "My goal");
  assert.equal(next.takeaway, "My conclusion");
  assert.deepEqual(next.preset, {});
  assert.deepEqual(next.visible_controls, []);
  assert.ok(next.sources.some((source) => source.evidence_id === "other"));
});

test("the Lab tab explains generated, fallback and skipped-check lab decisions", () => {
  assert.equal(labGenerationSummary(lab), null);
  assert.equal(boundsLocked(lab), false);
  const generated: LabSpec = {
    ...lab,
    mode: "generated_module",
    template: "generated_lab@1",
    model_version: "generated-lab-v1+abc",
    module: {
      code: "export default function createLab(api) {}",
      code_hash: hash,
      controls: {},
      outputs: [
        {
          id: "y",
          label: "Decay",
          unit: "1",
          expression: "x * 2",
          equation_id: "eq-1",
        },
      ],
      attempts: 2,
      qa_notes: [
        "Headless control check skipped: Chrome or Chromium is not installed",
      ],
    },
    generation: {
      route: "generated",
      attempts: 2,
      history: [
        {
          attempt: 1,
          outcome: "static_rejected",
          seconds: 1.25,
          issues: ["Name is not allowed: fetch"],
        },
        { attempt: 2, outcome: "accepted", seconds: 3, issues: [] },
      ],
    },
  };
  const summary = labGenerationSummary(generated)!;
  assert.equal(summary.heading, "Generated interactive lab");
  assert.deepEqual(summary.lines, [
    "2 generation attempts",
    "Headless control check skipped: Chrome or Chromium is not installed",
  ]);
  assert.deepEqual(summary.outputs, ["Decay (1) = x * 2 · from eq-1"]);
  assert.match(
    summary.history[0]!,
    /static rejected · 1\.3 s · Name is not allowed: fetch/,
  );
  assert.equal(boundsLocked(generated), true);

  const fallback = labGenerationSummary({
    ...lab,
    generation: {
      route: "fallback",
      attempts: 4,
      reason: "Lab canvas is blank",
    },
  })!;
  assert.equal(fallback.heading, "Generated lab fell back to the template");
  assert.deepEqual(fallback.lines, [
    "4 generation attempts",
    "Lab canvas is blank",
  ]);
  const none = labGenerationSummary({
    ...lab,
    generation: {
      route: "fallback",
      attempts: 0,
      reason: "No equation evidence is available for a generated lab",
    },
  })!;
  assert.equal(none.heading, "Generated lab not attempted");
});
