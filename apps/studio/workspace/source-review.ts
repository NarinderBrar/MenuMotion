export type Severity = "info" | "warning" | "error" | "critical";

export interface ReviewIssue {
  code: string;
  severity: Severity;
  message: string;
  field_path?: string;
  evidence_ids?: string[];
}

export type CoverageStatus =
  | "covered"
  | "missing_in_source"
  | "not_applicable"
  | "omitted";

export interface CoverageEntry {
  element: string;
  label: string;
  status: CoverageStatus;
  evidence_ids: string[];
  scene_ids: string[];
  reason: string;
  assessed: boolean;
}

export interface TableSummary {
  table_id: string;
  page: number;
  verified: boolean;
  columns: string[];
  units: (string | null)[];
  rows: number;
  issues: ReviewIssue[];
  /** Set when the table can be plotted: a dataset in this plan's evidence. */
  dataset_id?: string | null;
}

export interface SourceReview {
  coverage?: {
    version: string;
    entries: CoverageEntry[];
    issues: ReviewIssue[];
  };
  tables?: TableSummary[];
  source_checks?: ReviewIssue[];
}

export const STATUS_TEXT: Record<CoverageStatus, string> = {
  covered: "In the video",
  missing_in_source: "Not in the paper",
  not_applicable: "Not applicable",
  omitted: "Left out",
};

export function coverageRows(
  review: SourceReview | null | undefined,
  sceneTitles: Record<string, string>,
): {
  element: string;
  label: string;
  status: CoverageStatus;
  statusText: string;
  scenes: string[];
  sceneIds: string[];
  note: string;
  attention: boolean;
}[] {
  const issues = [
    ...(review?.coverage?.issues ?? []),
    ...(review?.source_checks ?? []),
  ];
  return (review?.coverage?.entries ?? []).map((entry) => ({
    element: entry.element,
    label: entry.label,
    status: entry.status,
    statusText: STATUS_TEXT[entry.status],
    scenes: entry.scene_ids.map((id) => sceneTitles[id] || id),
    sceneIds: entry.scene_ids,
    note: entry.reason || "",
    attention: issues.some(
      (issue) =>
        (issue.severity === "warning" ||
          issue.severity === "error" ||
          issue.severity === "critical") &&
        issue.field_path === `coverage/${entry.element}`,
    ),
  }));
}

export function reviewCounts(review: SourceReview | null | undefined): {
  covered: number;
  missing: number;
  leftOut: number;
  tablesVerified: number;
  tablesUnverified: number;
  sourceProblems: number;
} {
  const entries = review?.coverage?.entries ?? [];
  const tables = review?.tables ?? [];
  return {
    covered: entries.filter((entry) => entry.status === "covered").length,
    missing: entries.filter((entry) => entry.status === "missing_in_source")
      .length,
    leftOut: entries.filter(
      (entry) =>
        entry.status === "omitted" || entry.status === "not_applicable",
    ).length,
    tablesVerified: tables.filter((table) => table.verified).length,
    tablesUnverified: tables.filter((table) => !table.verified).length,
    sourceProblems: (review?.source_checks ?? []).filter(
      (issue) => issue.severity !== "info",
    ).length,
  };
}

export function hasReview(review: SourceReview | null | undefined): boolean {
  return Boolean(
    review?.coverage?.entries?.length ||
      review?.tables?.length ||
      review?.source_checks?.length,
  );
}
