import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import type { LabSpec } from "../../../packages/spec-types/src/generated.ts";
import {
  clamp,
  evidenceBanner,
  filterResults,
  filterRows,
  initialPreset,
  observedValue,
  observedValues,
} from "../../../packages/lab-runtime/src/explorer.ts";
import type { Results } from "../../../packages/lab-runtime/src/explorer.ts";
import {
  MAX_MESSAGE_BYTES,
  messageProblem,
  validLab,
  validLabMessage,
  validLoad,
  validResults,
} from "../../../packages/lab-runtime/src/protocol.ts";
import type { LoadMessage } from "../../../packages/lab-runtime/src/protocol.ts";
import {
  generatedFrameProblem,
  generatedPreset,
  outputMismatch,
  usesGeneratedFrame,
} from "../lab/generated-frame.ts";
const lab: LabSpec = {
  assumptions: ["Staging fixture"],
  mode: "data_explorer",
  template: "csv_explorer@1",
  evidence_label: "model_output",
  model_version: null,
  seed: 42,
  reference_cases: [],
  params: [
    {
      id: "time",
      label: "Time",
      unit: "s",
      source: null,
      assumed: true,
      min: 0,
      max: 2,
      default: 2,
    },
  ],
  charts: [
    {
      id: "chart",
      title: "Observations",
      dataset_id: "data",
      x: "time",
      y: ["value"],
    },
  ],
  chapters: [
    {
      id: "chapter",
      title: "Inspect",
      viewer_goal: "Inspect observations",
      chart: "chart",
      preset: { time: 1 },
      visible_controls: ["time"],
      takeaway: "No extrapolation",
      evidence_label: "model_output",
      sources: [],
    },
  ],
};
const results: Results = {
  data: {
    label: "model_output",
    units: { time: "s", value: "1" },
    columns: { time: [0, 1, 2], value: [2, 4, 9] },
  },
};
const load = (): LoadMessage =>
  structuredClone({
    type: "menumotion.lab.load",
    version: 1,
    lab,
    chapter: "chapter",
    results,
  });

test("message guards reject wrong origins and exact source windows on both sides", () => {
  for (const [data, validate] of [
    [load(), validLoad],
    [{ type: "menumotion.lab.ready", version: 1 }, validLabMessage],
  ] as const) {
    const source = {};
    const event = { origin: "http://127.0.0.1:8001", source, data };
    assert.equal(messageProblem(event, event.origin, source, validate), null);
    assert.equal(
      messageProblem(
        { ...event, origin: "http://localhost:8001" },
        event.origin,
        source,
        validate,
      ),
      "origin",
    );
    assert.equal(
      messageProblem({ ...event, source: {} }, event.origin, source, validate),
      "source",
    );
    assert.equal(
      messageProblem({ ...event, source: null }, event.origin, null, validate),
      "source",
    );
    assert.equal(
      messageProblem(
        { ...event, data: { ...data, version: 2 } },
        event.origin,
        source,
        validate,
      ),
      "schema",
    );
  }
});
test("protocol validates exact message types, keys, versions and reply fields", () => {
  assert.equal(validLoad(load()), true);
  for (const bad of [
    null,
    [],
    {},
    { ...load(), type: "load" },
    { ...load(), version: "1" },
    { ...load(), extra: true },
    { ...load(), chapter: "unknown" },
  ])
    assert.equal(validLoad(bad), false);
  for (const good of [
    { type: "menumotion.lab.ready", version: 1 },
    { type: "menumotion.lab.state", version: 1, chapter: null, preset: {} },
    {
      type: "menumotion.lab.error",
      version: 1,
      code: "failed",
      message: "Unavailable",
    },
  ])
    assert.equal(validLabMessage(good), true);
  for (const bad of [
    { type: "menumotion.lab.ready", version: 1, extra: true },
    {
      type: "menumotion.lab.state",
      version: 1,
      chapter: "chapter",
      preset: { time: NaN },
    },
    { type: "menumotion.lab.error", version: 1, code: "error", message: 4 },
  ])
    assert.equal(validLabMessage(bad), false);
});
test("LabSpec validates nested structures, references, bounds and finite defaults", () => {
  for (const change of [
    { params: [{ ...lab.params[0], default: 3 }] },
    { params: [{ ...lab.params[0], min: NaN }] },
    { chapters: [{ ...lab.chapters[0], preset: { time: 3 } }] },
    { chapters: [{ ...lab.chapters[0], chart: "absent" }] },
    { chapters: [{ ...lab.chapters[0], visible_controls: ["absent"] }] },
    { charts: [{ ...lab.charts[0], y: [] }] },
    { mode: ["data_explorer"] },
    { evidence_label: ["model_output"] },
    { seed: -1 },
    { template: "bad" },
    { chapters: [{ ...lab.chapters[0], id: "" }] },
    {
      chapters: [
        { ...lab.chapters[0], sources: [{ evidence_id: "a", anchor: null }] },
      ],
    },
    { params: [...lab.params, ...lab.params] },
  ])
    assert.equal(validLab({ ...lab, ...change }), false);
  const firstChapter = lab.chapters[0]!;
  const labWithRowFilter: LabSpec = {
    ...lab,
    chapters: [
      {
        id: firstChapter.id,
        title: firstChapter.title,
        viewer_goal: firstChapter.viewer_goal,
        chart: firstChapter.chart,
        preset: firstChapter.preset,
        visible_controls: firstChapter.visible_controls,
        takeaway: firstChapter.takeaway,
        evidence_label: firstChapter.evidence_label,
        sources: [
          {
            evidence_id: "ev-1",
            anchor: {
              kind: "dataset",
              dataset_hash: "sha256:" + "a".repeat(64),
              columns: ["time", "value"],
              row_filter: { column: "source", values: ["measured"] },
            },
          },
        ],
      },
    ],
  };
  assert.equal(validLab(labWithRowFilter), true);
  assert.equal(validLoad({ ...load(), lab: labWithRowFilter }), true);
  const badRowFilter = structuredClone(labWithRowFilter);
  (
    badRowFilter.chapters[0]!.sources[0]!.anchor as {
      row_filter: { values: string[] };
    }
  ).row_filter.values = [];
  assert.equal(validLab(badRowFilter), false);
  const fixture = JSON.parse(
    readFileSync(
      new URL(
        "../../../packages/spec-types/fixtures/project-v1.json",
        import.meta.url,
      ),
      "utf8",
    ),
  ) as { lab: LabSpec };
  assert.equal(
    validLab(fixture.lab),
    true,
    "accept the shared production contract fixture",
  );
});
test("results reject NaN, infinity, mixed columns, mismatched rows and oversized payloads", () => {
  for (const column of [[NaN], [Infinity], [1, "two"], Array(50001).fill(1)]) {
    assert.equal(
      validResults({
        data: {
          label: "model_output",
          units: { x: "1" },
          columns: { x: column },
        },
      }),
      false,
    );
  }
  const bad = load();
  bad.results.data!.columns.value = [1];
  assert.equal(validLoad(bad), false);
  const many = Object.fromEntries(
    Array.from({ length: 65 }, (_, i) => [String(i), [1]]),
  );
  assert.equal(
    validResults({
      data: {
        label: "recorded_data",
        columns: many,
        units: Object.fromEntries(Object.keys(many).map((key) => [key, "1"])),
      },
    }),
    false,
  );
  assert.equal(
    validLoad({
      ...load(),
      lab: { ...lab, assumptions: ["x".repeat(MAX_MESSAGE_BYTES)] },
    }),
    false,
  );
  // Every individual cell is legal, but the combined message exceeds 32 MiB.
  const huge = {
    data: {
      label: "recorded_data",
      units: { x: "1" },
      columns: { x: Array(2200).fill("x".repeat(16384)) },
    },
  };
  assert.equal(validLoad({ ...load(), results: huge }), false);
  const sparse = load();
  sparse.results.data!.columns.time = Array(50000);
  assert.equal(validLoad(sparse), false);
  assert.equal(
    validResults({ data: { ...results.data!, label: ["model_output"] } }),
    false,
  );
  const cyclic: Record<string, unknown> = {};
  cyclic.self = cyclic;
  assert.equal(validLoad({ ...load(), results: cyclic }), false);
});
test("bounds clamp controls and reject out-of-range or unknown chapter presets", () => {
  const param = lab.params[0]!;
  assert.equal(clamp(-10, param), 0);
  assert.equal(clamp(100, param), 2);
  assert.throws(() => clamp(NaN, param));
  assert.deepEqual(initialPreset(lab, "chapter", results), { time: 1 });
  assert.deepEqual(initialPreset(lab, null, results), { time: 2 });
  assert.throws(() =>
    initialPreset(
      { ...lab, chapters: [{ ...lab.chapters[0]!, preset: { time: -1 } }] },
      "chapter",
      results,
    ),
  );
  assert.throws(() => initialPreset(lab, "absent", results));
  assert.deepEqual(observedValues(param, results), [0, 1, 2]);
  assert.equal(observedValue(0.8, param, results), 1);
  assert.equal(observedValue(50, param, results), 2);
  assert.throws(() => observedValue(1, { ...param, id: "missing" }, results));
});
test("banner is fixed by result evidence; spec text, labels and styling cannot remove it", () => {
  const banner = evidenceBanner(results);
  assert.match(banner, /Model output · computed, not measured/);
  for (const field of [
    "banner",
    "evidence_banner",
    "style",
    "css",
    "hidden",
    "evidence_label",
  ]) {
    const attempt = {
      ...lab,
      [field]: field === "evidence_label" ? "recorded_data" : "display:none",
    };
    assert.equal(evidenceBanner({ ...load(), lab: attempt }.results), banner);
    if (field !== "evidence_label")
      assert.equal(validLoad({ ...load(), lab: attempt }), false);
  }
  assert.equal(
    evidenceBanner({ data: { ...results.data!, label: "recorded_data" } }),
    "Recorded data",
  );
  assert.match(
    evidenceBanner({
      ...results,
      recorded: { ...results.data!, label: "recorded_data" },
    }),
    /Recorded data/,
  );
  assert.equal(evidenceBanner({}), "No evidence loaded");
});
test("filters return only original rows, combine thresholds, and preserve input", () => {
  const before = structuredClone(results);
  assert.deepEqual(filterRows(results.data!, { time: 1 }), [0, 1]);
  assert.deepEqual(filterRows(results.data!, { time: 2, value: 3 }), [0]);
  assert.deepEqual(filterRows(results.data!, { time: -1 }), []);
  // A filter for a column this dataset lacks belongs to another dataset: no effect here.
  assert.deepEqual(filterRows(results.data!, { missing: 1 }), [0, 1, 2]);
  assert.deepEqual(filterResults(results, { time: 1 }), { data: [0, 1] });
  assert.deepEqual(results, before);
  const big = {
    label: "model_output" as const,
    units: { time: "s" },
    columns: { time: Array.from({ length: 13824 }, (_, i) => i) },
  };
  const rows = filterRows(big, { time: 6000 });
  assert.equal(rows.length, 6001);
  assert.equal(rows.at(-1), 6000);
});

test("host transfers decoded canonical rows with evidence labels and rejects checksum/source mismatches", async (context) => {
  const { createHash } = await import("node:crypto");
  const { readResult } = await import(
    "../../../packages/lab-runtime/src/index.ts"
  );
  const { loadLabResults } = await import("../workspace/lab-results.ts");
  const bytes = readFileSync(
    new URL(
      "../../../packages/lab-runtime/tests/fixtures/recorded.npz",
      import.meta.url,
    ),
  );
  const metadata = readResult(bytes).metadata;
  const hash = "sha256:" + createHash("sha256").update(bytes).digest("hex");
  const evidence = {
    items: [
      {
        kind: "dataset" as const,
        id: "data",
        description: "Staging fixture",
        evidence_label: "recorded_data" as const,
        source: {
          dataset_hash: metadata.dataset_hash,
          columns: ["time", "label"] as [string, ...string[]],
        },
        units: { time: "s", label: "1" },
      },
    ],
  };
  const requests: string[] = [];
  let checksum = hash;
  context.mock.method(globalThis, "fetch", async (url: string) => {
    requests.push(url);
    return url.endsWith("/results")
      ? Response.json({
          results: { data: { name: "result-fixture.npz", sha256: checksum } },
        })
      : new Response(new Uint8Array(bytes));
  });
  const signal = new AbortController().signal;
  const transferred = await loadLabResults(
    "/v1/projects/project",
    lab,
    evidence,
    signal,
  );
  assert.deepEqual(transferred.data!.columns.time, [0, 0.5, 1]);
  assert.deepEqual(transferred.data!.columns.label, ["α", "🧪", ""]);
  assert.equal(
    transferred.data!.label,
    "recorded_data",
    "label comes from dataset evidence, independently of the model_output lab spec",
  );
  assert.equal(transferred.data!.units.time, "s");
  assert.deepEqual(requests, [
    "/v1/projects/project/results",
    `/v1/projects/project/results/${encodeURIComponent(hash)}`,
  ]);
  checksum = "sha256:" + "0".repeat(64);
  await assert.rejects(
    loadLabResults("/v1/projects/project", lab, evidence, signal),
    /checksum differs/,
  );
  checksum = hash;
  const wrongSource = structuredClone(evidence);
  wrongSource.items[0]!.source.dataset_hash = "sha256:" + "0".repeat(64);
  await assert.rejects(
    loadLabResults("/v1/projects/project", lab, wrongSource, signal),
    /source differs/,
  );
});

test("filters span datasets and unmatched controls never break the lab", () => {
  const multi: Results = {
    ...results,
    other: {
      label: "model_output",
      units: { delay: "1", gain: "1" },
      columns: { delay: [0, 0.5, 3], gain: [0.9, 0.1, 0.0] },
    },
  };
  const params = [
    ...lab.params,
    {
      ...lab.params[0]!,
      id: "delay",
      label: "Delay",
      unit: "1",
      max: 3,
      default: 3,
    },
    { ...lab.params[0]!, id: "not_a_column", label: "Missing", unit: "1" },
  ];
  const spec: LabSpec = { ...lab, params };
  // No chapter selected: every filter applies; the unmatched one is left out.
  const preset = initialPreset(spec, null, multi);
  // The unmatched control is left out instead of throwing.
  assert.deepEqual(Object.keys(preset).sort(), ["delay", "time"]);
  // Each filter applies only where its column exists, so both charts keep rows.
  const rows = filterResults(multi, { time: 1, delay: 0.5 });
  assert.deepEqual(rows.data, [0, 1]);
  assert.deepEqual(rows.other, [0, 1]);
});

test("a chapter applies only its own filters, so shared column names cannot leak", () => {
  const multi: Results = {
    data: {
      label: "model_output",
      units: { time: "s", value: "1", id: "1" },
      columns: { time: [0, 1, 2], value: [2, 4, 9], id: [10, 20, 30] },
    },
  };
  const idParam = {
    ...lab.params[0]!,
    id: "id",
    label: "Id",
    unit: "1",
    min: 0,
    max: 30,
    default: 0,
  };
  const spec: LabSpec = { ...lab, params: [...lab.params, idParam] };
  // "id" belongs to another chapter; the selected chapter only shows "time".
  assert.deepEqual(Object.keys(initialPreset(spec, "chapter", multi)), [
    "time",
  ]);
  // With no chapter selected, every filter applies.
  assert.deepEqual(Object.keys(initialPreset(spec, null, multi)).sort(), [
    "id",
    "time",
  ]);
});

test("generated labs route to the sandbox frame and only its pinned window may reply", () => {
  const generated: LabSpec = {
    ...lab,
    mode: "generated_module",
    template: "generated_lab@1",
    model_version: "generated-lab-v1",
    evidence_label: "model_output",
    charts: [],
    chapters: [{ ...lab.chapters[0]!, chart: null }],
    reference_cases: [
      {
        expected: 2,
        metric: "y",
        params: { time: 1 },
        source: "lab_expression v1",
        tolerance: 1e-9,
      },
    ],
    module: {
      code: "export default function createLab(api){}",
      code_hash: "sha256:" + "a".repeat(64),
      controls: { time: { widget: "slider" } },
      outputs: [
        {
          id: "y",
          label: "Value",
          unit: "1",
          expression: "2 * time",
          equation_id: "eq-1",
        },
      ],
      attempts: 1,
      qa_notes: [],
    },
  };
  const generatedLoad: LoadMessage = {
    type: "menumotion.lab.load",
    version: 1,
    lab: generated,
    chapter: "chapter",
    results,
  };
  assert.equal(validLoad(generatedLoad), true);
  assert.equal(usesGeneratedFrame("generated_module"), true);
  for (const mode of [
    "data_explorer",
    "reviewed_simulation",
    "declarative_simulation",
    "precomputed_sweep",
  ] as const)
    assert.equal(usesGeneratedFrame(mode), false);
  assert.deepEqual(generatedPreset(generatedLoad), { time: 1 });

  const frame = {};
  const ready = {
    type: "menumotion.genlab.ready",
    version: 1,
    controls: [],
  } as const;
  assert.equal(
    generatedFrameProblem(
      { origin: "null", source: frame, data: ready },
      frame,
    ),
    null,
  );
  // An opaque sandbox never posts with the lab origin; that would mean a same-origin frame.
  assert.equal(
    generatedFrameProblem(
      { origin: "http://127.0.0.1:8001", source: frame, data: ready },
      frame,
    ),
    "origin",
  );
  assert.equal(
    generatedFrameProblem({ origin: "null", source: {}, data: ready }, frame),
    "source",
  );
  assert.equal(
    generatedFrameProblem(
      { origin: "http://evil.example", source: frame, data: ready },
      frame,
    ),
    "origin",
  );
  assert.equal(
    generatedFrameProblem(
      { origin: "null", source: frame, data: { ...ready, version: 2 } },
      frame,
    ),
    "schema",
  );
  const state = {
    type: "menumotion.genlab.state",
    version: 1,
    values: { time: 1 },
    outputs: { y: 2 },
    module_outputs: { y: 2 },
  } as const;
  assert.equal(
    generatedFrameProblem(
      { origin: "null", source: frame, data: state },
      frame,
    ),
    null,
  );
  assert.deepEqual(outputMismatch(state.outputs, state.module_outputs), []);
  assert.deepEqual(outputMismatch({ y: 2 }, { y: 2.000000001 }), []);
  assert.deepEqual(outputMismatch({ y: 2 }, { y: 2.1 }), ["y"]);
});
