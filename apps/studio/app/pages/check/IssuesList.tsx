import { issueToControlId, type IntakeIssue } from "../check-logic.ts";

interface IssuesListProps {
  issues?: IntakeIssue[] | undefined;
}

/** Missing instructions are marked on the form fields themselves, so they are not repeated here. */
const SHOWN_ON_FORM = new Set([
  "missing_instructions",
  "missing_instruction_section",
  "duration_conflict",
]);

export function IssuesList({ issues: all = [] }: IssuesListProps) {
  const issues = all.filter((issue) => !SHOWN_ON_FORM.has(issue.code));
  if (!issues.length) {
    return null;
  }

  function handleIssueClick(field: string) {
    const targetId = issueToControlId(field);
    const target = document.getElementById(targetId);
    if (!target) return;

    if (target.tagName === "DETAILS") {
      (target as HTMLDetailsElement).open = true;
    }
    // Open every folded section around the control, not only the nearest one.
    for (
      let details = target.closest("details");
      details;
      details = details.parentElement?.closest("details") ?? null
    ) {
      details.open = true;
    }
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    target.focus();
  }

  return (
    <ul id="issues" className="issues-list" aria-label="Intake issues">
      {issues.map((issue, index) => {
        const descId = `issue-desc-${encodeURIComponent(issue.field)}-${issue.code}`;
        return (
          <li
            key={`${issue.field}-${issue.code}-${index}`}
            className="issue-item"
          >
            <button
              type="button"
              id={descId}
              className={issue.blocking ? "blocking" : "warning"}
              onClick={() => handleIssueClick(issue.field)}
            >
              {issue.blocking ? "Required" : "Warning"}: {issue.message}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
