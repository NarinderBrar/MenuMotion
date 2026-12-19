import { useEffect, useId, useState } from "react";
import { issueText, issueWhere, uniqueIssues } from "../issue-text.ts";
import type {
  Issue,
  JsonValue,
  ProjectSpec,
  SceneSpec,
  SourceRef,
} from "../../../../packages/spec-types/src/generated.ts";
import { evidenceLabelText } from "../../../../packages/ui/src/evidence.ts";

export function Badge({ value }: { value: SceneSpec["evidence_label"] }) {
  return (
    <span className="badge" title="Evidence-derived label; read-only">
      {evidenceLabelText(value)}
    </span>
  );
}
export function Issues({ issues }: { issues: Issue[] }) {
  const shown = uniqueIssues(issues);
  return shown.length ? (
    <ul className="issues">
      {shown.map((issue) => {
        const where = issueWhere(issue.field_path);
        return (
          <li
            key={`${issue.code}|${issue.field_path ?? ""}`}
            className={issue.severity}
          >
            <strong>
              {issue.severity === "error" ? "To fix" : "Note"}
              {where ? ` · ${where}` : ""}
            </strong>
            <p>{issueText(issue)}</p>
            <details className="issue-technical">
              <summary>Technical details</summary>
              <p>{issue.message}</p>
              <code>
                {issue.code}
                {issue.field_path ? ` · ${issue.field_path}` : ""}
              </code>
            </details>
          </li>
        );
      })}
    </ul>
  ) : (
    <p className="muted">Nothing to fix here.</p>
  );
}
export function TextField({
  label,
  value,
  onChange,
  multiline = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
}) {
  // An explicit label association keeps the accessible name to the label text;
  // a wrapping <label> would include the control's own value in the name.
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {multiline ? (
        <textarea
          id={id}
          rows={5}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <input
          id={id}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </div>
  );
}
export function Duration({
  value,
  onChange,
  minimum = 0,
}: {
  value: number;
  minimum?: number;
  onChange: (value: number) => void;
}) {
  const id = useId();
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const valid = Number.isFinite(Number(text)) && Number(text) > minimum;
  return (
    <div className="field">
      <label htmlFor={id}>Duration (seconds)</label>
      <input
        id={id}
        type="number"
        min={minimum + 0.001}
        step="any"
        value={text}
        aria-invalid={!valid}
        onChange={(event) => {
          setText(event.target.value);
          const number = Number(event.target.value);
          if (number > minimum && Number.isFinite(number)) onChange(number);
        }}
      />
      {!valid && (
        <span role="alert">
          Enter a duration greater than {minimum} seconds (including overlays).
        </span>
      )}
    </div>
  );
}
export function JsonParameter({
  name,
  value,
  onChange,
}: {
  name: string;
  value: JsonValue;
  onChange: (value: JsonValue) => void;
}) {
  const id = useId();
  const [text, setText] = useState(JSON.stringify(value));
  const [error, setError] = useState("");
  useEffect(() => {
    setText(JSON.stringify(value));
    setError("");
  }, [value]);
  return (
    <div className="field">
      <label htmlFor={id}>{name}</label>
      <input
        id={id}
        value={text}
        aria-invalid={Boolean(error)}
        onChange={(event) => {
          const next = event.target.value;
          setText(next);
          try {
            const parsed: JsonValue = JSON.parse(next) as JsonValue;
            // JSON.parse accepts overflowing exponents; the API requires finite safe numbers.
            const check = (item: JsonValue): boolean =>
              typeof item === "number"
                ? Number.isFinite(item) &&
                  Math.abs(item) <= Number.MAX_SAFE_INTEGER
                : item !== null && typeof item === "object"
                  ? Object.values(item).every(check)
                  : true;
            if (!check(parsed)) throw new Error("Enter finite, safe numbers.");
            setError("");
            onChange(parsed);
          } catch {
            setError('Enter JSON: 12, true, "text", [1, 2], or an object.');
          }
        }}
      />
      {error && <span role="alert">{error}</span>}
    </div>
  );
}
export function Evidence({
  document,
  sources,
  unresolved,
}: {
  document: ProjectSpec;
  sources: SourceRef[];
  unresolved: Issue[];
}) {
  return (
    <>
      <h2>Evidence</h2>
      <p className="muted">Source anchors and verbatim quotations</p>
      {!sources.length && <p>No sources attached to this item.</p>}
      {sources.map((ref, index) => {
        const evidence = document.evidence.items.find(
          (item) => item.id === ref.evidence_id,
        );
        const anchor = ref.anchor;
        return (
          <article className="source-card" key={`${ref.evidence_id}-${index}`}>
            <h3>{ref.evidence_id}</h3>
            <p>
              {evidence?.kind ??
                (evidence && "statement" in evidence ? "claim" : "source")}{" "}
              · {"page" in anchor ? `Page ${anchor.page}` : "Dataset"}
            </p>
            {"quote" in anchor ? (
              <blockquote>{anchor.quote}</blockquote>
            ) : (
              <>
                <p>Columns: {anchor.columns.join(", ")}</p>
                <code>{anchor.dataset_hash}</code>
              </>
            )}
            {evidence && "quote_verified" in evidence && (
              <p>
                Quote match:{" "}
                {evidence.quote_verified ? "verified" : "not verified"}
              </p>
            )}
            {evidence && "caption" in evidence && <p>{evidence.caption}</p>}
            {!evidence && (
              <p role="alert">Evidence reference is unavailable.</p>
            )}
          </article>
        );
      })}
      <h3>Unresolved issues</h3>
      <Issues issues={unresolved} />
    </>
  );
}
