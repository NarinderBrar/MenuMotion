import {
  getRoleOptions,
  type IntakeFile,
  type IntakeIssue,
  type SourceCorrections,
} from "../check-logic.ts";

interface SourcesSectionProps {
  files?: IntakeFile[] | undefined;
  sourcesCorrections: Record<string, SourceCorrections>;
  onChange: (id: string, updates: Partial<SourceCorrections>) => void;
  issues?: IntakeIssue[] | undefined;
  disabled?: boolean | undefined;
}

function fileName(path: string): string {
  return path.split("/").pop() || path;
}

/**
 * One row per file: its name and role. Evidence type, column units and the
 * transcript appear only when that file has a required question about them.
 */
export function SourcesSection({
  files = [],
  sourcesCorrections,
  onChange,
  issues = [],
  disabled = false,
}: SourcesSectionProps) {
  if (!files.length) {
    return <div id="sources" tabIndex={-1} />;
  }

  const blockingFor = (controlId: string) =>
    issues.find((issue) => issue.blocking && issue.field === controlId);

  function getAriaProps(controlId: string) {
    const blockingIssue = blockingFor(controlId);
    if (!blockingIssue) return {};
    return {
      "aria-invalid": true as const,
      "aria-describedby": `issue-desc-${encodeURIComponent(blockingIssue.field)}-${blockingIssue.code}`,
    };
  }

  return (
    <ul id="sources" tabIndex={-1} className="source-rows">
      {files.map((file) => {
        const id = file.source_id;
        const corr = sourcesCorrections[id] || {};
        const effectiveRole = corr.role !== undefined ? corr.role : file.role;
        const suggestion =
          file.role_suggestion?.status === "suggested"
            ? file.role_suggestion
            : null;
        const roleId = `sources/${id}/role`;
        const evidenceId = `sources/${id}/evidence_label`;
        const transcriptId = `sources/${id}/transcript`;
        const unitColumns = Object.entries(file.columns).filter(([column]) =>
          blockingFor(`sources/${id}/units/${column}`),
        );

        function chooseRole(role: string) {
          const updates: Partial<SourceCorrections> = { role: role || null };
          // A pending AI suggestion needs an explicit decision; the choice is that decision.
          if (suggestion) {
            updates.role_suggestion_decision =
              role && role === suggestion.role ? "accepted" : "rejected";
          }
          onChange(id, updates);
        }

        return (
          <li key={id} className="source-row">
            <div className="source-row-main">
              <label htmlFor={roleId} className="source-name" title={file.path}>
                {fileName(file.path)}
              </label>
              <select
                id={roleId}
                value={effectiveRole || ""}
                disabled={disabled}
                onChange={(e) => chooseRole(e.target.value)}
                {...getAriaProps(roleId)}
              >
                <option value="">Choose role</option>
                {getRoleOptions(file).map(([key, label]) => (
                  <option key={key} value={key}>
                    {suggestion?.role === key ? `${label} (suggested)` : label}
                  </option>
                ))}
              </select>
            </div>

            {blockingFor(evidenceId) ? (
              <div className="source-row-extra">
                <label htmlFor={evidenceId}>Evidence type</label>
                <select
                  id={evidenceId}
                  value={
                    corr.evidence_label !== undefined
                      ? (corr.evidence_label ?? "")
                      : (file.evidence_label ?? "")
                  }
                  disabled={disabled}
                  onChange={(e) =>
                    onChange(id, { evidence_label: e.target.value || null })
                  }
                  {...getAriaProps(evidenceId)}
                >
                  <option value="">Choose evidence type</option>
                  <option value="model_output">Model output</option>
                  <option value="illustration">Illustration</option>
                </select>
              </div>
            ) : null}

            {unitColumns.map(([column, stats]) => {
              const controlId = `sources/${id}/units/${column}`;
              return (
                <div key={column} className="source-row-extra">
                  <label htmlFor={controlId}>
                    Unit for {column} (1 = no unit)
                  </label>
                  <input
                    type="text"
                    id={controlId}
                    maxLength={100}
                    value={
                      corr.units?.[column] !== undefined
                        ? corr.units[column]
                        : stats.unit || ""
                    }
                    disabled={disabled || stats.type !== "DOUBLE"}
                    onChange={(e) =>
                      onChange(id, {
                        units: {
                          ...(corr.units || {}),
                          [column]: e.target.value,
                        },
                      })
                    }
                    {...getAriaProps(controlId)}
                  />
                </div>
              );
            })}

            {file.transcript != null &&
            (blockingFor(transcriptId) ||
              blockingFor(`sources/${id}/transcript_reviewed`)) ? (
              <div className="source-row-extra">
                <label htmlFor={transcriptId}>Transcript</label>
                <textarea
                  id={transcriptId}
                  rows={6}
                  maxLength={100000}
                  value={
                    corr.transcript !== undefined
                      ? corr.transcript
                      : file.transcript
                  }
                  disabled={disabled}
                  onChange={(e) => onChange(id, { transcript: e.target.value })}
                  {...getAriaProps(transcriptId)}
                />
                <label
                  className="check"
                  htmlFor={`sources/${id}/transcript_reviewed`}
                >
                  <input
                    type="checkbox"
                    id={`sources/${id}/transcript_reviewed`}
                    checked={
                      corr.transcript_reviewed !== undefined
                        ? corr.transcript_reviewed
                        : Boolean(file.transcript_reviewed)
                    }
                    disabled={disabled}
                    onChange={(e) =>
                      onChange(id, { transcript_reviewed: e.target.checked })
                    }
                  />
                  I have reviewed this transcript.
                </label>
              </div>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
