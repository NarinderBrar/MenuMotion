import {
  coverageRows,
  hasReview,
  reviewCounts,
  type SourceReview,
} from "../source-review.ts";
import type { Issue } from "../../../../packages/spec-types/src/generated.ts";
import { Issues } from "./FormControls.tsx";
import "./source-review.css";

const MAX_TABLE_ISSUES = 5;

export function SourceReview({
  review,
  sceneTitles,
  sceneOrder = [],
}: {
  review: SourceReview | null | undefined;
  sceneTitles: Record<string, string>;
  /** Scene IDs in storyboard order, for short "01" scene chips. */
  sceneOrder?: string[];
}) {
  if (!hasReview(review)) return null;

  const rows = coverageRows(review, sceneTitles);
  const counts = reviewCounts(review);
  const tables = review?.tables ?? [];
  const checks = review?.source_checks ?? [];
  const sceneNumber = (id: string) => {
    const index = sceneOrder.indexOf(id);
    return index >= 0 ? String(index + 1).padStart(2, "0") : id;
  };

  return (
    // One collapsible style across the storyboard (owner, 2026-11-20): the same look as
    // the scene sections. Counts sit in the summary so the closed state is useful.
    <section className="source-review" aria-label="Research coverage">
      {rows.length > 0 && (
        <details className="review-block">
          <summary>
            <span className="review-title">Research coverage</span>
            <span className="review-counts">
              <span className="review-count good">
                {counts.covered} in video
              </span>
              {counts.leftOut > 0 && (
                <span className="review-count muted">
                  {counts.leftOut} left out
                </span>
              )}
              {counts.missing > 0 && (
                <span className="review-count muted">
                  {counts.missing} not in paper
                </span>
              )}
            </span>
          </summary>
          <ul className="coverage-list">
            {rows.map((row) => (
              <li
                key={row.element}
                className={row.attention ? "attention" : undefined}
              >
                <span
                  className={`coverage-dot ${row.status}`}
                  aria-hidden="true"
                />
                <span className="coverage-main">
                  <span className="coverage-label">
                    {row.label}
                    {row.attention && (
                      <span className="visually-hidden">Needs attention</span>
                    )}
                  </span>
                  {row.note && (
                    <span className="coverage-note">{row.note}</span>
                  )}
                </span>
                <span className="coverage-side">
                  <span className={`status ${row.status}`}>
                    {row.statusText}
                  </span>
                  {row.sceneIds.length > 0 && (
                    <span className="coverage-scenes">
                      {row.sceneIds.map((id, index) => (
                        <span
                          key={id}
                          className="scene-ref"
                          title={row.scenes[index]}
                        >
                          {sceneNumber(id)}
                        </span>
                      ))}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {tables.length > 0 && (
        <details className="review-block">
          <summary>
            <span className="review-title">Paper tables</span>
            <span className="review-counts">
              <span className="review-count muted">{tables.length}</span>
              {counts.tablesVerified > 0 && (
                <span className="review-count good">
                  {counts.tablesVerified} verified
                </span>
              )}
              {counts.tablesUnverified > 0 && (
                <span className="review-count warn">
                  {counts.tablesUnverified} not verified
                </span>
              )}
            </span>
          </summary>
          <ul className="paper-table-list">
            {tables.map((table) => (
              <li key={table.table_id}>
                <div className="paper-table-row">
                  <span className="paper-table-name">
                    Table · page {table.page}
                  </span>
                  <span className="paper-table-meta">
                    {table.rows} rows
                    {table.columns.length
                      ? ` · ${table.columns.length} cols`
                      : ""}
                  </span>
                  <span className="paper-table-chips">
                    <span
                      className={`status ${table.verified ? "covered" : "unverified"}`}
                    >
                      {table.verified ? "Verified" : "Not verified"}
                    </span>
                    {table.dataset_id && (
                      <span className="status chart">Chart-ready</span>
                    )}
                  </span>
                </div>
                {!table.verified && table.issues.length ? (
                  <details className="paper-table-issues">
                    <summary>
                      {table.issues.length}{" "}
                      {table.issues.length === 1 ? "problem" : "problems"}
                    </summary>
                    <ul>
                      {table.issues
                        .slice(0, MAX_TABLE_ISSUES)
                        .map((issue, index) => (
                          <li key={`${issue.code}|${index}`}>
                            {issue.message}
                          </li>
                        ))}
                      {table.issues.length > MAX_TABLE_ISSUES && (
                        <li>
                          {table.issues.length - MAX_TABLE_ISSUES} more problems
                          in this table
                        </li>
                      )}
                    </ul>
                  </details>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      )}

      {checks.length > 0 && (
        <details className="review-block" open={counts.sourceProblems > 0}>
          <summary>
            <span className="review-title">Data checks</span>
            <span className="review-counts">
              <span
                className={`review-count ${counts.sourceProblems ? "warn" : "muted"}`}
              >
                {counts.sourceProblems
                  ? `${counts.sourceProblems} to review`
                  : `${checks.length} notes`}
              </span>
            </span>
          </summary>
          <div className="review-body">
            <Issues issues={checks as unknown as Issue[]} />
          </div>
        </details>
      )}
    </section>
  );
}
