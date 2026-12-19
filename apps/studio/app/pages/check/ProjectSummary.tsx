import {
  durationText,
  type CheckFormState,
  type IntakeReport,
} from "../check-logic.ts";

export function ProjectSummary({
  report,
  form,
}: {
  report: IntakeReport;
  form: CheckFormState;
}) {
  return (
    <div className="compact-card summary-card">
      <div className="card-header">
        <div className="card-icon-badge blue" aria-hidden="true">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            width="20"
            height="20"
          >
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
            <line x1="16" y1="13" x2="8" y2="13" />
            <line x1="16" y1="17" x2="8" y2="17" />
          </svg>
        </div>
        <div>
          <h2>Project summary</h2>
        </div>
      </div>

      <div className="summary-body">
        <div className="summary-row">
          <span className="summary-key">Audience</span>
          <span className="summary-val">
            {report.video?.audience || "General"}
          </span>
        </div>
        <div className="summary-row">
          <span className="summary-key">Target duration</span>
          <span className="summary-val">{durationText(form.duration_s)}</span>
        </div>
        <div className="summary-row">
          <span className="summary-key">Outputs</span>
          <div className="summary-pills">
            {form.outputs.video && (
              <span className="summary-pill">
                <span className="mini-icon">▷</span> Video
              </span>
            )}
            {form.outputs.lab && (
              <span className="summary-pill">
                <span className="mini-icon">⚗</span> Interactive lab
              </span>
            )}
            {form.outputs.page && (
              <span className="summary-pill">
                <span className="mini-icon">📄</span> Research page
              </span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
