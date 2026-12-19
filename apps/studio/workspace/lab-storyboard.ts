/** Direct lab edits. No transport, model requests, or changes to shared contracts. */
import type {
  ChartSpec,
  DatasetEvidence,
  LabChapterSpec,
  LabSpec,
  Parameter,
  ProjectSpec,
} from "../../../packages/spec-types/src/generated.ts";

export type Evidence = ProjectSpec["evidence"];

export function chartDataset(
  chart: ChartSpec,
  evidence: Evidence,
): DatasetEvidence | undefined {
  return evidence.items.find(
    (item): item is DatasetEvidence =>
      item.kind === "dataset" &&
      item.id === chart.dataset_id &&
      item.source.columns.includes(chart.x) &&
      chart.y.every((column) => item.source.columns.includes(column)),
  );
}

// The shipped runtime builds data explorers. Catalog stubs for simulators do not
// establish a runnable model or a safe mode switch in this editor.
export function isExplorer(lab: LabSpec): boolean {
  return lab.mode === "data_explorer" && lab.template === "csv_explorer@1";
}

export function availableCharts(lab: LabSpec, evidence: Evidence): ChartSpec[] {
  return isExplorer(lab)
    ? lab.charts.filter((chart) => chartDataset(chart, evidence))
    : [];
}

export function availableParams(
  lab: LabSpec,
  chartId: string | null,
  evidence: Evidence,
): Parameter[] {
  const chart = availableCharts(lab, evidence).find(
    (item) => item.id === chartId,
  );
  const dataset = chart && chartDataset(chart, evidence);
  return dataset
    ? lab.params.filter((param) => dataset.source.columns.includes(param.id))
    : [];
}

export function unsupportedChapter(
  lab: LabSpec,
  chapter: LabChapterSpec,
  evidence: Evidence,
): { reason: string; alternative: string } | null {
  if (
    availableCharts(lab, evidence).some((chart) => chart.id === chapter.chart)
  )
    return null;
  const messages = (chapter.unresolved ?? []).map((issue) => issue.message);
  const message = messages.find((text) =>
    text.includes("Nearest available alternative:"),
  );
  const [reason, alternative] = (message ?? messages.join(" ")).split(
    "Nearest available alternative:",
  );
  return {
    reason:
      reason?.trim() || "No available lab template can build this chapter.",
    alternative: alternative?.trim() || "A data explorer on an existing chart.",
  };
}

export function reorderChapters(
  lab: LabSpec,
  from: number,
  to: number,
): LabSpec {
  if (
    !Number.isInteger(from) ||
    !Number.isInteger(to) ||
    from < 0 ||
    to < 0 ||
    from >= lab.chapters.length ||
    to >= lab.chapters.length
  )
    throw new Error("Invalid chapter position.");
  const chapters = [...lab.chapters];
  chapters.splice(to, 0, chapters.splice(from, 1)[0]!);
  return { ...lab, chapters };
}

export function deleteChapter(lab: LabSpec, id: string): LabSpec {
  return {
    ...lab,
    chapters: lab.chapters.filter((chapter) => chapter.id !== id),
  };
}

export function addChapter(
  lab: LabSpec,
  evidence: Evidence,
  id: string,
): { lab: LabSpec; id: string } {
  if (
    !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(id) ||
    lab.chapters.some((chapter) => chapter.id === id)
  )
    throw new Error("New chapter id must be valid and unique.");
  const chapter: LabChapterSpec = {
    id,
    title: "New chapter",
    viewer_goal: "Explore the supplied data.",
    chart: null,
    preset: {},
    visible_controls: [],
    takeaway: "Review the available evidence.",
    evidence_label: "illustration",
    sources: [],
    unresolved: [
      {
        code: "unsupported_chapter",
        severity: "error",
        message:
          "Choose an available chart. Nearest available alternative: a data explorer chart.",
        field_path: `lab/chapters/${lab.chapters.length}/chart`,
      },
    ],
  };
  const next = { ...lab, chapters: [...lab.chapters, chapter] };
  const chart = availableCharts(lab, evidence)[0];
  return {
    lab: chart ? convertChapter(next, id, chart.id, evidence) : next,
    id,
  };
}

/** Explicitly replaces the unsupported request with an observed-data chapter. */
export function convertChapter(
  lab: LabSpec,
  id: string,
  chartId: string,
  evidence: Evidence,
): LabSpec {
  const chart = availableCharts(lab, evidence).find(
    (item) => item.id === chartId,
  );
  if (!chart)
    throw new Error("Choose an existing, buildable data-explorer chart.");
  const dataset = chartDataset(chart, evidence)!;
  return updateChapter(
    lab,
    id,
    {
      chart: chart.id,
      viewer_goal: `Explore ${chart.title} using the supplied dataset rows.`,
      takeaway:
        "This chapter explores supplied data; it does not simulate the unsupported request.",
      visible_controls: [],
      preset: {},
      sources: [{ evidence_id: dataset.id, anchor: dataset.source }],
      unresolved: (
        lab.chapters.find((chapter) => chapter.id === id)?.unresolved ?? []
      ).filter(
        (issue) =>
          ![
            "unsupported_chapter",
            "unsupported_lab",
            "unknown_chart",
            "unsupported_without_reason",
          ].includes(issue.code),
      ),
    },
    evidence,
  );
}

/** Changing a supported chart preserves authored prose and compatible filters. */
export function selectChapterChart(
  lab: LabSpec,
  id: string,
  chartId: string,
  evidence: Evidence,
): LabSpec {
  const chapter = lab.chapters.find((item) => item.id === id);
  if (!chapter) throw new Error("Chapter is unavailable.");
  if (unsupportedChapter(lab, chapter, evidence))
    return convertChapter(lab, id, chartId, evidence);
  const chart = availableCharts(lab, evidence).find(
    (item) => item.id === chartId,
  );
  if (!chart) throw new Error("Chart is unavailable.");
  const dataset = chartDataset(chart, evidence)!;
  const ids = new Set(
    availableParams(lab, chartId, evidence).map((param) => param.id),
  );
  return updateChapter(
    lab,
    id,
    {
      chart: chartId,
      visible_controls: chapter.visible_controls.filter((control) =>
        ids.has(control),
      ),
      preset: Object.fromEntries(
        Object.entries(chapter.preset).filter(([key]) => ids.has(key)),
      ),
      sources: [
        ...chapter.sources.filter(
          (source) => source.evidence_id !== dataset.id,
        ),
        { evidence_id: dataset.id, anchor: dataset.source },
      ],
    },
    evidence,
  );
}

export type ChapterEdit = Partial<
  Pick<
    LabChapterSpec,
    | "title"
    | "viewer_goal"
    | "takeaway"
    | "chart"
    | "visible_controls"
    | "preset"
    | "sources"
    | "unresolved"
  >
>;
export function updateChapter(
  lab: LabSpec,
  id: string,
  change: ChapterEdit,
  evidence: Evidence,
): LabSpec {
  if (!lab.chapters.some((chapter) => chapter.id === id))
    throw new Error("Chapter is unavailable.");
  return {
    ...lab,
    chapters: lab.chapters.map((chapter) => {
      if (chapter.id !== id) return chapter;
      const next = { ...chapter, ...change };
      for (const text of [next.title, next.viewer_goal, next.takeaway])
        if (!text.trim()) throw new Error("Chapter text cannot be empty.");
      const chart = availableCharts(lab, evidence).find(
        (item) => item.id === next.chart,
      );
      if (next.chart !== null && !chart)
        throw new Error("Chart is unavailable.");
      const params = availableParams(lab, next.chart, evidence);
      if (
        next.visible_controls.some(
          (control) => !params.some((param) => param.id === control),
        )
      )
        throw new Error("Control is unavailable for this chart.");
      for (const [key, value] of Object.entries(next.preset)) {
        const param = params.find((item) => item.id === key);
        if (
          !param ||
          !Number.isFinite(value) ||
          value < param.min ||
          value > param.max
        )
          throw new Error(
            "Preset must use existing parameters within their bounds.",
          );
      }
      for (const source of next.sources) {
        const item = evidence.items.find(
          (candidate) => candidate.id === source.evidence_id,
        );
        if (
          !item ||
          JSON.stringify(item.source) !== JSON.stringify(source.anchor)
        )
          throw new Error(
            "Sources must use existing evidence and its original anchor.",
          );
      }
      if (!next.chart && !next.unresolved?.length)
        throw new Error("An unsupported chapter needs a reason.");
      return {
        ...next,
        evidence_label: chart
          ? chartDataset(chart, evidence)!.evidence_label
          : "illustration",
      };
    }),
  };
}

export function setBounds(
  lab: LabSpec,
  id: string,
  bounds: Pick<Parameter, "min" | "default" | "max">,
): LabSpec {
  if (!lab.params.some((param) => param.id === id))
    throw new Error("Parameter is unavailable.");
  if (
    ![bounds.min, bounds.default, bounds.max].every(Number.isFinite) ||
    !(bounds.min < bounds.default && bounds.default < bounds.max)
  )
    throw new Error(
      "Bounds must satisfy min < default < max with finite numbers.",
    );
  if (
    lab.chapters.some((chapter) => {
      const value = chapter.preset[id];
      return value !== undefined && (value < bounds.min || value > bounds.max);
    })
  )
    throw new Error(
      "These bounds exclude a chapter preset. Change that preset first.",
    );
  return {
    ...lab,
    params: lab.params.map((param) =>
      param.id === id ? { ...param, ...bounds } : param,
    ),
  };
}

export function setAssumptions(lab: LabSpec, assumptions: string[]): LabSpec {
  if (assumptions.some((text) => !text.trim()))
    throw new Error("Assumptions cannot be empty.");
  return { ...lab, assumptions };
}

export type LabGenerationSummary = {
  heading: string;
  lines: string[];
  outputs: string[];
  history: string[];
};

/** What the generated-lab stage decided, for the Lab tab; null when it didn't run. */
export function labGenerationSummary(
  lab: LabSpec,
): LabGenerationSummary | null {
  const generation = lab.generation;
  if (!generation) return null;
  const heading =
    generation.route === "generated"
      ? "Generated interactive lab"
      : generation.attempts === 0
        ? "Generated lab not attempted"
        : "Generated lab fell back to the template";
  const lines = [
    ...(generation.attempts
      ? [
          `${generation.attempts} generation attempt${generation.attempts === 1 ? "" : "s"}`,
        ]
      : []),
    ...(generation.reason ? [generation.reason] : []),
    ...(generation.qa_notes ?? []),
    ...(lab.module?.qa_notes ?? []),
  ];
  const outputs = (lab.module?.outputs ?? []).map(
    (output) =>
      `${output.label} (${output.unit}) = ${output.expression} · from ${output.equation_id}`,
  );
  const history = (generation.history ?? []).map(
    (attempt) =>
      `Attempt ${attempt.attempt}: ${attempt.outcome.replaceAll("_", " ")} · ` +
      `${attempt.seconds.toFixed(1)} s` +
      (attempt.issues?.length ? ` · ${attempt.issues.join("; ")}` : ""),
  );
  return { heading, lines: [...new Set(lines)], outputs, history };
}

// A generated module and its reference cases were checked against these exact bounds.
export function boundsLocked(lab: LabSpec): boolean {
  return lab.mode === "generated_module";
}
